"""Remote internships and entry-level roles open to people in India, from the Himalayas API.

Documented at https://himalayas.app/api. The terms (clause 113) allow personal use if we credit
Himalayas with a visible link, keep its apply link unchanged, do not pass the jobs on to others and
drop jobs that have closed. Rows are therefore marked `private_only`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from career_buddy import clock
from career_buddy.http import FetchError, PoliteClient
from career_buddy.ingest import Ingest, Saved
from career_buddy.models import FetchResult, Job
from career_buddy.runlog import record
from career_buddy.sources.student_list import company_id_for
from career_buddy.storage.store import Store
from career_buddy.text import html_to_text

SOURCE = "himalayas"
CREDIT = "Himalayas (https://himalayas.app)"
SEARCH = "https://himalayas.app/jobs/api/search"
FEED = "himalayas_india"
# Every search is for jobs open to India, in any field and any kind of contract. The last two find beginners' jobs
# that the employer gave no level.
SEARCHES = (
    {"employment_type": "Intern", "country": "IN"},
    {"seniority": "Entry-level", "country": "IN"},
    {"q": "trainee", "country": "IN"},
    {"q": "fresher", "country": "IN"},
)
MAX_PAGES = 100  # of 20 jobs; the largest search had 34 on 31 December 2026


def place(countries: list[str]) -> tuple[str, str | None]:
    """Location text and country code. The search only returns jobs open to India."""
    if not countries:
        return "Remote - Worldwide", None
    if countries == ["India"]:
        return "Remote - India", "IN"
    others = [name for name in countries if name != "India"]
    more = f" and {len(others) - 3} more" if len(others) > 3 else ""
    return f"Remote - India; {', '.join(others[:3])}{more}", "IN"


def posting_id(row: dict[str, Any]) -> str:
    return urlsplit(row["guid"]).path.removeprefix("/companies/").replace("/jobs/", "/")


def to_job(row: dict[str, Any], feed_id: str) -> Job:
    """Convert one API row. Raises when a needed field is missing."""
    location, country = place(row.get("locationRestrictions") or [])
    level = ", ".join(row.get("seniority") or [])
    pay = ""
    if row.get("minSalary") or row.get("maxSalary"):
        amounts = " to ".join(f"{value:,}" for value in (row.get("minSalary"), row.get("maxSalary")) if value)
        pay = f"\nSalary: {row.get('currency') or ''} {amounts} ({row.get('salaryPeriod') or 'annual'})"
    return Job(
        source=SOURCE,
        feed_id=feed_id,
        source_job_id=posting_id(row),
        company_id=company_id_for(row["companyName"]),
        company_name=row["companyName"],
        title=row["title"],
        location=location,
        country=country,
        remote=True,
        description=html_to_text(row["description"]) + pay,
        url=row["applicationLink"],
        posted_at=clock.to_utc_naive(row["pubDate"]),
        employment_type=" / ".join(part for part in (row.get("employmentType"), level) if part),
        private_only=True,
    )


def _search(
    client: PoliteClient, search: dict[str, str], now: datetime, jobs: dict[str, Job], unread: set[str]
) -> int:
    """Add every open job of one search to `jobs`; return how many rows could not be read.

    The ids of unreadable rows go to `unread`: they are still listed, so they must not look closed.

    The docs say to stop only at an empty page, because pages can be short.
    """
    rejected = 0
    for page in range(1, MAX_PAGES + 1):
        rows = client.get_json(SEARCH, params=search | {"sort": "recent", "page": page})["jobs"]
        if not rows:
            return rejected
        for row in rows:
            try:
                if clock.to_utc_naive(row["expiryDate"]) > now:
                    job = to_job(row, FEED)
                    jobs[job.job_id] = job
            except (KeyError, TypeError, ValueError):
                rejected += 1
                if isinstance(row, dict) and isinstance(row.get("guid"), str):
                    unread.add(f"{SOURCE}:{FEED}:{posting_id(row)}")
    # Stopping early would make unseen jobs look closed, so an unfinished walk is a failure.
    raise LookupError(f"more than {MAX_PAGES} pages; narrow the search")


def fetch(client: PoliteClient, now: datetime, known: set[str] = frozenset()) -> FetchResult:
    """Run all searches. The feed counts as fetched only if every one of them finished."""
    jobs: dict[str, Job] = {}
    unread: set[str] = set()
    try:
        rejected = sum(_search(client, search, now, jobs, unread) for search in SEARCHES)
    except FetchError as exc:
        return FetchResult(ok=False, status=exc.status, error=f"page failed: {exc}")
    except (LookupError, TypeError) as exc:
        return FetchResult(ok=False, status=200, error=f"unexpected format: {exc}")
    return FetchResult(
        ok=True, jobs=list(jobs.values()), open_ids=sorted(unread & known), rejected=rejected, status=200
    )


def collect(
    store: Store | None = None, client: PoliteClient | None = None, now: datetime | None = None
) -> Saved:
    """Fetch the searches and save them as one feed."""
    store, client, now = store or Store(), client or PoliteClient(), now or clock.utcnow()
    with record(SOURCE, store) as run, Ingest(store, now) as ingest:
        result = fetch(client, now, ingest.known_ids(FEED))
        saved = ingest.save(FEED, SOURCE, result)
        run.rows, run.error = len(result.jobs), saved.note
        run.status = "ok" if saved.fetch_ok else "failed"
    return saved
