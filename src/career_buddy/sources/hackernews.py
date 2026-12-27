"""Monthly counts of roles and skills from the Hacker News "Who is hiring?" threads.

The Algolia API (https://hn.algolia.com/api/v1/) lists the threads posted by `whoishiring` and
returns each one with its comments. A top-level comment is one job post. Only counts are saved in
`data/`; the comment text is cached under `.cache/` (git-ignored) so it can be counted again when
the skill or role rules change.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from career_buddy import clock, config, runlog
from career_buddy.classify import roles, skills
from career_buddy.http import FetchError, PoliteClient
from career_buddy.models import TECH_ROLES
from career_buddy.storage.store import Store
from career_buddy.text import html_to_text

log = logging.getLogger(__name__)

SOURCE = "hackernews"
API = "https://hn.algolia.com/api/v1"
BIAS_NOTE = (
    "Counted from the monthly Hacker News 'Who is hiring?' threads. These posts lean towards US and "
    "European startups, many of them hiring senior people, so they do not describe India or the whole "
    "job market. Each post counts once, however many openings it lists."
)
_THREAD_TITLE = re.compile(r"^Ask HN: Who is hiring\?\s*\(([A-Z][a-z]+ \d{4})\)")
_REMOVED = {"[deleted]", "[dead]", "[flagged]"}
# Posts keep arriving for a while, so a month is read again until this long after it ends.
_SETTLE = timedelta(days=7)


def thread_url(story_id: int) -> str:
    return f"https://news.ycombinator.com/item?id={story_id}"


def _first_month(now: datetime, months: int) -> date:
    index = now.year * 12 + now.month - 1 - (months - 1)
    return date(index // 12, index % 12 + 1, 1)


def _settled_after(month: date) -> datetime:
    next_month = (month + timedelta(days=32)).replace(day=1)
    return datetime.combine(next_month, datetime.min.time()) + _SETTLE


def find_threads(client: PoliteClient, now: datetime, months: int = 36) -> dict[date, int]:
    """Month -> story id of its "Who is hiring?" thread, for the last `months` months."""
    # `whoishiring` posts three threads a month, so two pages of 100 cover more than five years.
    first, last = _first_month(now, months), now.date().replace(day=1)
    found: dict[date, tuple[int, int]] = {}
    for page in range(2):
        data = client.get_json(
            f"{API}/search_by_date",
            params={"tags": "story,author_whoishiring", "hitsPerPage": 100, "page": page},
        )
        for hit in data["hits"]:
            match = _THREAD_TITLE.match(hit.get("title") or "")
            if not match:
                continue  # "Who wants to be hired?" and "Freelancer?" threads
            month = datetime.strptime(match.group(1), "%B %Y").date()
            size = hit.get("num_comments") or 0
            # If a thread was posted twice, keep the busier one.
            if first <= month <= last and size >= found.get(month, (0, -1))[1]:
                found[month] = (int(hit["objectID"]), size)
        if page + 1 >= data.get("nbPages", 1):
            break
    return {month: story_id for month, (story_id, _) in sorted(found.items())}


def _usable(text: str | None) -> bool:
    return bool(text) and text.strip() not in _REMOVED


def _search_comments(client: PoliteClient, story_id: int) -> list[str]:
    """Fallback when the thread is too big for one call: the search index, filtered to top level."""
    comments: list[str] = []
    page, pages = 0, 1
    while page < pages:
        data = client.get_json(
            f"{API}/search_by_date",
            params={"tags": f"comment,story_{story_id}", "hitsPerPage": 200, "page": page},
        )
        pages = data["nbPages"]
        if data["nbHits"] > pages * data["hitsPerPage"]:
            raise FetchError(f"{API}/search_by_date", None, f"thread {story_id} is cut off by paging")
        comments += [
            hit["comment_text"]
            for hit in data["hits"]
            if hit.get("parent_id") == story_id and _usable(hit.get("comment_text"))
        ]
        page += 1
    return comments


def fetch_comments(client: PoliteClient, story_id: int) -> list[str]:
    """HTML of every top-level comment that still has text."""
    try:
        story = client.get_json(f"{API}/items/{story_id}")
    except FetchError as error:
        log.warning("items/%s failed (%s), using search instead", story_id, error)
        return _search_comments(client, story_id)
    return [child["text"] for child in story.get("children", []) if _usable(child.get("text"))]


def count_posts(comments: list[str]) -> dict[tuple[str, str], int]:
    """(entity_type, entity) -> number of posts that mention it. Zeros are included."""
    counts: Counter = Counter({("role", role): 0 for role in TECH_ROLES})
    counts.update({("skill", skill_id): 0 for skill_id in skills.all_skills()})
    for comment in comments:
        text = html_to_text(comment)
        counts.update(("role", role) for role in roles.find_roles(text))
        counts.update(("skill", skill_id) for skill_id in skills.find_skills(text))
    return dict(counts)


def _rows(month: date, comments: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "month": month, "source": SOURCE, "entity_type": entity_type, "entity": entity,
            "posts_with_mention": count, "total_posts": len(comments),
        }
        for (entity_type, entity), count in count_posts(comments).items()
    ]  # fmt: skip


def _rules_version() -> str:
    return f"{skills.dictionary_version()}.{roles.rules_version()}"


def _cache_path(story_id: int) -> Path:
    return config.cache_dir() / SOURCE / f"{story_id}.json"


def _read_cache(story_id: int) -> dict[str, Any] | None:
    path = _cache_path(story_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, sort_keys=True), encoding="utf-8", newline="\n")


def _index_path(store: Store) -> Path:
    return store.folder("mentions") / "hackernews_threads.json"


def threads(store: Store) -> dict[str, dict[str, Any]]:
    """What each stored month was counted from: ISO month -> url, total_posts, counted_at, version.

    Use it to give every chart or claim a source link and a date.
    """
    path = _index_path(store)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _save(store: Store, rows: list[dict[str, Any]], index: dict[str, dict[str, Any]]) -> int:
    """Swap in the recounted months and keep every other month as it was."""
    if not rows:
        return 0
    months = {row["month"] for row in rows}
    kept = [row for row in store.read("mentions", SOURCE) if row["month"] not in months]
    store.write("mentions", SOURCE, kept + rows)
    _write_json(_index_path(store), index)
    return len(rows)


def _entry(story_id: int, cached: dict[str, Any]) -> dict[str, Any]:
    return {
        "story_id": story_id, "url": thread_url(story_id), "total_posts": len(cached["comments"]),
        "counted_at": cached["fetched_at"], "version": _rules_version(),
    }  # fmt: skip


def _is_final(entry: dict[str, Any] | None, month: date) -> bool:
    if not entry or entry["version"] != _rules_version():
        return False
    return datetime.fromisoformat(entry["counted_at"]) >= _settled_after(month)


def _load_thread(client: PoliteClient, story_id: int, month: date, now: datetime) -> dict[str, Any]:
    """The cached thread if it was read after the month settled, otherwise a fresh copy."""
    cached = _read_cache(story_id)
    if cached and datetime.fromisoformat(cached["fetched_at"]) >= _settled_after(month):
        return cached
    cached = {
        "story_id": story_id, "month": month.isoformat(), "fetched_at": now.isoformat(),
        "comments": fetch_comments(client, story_id),
    }  # fmt: skip
    _write_json(_cache_path(story_id), cached)
    return cached


def collect(store: Store, client: PoliteClient, now: datetime | None = None, months: int = 36) -> int:
    """Count the months that are missing, still open or counted with old rules. Returns rows written."""
    now = now or clock.utcnow()
    with runlog.record(SOURCE, store) as run:
        index = threads(store)
        rows: list[dict[str, Any]] = []
        failures: list[str] = []
        for month, story_id in find_threads(client, now, months).items():
            if _is_final(index.get(month.isoformat()), month):
                continue
            try:
                thread = _load_thread(client, story_id, month, now)
            except FetchError as error:
                failures.append(f"{month:%Y-%m}: {error}")
                continue
            if thread["comments"]:
                rows += _rows(month, thread["comments"])
                index[month.isoformat()] = _entry(story_id, thread)
        run.rows = _save(store, rows, index)
        if failures:
            run.status = "partial" if rows else "failed"
            run.error = "; ".join(failures)[:500]
    return run.rows


def recount(store: Store) -> int:
    """Count every cached thread again without using the network. Returns rows written."""
    index = threads(store)
    rows: list[dict[str, Any]] = []
    for month_text, entry in sorted(index.items()):
        cached = _read_cache(entry["story_id"])
        if not cached:
            log.warning("no cached copy of %s, so its old counts stay", month_text)
            continue
        rows += _rows(date.fromisoformat(month_text), cached["comments"])
        index[month_text] = _entry(entry["story_id"], cached)
    return _save(store, rows, index)
