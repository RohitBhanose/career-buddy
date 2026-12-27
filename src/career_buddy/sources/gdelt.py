"""News headlines from the GDELT DOC API, and the helpers both news sources use to store them.

GDELT often refuses requests (HTTP 429) or answers with a plain-text error and status 200, so
every answer that is not JSON counts as a failure, and two failures in a row end the run.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from career_buddy import config, runlog
from career_buddy.http import FetchError, PoliteClient
from career_buddy.storage.store import Store
from career_buddy.text import safe_url, short_hash

API = "https://api.gdeltproject.org/api/v2/doc/doc"
MAX_QUERY_LENGTH = 250  # GDELT rejects longer searches
MAX_RECORDS = 250
DAILY_DAYS = 3
WINDOW_DAYS = 14
GIVE_UP_AFTER_FAILURES = 2
EVENT_TERMS = (
    '(layoffs OR "job cuts" OR "hiring freeze" OR "hiring plans" OR "campus hiring" '
    'OR funding OR "new office")'
)
SECTOR_TERMS = "(technology OR software OR startup)"
_COUNTRY_CODES = {"india": "IN", "united states": "US", "united kingdom": "GB", "canada": "CA",
                  "germany": "DE", "ireland": "IE", "israel": "IL", "singapore": "SG", "japan": "JP"}  # fmt: skip
_TRACKING = ("utm_", "fbclid", "gclid", "ocid", "cmpid", "ref_src", "guccounter")


@dataclass(frozen=True)
class Query:
    name: str
    text: str


@dataclass(frozen=True)
class Fetched:
    """What one query or feed returned."""

    name: str
    ok: bool
    found: int = 0
    new: int = 0
    note: str | None = None


# --- Storing articles (shared with news_feeds) ------------------------------------------------------


def clean_url(url: str) -> str:
    """Same article, same URL: drop fragments and tracking parameters."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(_TRACKING)]
    path = parts.path.rstrip("/") if len(parts.path) > 1 else parts.path
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


def article_row(
    url: str,
    title: str,
    seen_at: datetime,
    *,
    query: str,
    source: str,
    country: str | None = None,
    language: str | None = None,
) -> dict[str, Any] | None:
    """An `articles` row, or None if the URL or title is unusable."""
    url = safe_url(url)
    title = " ".join((title or "").split())
    if not url or not title:
        return None
    url = clean_url(url)
    return {
        "article_id": short_hash(url), "url": url, "title": title[:400],
        "domain": urlsplit(url).netloc.removeprefix("www."), "seen_at": seen_at,
        "country": country, "language": language, "query": query, "source": source,
    }  # fmt: skip


def save_articles(store: Store, rows: Iterable[dict[str, Any] | None]) -> int:
    """Add articles not seen before and return how many. The first sighting is kept."""
    known = {row["article_id"] for row in store.read("articles")}
    months: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row and row["article_id"] not in known:
            known.add(row["article_id"])
            months.setdefault(row["seen_at"].strftime("%Y-%m"), []).append(row)
    for month, new_rows in months.items():
        store.upsert("articles", month, new_rows)
    return sum(len(new_rows) for new_rows in months.values())


# --- Queries --------------------------------------------------------------------------------------


def _quoted(name: str) -> str:
    return f'"{name}"' if " " in name or len(name) >= 5 else name


def _company_query(names: list[str]) -> str:
    joined = " OR ".join(names)
    group = f"({joined})" if len(names) > 1 else joined
    return f"{group} {EVENT_TERMS} sourcelang:english"


