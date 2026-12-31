"""The posts of the newest Hacker News "Who is hiring?" thread that somebody in India could take.

By custom the first line of a post reads "Company | Role | Place | ...". A post without that line is left out,
never guessed. The words belong to their writers, so the rows are private and link to the post.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from career_buddy import clock
from career_buddy.classify import roles
from career_buddy.geo import is_worldwide_remote, parse_location
from career_buddy.http import FetchError, PoliteClient
from career_buddy.ingest import Ingest, Saved
from career_buddy.models import FetchResult, Job
from career_buddy.runlog import record
from career_buddy.sources.hackernews import API, find_threads, thread_url
from career_buddy.sources.student_list import company_id_for
from career_buddy.storage.store import Store
from career_buddy.text import html_to_text

SOURCE = FEED = "hackernews_jobs"
_ROLE = re.compile(
    r"(?i)\b(interns?|internships?|engineers?|developers?|analysts?|scientists?|designers?|researchers?|"
    r"architects?|programmers?|swe|sre|devops|full[ -]?stack|front[ -]?end|back[ -]?end|founding)\b"
)
_ASIDE = re.compile(r"\((?:[^()]*https?://|[^()]*www\.)[^()]*\)|https?://\S+")


def _is_place(part: str) -> bool:
    country, remote = parse_location(part)
    return country is not None or remote is not None


def to_job(comment: dict[str, Any]) -> Job | None:
    """One posting, or None when the post has no readable first line or is not open to India."""
    text = html_to_text(comment["text"])
    parts = [" ".join(_ASIDE.sub(" ", part).split()) for part in text.split("\n", 1)[0].split("|")]
    company, rest = parts[0], [part for part in parts[1:] if part]
    title = next((part for part in rest if _ROLE.search(part) or roles.find_roles(part)), None)
    places = "; ".join(part for part in rest if part != title and _is_place(part))
    if not company or len(company) > 80 or not title or not places:
        return None
    country, remote = parse_location(places)
    if country != "IN" and not is_worldwide_remote(places):
        return None
    return Job(
        source=SOURCE,
        feed_id=FEED,
        source_job_id=str(comment["id"]),
        company_id=company_id_for(company),
        company_name=company,
        title=title[:200],
        location=places[:200],
        country=country,
        remote=remote,
        description=text,
        url=thread_url(comment["id"]),
        posted_at=clock.to_utc_naive(comment["created_at"]),
        private_only=True,
    )


def fetch(client: PoliteClient, now: datetime) -> FetchResult:
    try:
        threads = find_threads(client, now, months=2)
        if not threads:
            return FetchResult(ok=False, error="no thread found for this month or the last one")
        story = client.get_json(f"{API}/items/{threads[max(threads)]}")
        comments = [child for child in story["children"] if child.get("text")]
        jobs = [job for comment in comments if (job := to_job(comment))]
    except FetchError as error:
        return FetchResult(ok=False, status=error.status, error=str(error))
    except (KeyError, TypeError, ValueError) as error:
        return FetchResult(ok=False, error=f"unexpected format: {type(error).__name__}: {error}"[:300])
    return FetchResult(ok=True, jobs=jobs)


def collect(store: Store, client: PoliteClient, now: datetime) -> Saved:
    """Read the newest thread. Posts of the month before are closed once the new thread has replaced it."""
    with record(SOURCE, store) as run, Ingest(store, now) as ingest:
        result = fetch(client, now)
        saved = ingest.save(FEED, SOURCE, result)
        run.rows, run.error = len(result.jobs), saved.note
        run.status = "ok" if saved.fetch_ok else "failed"
    return saved
