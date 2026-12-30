"""Headlines from public RSS and Atom feeds listed in the `news.yaml` of my field.

This is the second news route, because GDELT often refuses requests. A feed is only fetched if
the site's robots.txt allows its path for us, and only relevant headlines are stored.
"""

from __future__ import annotations

import re
import time
from calendar import timegm
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import feedparser

from career_buddy import clock, fields, runlog
from career_buddy.companies.extract import Watchlist, clean_title
from career_buddy.http import FetchError, PoliteClient
from career_buddy.sources.gdelt import Fetched, article_row, save_articles
from career_buddy.storage.store import Store

HISTORY_DAYS = 366
ROBOTS_AGENT = "career-buddy"
_EVENT_WORDS = re.compile(
    r"\b(?:lay(?:s|ing)?[ -]off|laid[ -]off|layoffs?|job cuts?|cuts? [\w ,%]{0,30}?(?:jobs|staff|workforce|employees)|"
    r"retrench\w*|hiring|to hire|hires \d|recruit\w*|freshers|funding|raises? (?:\$|₹|rs)|seed round|series [a-k]|"
    r"new (?:office|campus)|opens? [\w ]{0,30}?(?:office|campus|centre|center|GCC))\b",
    re.IGNORECASE,
)


# --- robots.txt -----------------------------------------------------------------------------------


def _groups(text: str) -> list[tuple[list[str], list[tuple[str, str]]]]:
    """robots.txt as (user agents, rules) groups."""
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    for line in text.splitlines():
        key, sep, value = line.split("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            continue
        if key == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif key in {"allow", "disallow", "crawl-delay"} and agents:
            rules.append((key, value))
    if agents:
        groups.append((agents, rules))
    return groups


def _rules_for_us(text: str) -> list[tuple[str, str]]:
    groups = _groups(text)
    for wanted in (ROBOTS_AGENT, "*"):
        rules = [rule for agents, group in groups if wanted in agents for rule in group]
        if any(wanted in agents for agents, _ in groups):
            return rules
    return []


def robots_allows(text: str, url: str) -> bool:
    """RFC 9309: the longest matching rule wins, and Allow wins a tie. `*` and `$` are wildcards."""
    parts = urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    best = (0, True)
    for key, pattern in _rules_for_us(text):
        if key == "crawl-delay" or not pattern:
            continue
        anchored = pattern.endswith("$")
        regex = ".*".join(re.escape(piece) for piece in pattern.removesuffix("$").split("*"))
        if re.match(regex + ("$" if anchored else ""), path):
            candidate = (len(pattern), key == "allow")
            best = max(best, candidate)
    return best[1]


def _crawl_delay(text: str) -> float:
    for key, value in _rules_for_us(text):
        if key == "crawl-delay" and value.replace(".", "", 1).isdigit():
            return min(float(value), 30.0)
    return 0.0


class Robots:
    """Fetches each site's robots.txt once. A missing file allows everything; an unreachable one nothing."""

    def __init__(self, client: PoliteClient, sleep: Callable[[float], None] = time.sleep):
        self._client, self._sleep = client, sleep
        self._files: dict[str, str | None] = {}

    def check(self, url: str) -> bool:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._files:
            try:
                self._files[host] = self._client.get(f"{host}/robots.txt", attempts=2).text
            except FetchError as exc:
                missing = exc.status is not None and 400 <= exc.status < 500 and exc.status != 429
                self._files[host] = "" if missing else None
        text = self._files[host]
        return text is not None and robots_allows(text, url)

    def pause(self, url: str) -> None:
        parts = urlsplit(url)
        self._sleep(_crawl_delay(self._files.get(f"{parts.scheme}://{parts.netloc}") or ""))


# --- Feeds ------------------------------------------------------------------------------------------


def _published(entry: Any) -> datetime | None:
    stamp = entry.get("published_parsed") or entry.get("updated_parsed")
    return clock.to_utc_naive(timegm(stamp)) if stamp else None


def is_relevant(title: str, watchlist: Watchlist) -> bool:
    """Keep headlines that name a watchlist company or talk about layoffs, hiring, funding or offices."""
    text = clean_title(title)
    return bool(_EVENT_WORDS.search(text) or watchlist.find(text))


def parse_feed(
    content: bytes, feed: dict[str, Any], watchlist: Watchlist, since: datetime
) -> tuple[list, int]:
    """(article rows worth keeping, number of dated entries no older than `since`)."""
    parsed = feedparser.parse(content)
    if not parsed.entries and parsed.bozo:
        raise ValueError(f"not a feed: {type(parsed.bozo_exception).__name__}")
    source = f"newsroom:{feed['company']}" if feed.get("company") else "rss"
    rows, recent = [], 0
    for entry in parsed.entries:
        published = _published(entry)
        if published is None or published < since:
            continue
        recent += 1
        title = entry.get("title", "")
        if is_relevant(title, watchlist):
            rows.append(
                article_row(
                    entry.get("link", ""), title, published, query=feed["name"], source=source,
                    country=feed.get("country"), language="English",
                )
            )  # fmt: skip
    return rows, recent


def _page_url(url: str, page: int) -> str:
    return url if page == 1 else f"{url}{'&' if '?' in url else '?'}paged={page}"


def _read_feed(client, robots: Robots, feed: dict, watchlist: Watchlist, since: datetime, pages: int) -> list:
    """All relevant rows from one feed, walking back through older pages where the feed has them."""
    rows: list = []
    for page in range(1, pages + 1):
        url = _page_url(feed["url"], page)
        if not robots.check(url):
            raise PermissionError("robots.txt disallows this path")
        robots.pause(url)
        try:
            response = client.get(url)
        except FetchError as exc:
            if page > 1 and exc.status == 404:
                break  # no more pages
            raise
        found, recent = parse_feed(response.content, feed, watchlist, since)
        rows += found
        if not recent:
            break
    return rows


def collect(
    store: Store,
    client: PoliteClient,
    now: datetime,
    backfill: bool = False,
    budget_minutes: float = 15,
    timer: Callable[[], float] = time.monotonic,
) -> list[Fetched]:
    """Read every configured feed. `backfill` also walks older pages of feeds that allow it."""
    feeds = fields.load("news")["feeds"]
    watchlist = Watchlist(fields.companies())
    since, deadline = now - timedelta(days=HISTORY_DAYS), timer() + budget_minutes * 60
    robots = Robots(client)
    results: list[Fetched] = []
    with runlog.record("news_feeds", store) as run:
        for feed in feeds:
            if timer() >= deadline:
                break
            pages = feed.get("pages", 1) if backfill else 1
            try:
                rows = _read_feed(client, robots, feed, watchlist, since, pages)
            except (FetchError, ValueError, PermissionError) as exc:
                results.append(Fetched(feed["name"], False, note=str(exc)[:200]))
                continue
            new = save_articles(store, rows)
            run.rows += new
            results.append(Fetched(feed["name"], True, len(rows), new))
        failed = [r for r in results if not r.ok]
        if failed:
            run.status = "partial" if len(failed) < len(results) else "failed"
            run.error = "; ".join(f"{r.name}: {r.note}" for r in failed)[:500]
    return results
