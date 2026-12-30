"""India job search through the official Adzuna API, used only when a key is present.

Adzuna's terms need a licence to publish figures derived from listings, so every row is
`private_only`. The key travels only in request parameters and is kept out of logs and data.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from career_buddy import clock, config, fields
from career_buddy.geo import parse_location
from career_buddy.http import FetchError
from career_buddy.ingest import Ingest, Saved
from career_buddy.models import FetchResult, Job
from career_buddy.runlog import record
from career_buddy.sources.student_list import company_id_for
from career_buddy.text import html_to_text, safe_url

SOURCE = "adzuna"
CALL_COUNTER = "adzuna_calls"  # its `runs` row holds how many requests were sent that day
SEARCH_URL = "https://api.adzuna.com/v1/api/jobs/in/search/{page}"
PAGE_SIZE = 50
MAX_PAGES = 3
MAX_AGE_DAYS = 30
STOP_STATUSES = {401, 403, 429}

_KEY_PARAMS = re.compile(r"(app_id|app_key)=[^&\s\"']+")


class _HideKeys(logging.Filter):
    """httpx logs every request address at INFO level, and ours carries the key."""

    def filter(self, entry: logging.LogRecord) -> bool:
        message = entry.getMessage()
        if _KEY_PARAMS.search(message):
            entry.msg, entry.args = _KEY_PARAMS.sub(r"\1=***", message), ()
        return True


logging.getLogger("httpx").addFilter(_HideKeys())


def calls_made(store, now: datetime) -> int:
    """Requests already sent on this UTC date, by any run."""
    return sum(row["rows"] for row in store.read("runs", now.date()) if row["source"] == CALL_COUNTER)


def _count_call(store, now: datetime, total: int) -> None:
    """Written before the request, so a crash can never give the allowance back."""
    store.upsert("runs", now.date(), [{
        "run_id": f"adzuna-{now.date().isoformat()}", "source": CALL_COUNTER, "started_at": now,
        "finished_at": now, "status": "ok", "rows": total, "error": None,
    }])  # fmt: skip


def _without_keys(url: str, keys: tuple[str, str]) -> str:
    """Adzuna's redirect links can repeat the app id (as utm_source), so drop such parameters."""
    parts = urlsplit(url)
    query = "&".join(
        p for p in parts.query.split("&") if not p.startswith("utm_") and not any(key in p for key in keys)
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _job(item: dict, keys: tuple[str, str]) -> Job:
    """Convert one search result, or raise ValueError/KeyError when it is unusable."""
    url = safe_url(_without_keys(item["redirect_url"], keys))
    name = (item.get("company") or {}).get("display_name")
    if not url or not name or any(key in url for key in keys):
        raise ValueError("no company or usable link")
    location = (item.get("location") or {}).get("display_name")
    _, remote = parse_location(location)
    return Job(
        source=SOURCE,
        feed_id=SOURCE,
        source_job_id=str(item["id"]),
        company_id=company_id_for(name),
        company_name=name,
        title=html_to_text(item["title"]),
        location=location,
        country="IN",  # the search is the India index
        remote=remote,
        description=html_to_text(item.get("description")),  # Adzuna sends a short snippet
        url=url,
        posted_at=clock.to_utc_naive(item.get("created")),
        employment_type=item.get("contract_time"),
        department=(item.get("category") or {}).get("label"),
        private_only=True,
    )


def _search(store, client, now: datetime, queries, keys: tuple[str, str]) -> FetchResult:
    """Page 1 of every query first, then page 2, until the daily allowance is used up."""
    cap = config.settings()["adzuna"]["daily_call_cap"]
    used = calls_made(store, now)
    jobs: dict[str, Job] = {}
    errors: list[str] = []
    rejected, status, answered = 0, None, 0
    waiting = list(queries)
    for page in range(1, MAX_PAGES + 1):
        more = []
        for query in waiting:
            if used >= cap or status in STOP_STATUSES:
                break
            used += 1
            _count_call(store, now, used)
            params = {
                "app_id": keys[0], "app_key": keys[1], "what": query, "results_per_page": PAGE_SIZE,
                "max_days_old": MAX_AGE_DAYS, "sort_by": "date", "content-type": "application/json",
            }  # fmt: skip
            try:
                # One attempt: a hidden retry would be a call that was never counted.
                found = client.get_json(SEARCH_URL.format(page=page), params=params, attempts=1)["results"]
            except FetchError as exc:
                errors.append(str(exc))
                status = exc.status
                continue
            except (KeyError, TypeError):
                errors.append("response had no results list")
                continue
            answered += 1
            for item in found:
                try:
                    job = _job(item, keys)
                except (AttributeError, KeyError, TypeError, ValueError):
                    rejected += 1
                    continue
                jobs[job.job_id] = job
            if len(found) == PAGE_SIZE:
                more.append(query)
        waiting = more
    return FetchResult(
        ok=answered > 0,
        jobs=list(jobs.values()),
        rejected=rejected,
        status=status,
        error=errors[0] if errors else None,
    )


def collect(store, client, now: datetime, queries: list[str] | None = None) -> list[Saved]:
    """Search Adzuna within today's allowance. Without a key or allowance, only log why."""
    keys = (config.secret("ADZUNA_APP_ID"), config.secret("ADZUNA_APP_KEY"))
    with record(SOURCE, store) as run:
        if not all(keys):
            run.status, run.error = "skipped", "no ADZUNA_APP_ID and ADZUNA_APP_KEY in .env"
            return []
        if calls_made(store, now) >= config.settings()["adzuna"]["daily_call_cap"]:
            run.status, run.error = "skipped", "today's Adzuna call allowance is used up"
            return []
        with Ingest(store, now) as ingest:
            result = _search(ingest.store, client, now, queries or fields.about()["searches"]["adzuna"], keys)
            # A search never lists every open job, so it must not be able to close one.
            saved = ingest.save(SOURCE, SOURCE, result, snapshot=False)
        run.rows = saved.open_jobs
        if not result.ok:
            run.status, run.error = "failed", result.error
        elif result.error:
            run.status, run.error = "partial", result.error
        return [saved]
    return []


def check_key(app_id: str, app_key: str, store, client, now: datetime) -> None:
    """One small search with a new key. Raises ValueError with a message for the person who typed it."""
    _count_call(store, now, calls_made(store, now) + 1)
    params = {"app_id": app_id, "app_key": app_key, "what": "intern", "results_per_page": 1}
    try:
        client.get_json(SEARCH_URL.format(page=1), params=params, attempts=1)
    except FetchError as exc:
        # The error itself is not shown: its address would hold the key.
        if exc.status in (400, 401, 403):
            raise ValueError("Adzuna does not know this ID and key. Copy both again.") from None
        raise ValueError(
            "Adzuna did not answer. Check your internet connection and try again later."
        ) from None
