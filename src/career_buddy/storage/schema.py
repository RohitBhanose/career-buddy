"""Every table: its Parquet columns, its key, and how its files are split.

Files are `data/<table>/<partition>.parquet`. The partition is usually a date, so a daily run
only adds or changes one small file per table and git history stays small.
"""

from __future__ import annotations

from dataclasses import dataclass

import pyarrow as pa

TEXT, INT, REAL, BOOL = pa.string(), pa.int64(), pa.float64(), pa.bool_()
DAY, TIME = pa.date32(), pa.timestamp("us")  # TIME is always UTC, stored without a zone
TEXTS, INTS = pa.list_(pa.string()), pa.list_(pa.int64())


@dataclass(frozen=True)
class Table:
    name: str
    key: tuple[str, ...]
    schema: pa.Schema
    partition: str  # what the file name means
    past_is_frozen: bool = False  # True: files for earlier dates can never be rewritten


def _table(name: str, key: tuple[str, ...], partition: str, columns: dict, frozen: bool = False) -> Table:
    return Table(name, key, pa.schema(list(columns.items())), partition, frozen)


TABLES: dict[str, Table] = {
    t.name: t
    for t in (
        # One row per version of a posting, in the file for the day that version was first fetched.
        # first_seen, last_seen, closed_at and repost_count are derived from job_snapshots on rebuild.
        _table("jobs", ("job_id", "content_hash"), "UTC date the version was fetched", {
            "job_id": TEXT, "company_id": TEXT, "company_name": TEXT, "source": TEXT, "feed_id": TEXT,
            "source_job_id": TEXT, "title": TEXT, "location": TEXT, "country": TEXT, "remote": BOOL,
            "description": TEXT, "url": TEXT, "posted_at": TIME, "deadline": DAY, "employment_type": TEXT,
            "department": TEXT, "private_only": BOOL, "content_hash": TEXT, "fetched_at": TIME,
        }),
        # company_id is the feed id: a watchlist company, or a list such as `student_list_intern`.
        _table("job_snapshots", ("date", "company_id"), "UTC date", {
            "date": DAY, "company_id": TEXT, "source": TEXT, "fetch_ok": BOOL, "open_job_ids": TEXTS,
            "note": TEXT, "fetched_at": TIME,
        }, frozen=True),
        _table("job_labels", ("job_id", "content_hash"), "UTC date of the job version", {
            "job_id": TEXT, "content_hash": TEXT, "role": TEXT, "skills": TEXTS, "skills_required": TEXTS,
            "skills_nice": TEXTS, "min_years": REAL, "seniority": TEXT, "degree_required": TEXT,
            "batch_years": INTS, "internship": BOOL, "duration_text": TEXT, "pay_text": TEXT,
            "deadline": DAY, "location_fit": TEXT, "visa_text": TEXT, "eligibility": TEXT,
            "missing_one": TEXT, "reasons": TEXTS, "method": TEXT,
        }),
        _table("articles", ("article_id",), "month seen (YYYY-MM)", {
            "article_id": TEXT, "url": TEXT, "title": TEXT, "domain": TEXT, "seen_at": TIME,
            "country": TEXT, "language": TEXT, "query": TEXT, "source": TEXT,
        }),
        _table("company_events", ("event_id",), "month of the event (YYYY-MM), or `warn`", {
            "event_id": TEXT, "company_id": TEXT, "company_name": TEXT, "type": TEXT, "date": DAY,
            "people": INT, "people_low": INT, "people_high": INT, "percent": REAL, "team": TEXT,
            "country": TEXT, "stated_reason": TEXT, "headline": TEXT, "source_url": TEXT,
            "source_domain": TEXT, "source_urls": TEXTS, "source_domains": TEXTS, "confidence": TEXT,
            "method": TEXT,
        }),
        _table("headcount", ("company_id", "period_end", "source_url"), "one file", {
            "company_id": TEXT, "period_end": DAY, "headcount": INT, "net_change": INT,
            "freshers_hired": INT, "source_url": TEXT, "source_type": TEXT, "note": TEXT,
        }),
        _table("mentions", ("month", "source", "entity_type", "entity"), "source name", {
            "month": DAY, "source": TEXT, "entity_type": TEXT, "entity": TEXT,
            "posts_with_mention": INT, "total_posts": INT,
        }),
        # Ready-made published series (Indeed Hiring Lab).
        _table("market_series", ("date", "source", "country", "series"), "source name", {
            "date": DAY, "source": TEXT, "country": TEXT, "series": TEXT, "value": REAL, "unit": TEXT,
        }),
        _table("predictions", ("id",), "date made", {
            "id": TEXT, "made_on": DAY, "entity_type": TEXT, "entity": TEXT, "source": TEXT, "claim": TEXT,
            "probability": REAL, "horizon_days": INT, "resolves_on": DAY, "baseline_share": REAL,
        }, frozen=True),
        # Outcomes live in their own files so a past prediction is never edited.
        _table("prediction_outcomes", ("id",), "date resolved", {
            "id": TEXT, "resolved_on": DAY, "outcome": TEXT, "observed_share": REAL, "note": TEXT,
        }, frozen=True),
        _table("digest_log", ("job_id",), "local date shown", {
            "job_id": TEXT, "shown_on": DAY, "section": TEXT, "rank": INT, "score": REAL,
        }),
        # Append-only history; the current state of an application is its newest row.
        _table("application_log", ("app_id", "updated_at"), "one file", {
            "app_id": TEXT, "updated_at": TIME, "job_id": TEXT, "company_name": TEXT, "title": TEXT,
            "url": TEXT, "status": TEXT, "status_date": DAY, "follow_up_on": DAY, "notes": TEXT,
        }),
        _table("runs", ("run_id",), "UTC date", {
            "run_id": TEXT, "source": TEXT, "started_at": TIME, "finished_at": TIME, "status": TEXT,
            "rows": INT, "error": TEXT,
        }),
    )
}  # fmt: skip