def build_queries(companies: list[dict[str, Any]]) -> list[Query]:
    """Company names packed into as few searches as GDELT's length limit allows, plus two wide ones."""
    batches: list[list[str]] = []
    for company in companies:
        name = _quoted(company["name"])
        if batches and len(_company_query([*batches[-1], name])) <= MAX_QUERY_LENGTH:
            batches[-1].append(name)
        else:
            batches.append([name])
    queries = [Query(f"watch_{i:02}", _company_query(batch)) for i, batch in enumerate(batches, 1)]
    wide = '(layoffs OR "job cuts" OR "hiring freeze" OR "campus hiring" OR funding)'
    queries.append(Query("india_tech", f"{wide} {SECTOR_TERMS} sourcecountry:IN sourcelang:english"))
    queries.append(
        Query("global_tech", f'(layoffs OR "job cuts" OR "hiring freeze") {SECTOR_TERMS} sourcelang:english')
    )
    return queries


def _windows(now: datetime, months: int | None) -> list[tuple[datetime, datetime]]:
    """Time slices to search, newest first. Daily mode is one slice of the last three days."""
    if not months:
        return [(now - timedelta(days=DAILY_DAYS), now)]
    oldest = now - timedelta(days=round(months * 30.5))
    windows, end = [], now
    while end > oldest:
        start = max(end - timedelta(days=WINDOW_DAYS), oldest)
        windows.append((start, end))
        end = start
    return windows


# --- Fetching -------------------------------------------------------------------------------------


def parse_articles(text: str, query: Query) -> list[dict[str, Any]]:
    """Rows from one GDELT answer. Raises ValueError for GDELT's plain-text errors."""
    try:
        payload = json.loads(text, strict=False)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not JSON: {' '.join(text.split())[:120]}") from exc
    rows = []
    for item in payload.get("articles", []):
        try:
            seen = datetime.strptime(item.get("seendate", ""), "%Y%m%dT%H%M%SZ")
        except ValueError:
            continue
        row = article_row(
            item.get("url", ""), item.get("title", ""), seen, query=query.name, source="gdelt",
            country=_COUNTRY_CODES.get((item.get("sourcecountry") or "").lower()),
            language=item.get("language"),
        )  # fmt: skip
        if row:
            rows.append(row)
    return rows


def _fetch(client: PoliteClient, query: Query, start: datetime, end: datetime) -> list[dict[str, Any]]:
    params = {
        "query": query.text, "mode": "artlist", "format": "json", "sort": "datedesc",
        "maxrecords": MAX_RECORDS,
        "startdatetime": start.strftime("%Y%m%d%H%M%S"), "enddatetime": end.strftime("%Y%m%d%H%M%S"),
    }  # fmt: skip
    return parse_articles(client.get(API, params=params).text, query)


def collect(
    store: Store,
    client: PoliteClient,
    now: datetime,
    months: int | None = None,
    budget_minutes: float = 60,
    timer: Callable[[], float] = time.monotonic,
) -> list[Fetched]:
    """Search GDELT for the last three days, or `months` back, within the time budget."""
    queries, deadline = build_queries(config.companies()), timer() + budget_minutes * 60
    results: list[Fetched] = []
    failures_in_a_row = 0
    with runlog.record("gdelt", store) as run:
        for start, end in _windows(now, months):
            for query in queries:
                if timer() >= deadline or failures_in_a_row >= GIVE_UP_AFTER_FAILURES:
                    break
                label = f"{query.name} {start:%Y-%m-%d}..{end:%Y-%m-%d}"
                try:
                    rows = _fetch(client, query, start, end)
                except (FetchError, ValueError) as exc:
                    failures_in_a_row += 1
                    results.append(Fetched(label, False, note=str(exc)[:200]))
                    continue
                failures_in_a_row = 0
                new = save_articles(store, rows)
                run.rows += new
                results.append(Fetched(label, True, len(rows), new))
        _summarise(run, results, stopped=timer() >= deadline)
    return results


def _summarise(run: runlog.Run, results: list[Fetched], *, stopped: bool) -> None:
    failed = [r for r in results if not r.ok]
    if failed:
        run.status = "partial" if len(failed) < len(results) else "failed"
        run.error = f"{len(failed)} of {len(results)} searches failed; first: {failed[0].note}"
    elif stopped:
        run.status, run.error = "partial", "time budget reached"
