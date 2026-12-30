"""The application tracker. It only keeps records: sending is done in `career_buddy.apply`, after I approve.

Every change appends a row to `application_log`; the newest row of an application is its state.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from career_buddy import clock
from career_buddy.storage.store import Store
from career_buddy.text import fold, safe_url, short_hash

STATUSES = ("saved", "applied", "test", "interview", "offer", "rejected")
FOLLOW_UP_DAYS = 10
_TABLE, _PARTITION = "application_log", "applications"


def _history(store: Store) -> dict[str, dict[str, Any]]:
    """Newest row of every application, read straight from the files."""
    latest: dict[str, dict[str, Any]] = {}
    for row in sorted(store.read(_TABLE, _PARTITION), key=lambda r: r["updated_at"]):
        latest[row["app_id"]] = row
    return latest


def latest(store: Store) -> list[dict[str, Any]]:
    """Current state of every application, read from the files instead of the database."""
    return list(_history(store).values())


def _check_status(status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}, not {status!r}")


def _default_follow_up(status: str, follow_up_on: date | None, today: date) -> date | None:
    if follow_up_on:
        return follow_up_on
    return today + timedelta(days=FOLLOW_UP_DAYS) if status == "applied" else None


def _append(store: Store, row: dict[str, Any], previous: datetime | None = None) -> None:
    """Add a row whose time is after the previous one, so two quick edits never overwrite."""
    now = clock.utcnow()
    if previous and now <= previous:
        now = previous + timedelta(microseconds=1)
    store.upsert(_TABLE, _PARTITION, [row | {"updated_at": now}])


def _stored_job(store: Store, job_id: str) -> dict[str, Any] | None:
    for partition in reversed(store.partitions("jobs")):
        for row in store.read("jobs", partition):
            if row["job_id"] == job_id:
                return row
    return None


def add(
    store: Store,
    job_id: str | None,
    company: str | None,
    title: str | None,
    url: str | None,
    status: str,
    notes: str | None,
    follow_up_on: date | None,
    today: date,
) -> str:
    """Start tracking an application and return its id.

    With a `job_id`, a blank company, title or link is filled from the stored posting.
    """
    _check_status(status)
    if job_id and not (company and title and url):
        job = _stored_job(store, job_id)
        if job is None and not (company and title):
            raise ValueError(f"no stored job {job_id!r}; give the company and title")
        if job:
            company, title = company or job["company_name"], title or job["title"]
            url = url or job["url"]
    if not (company and title):
        raise ValueError("company and title are needed")
    if url and not safe_url(url):
        raise ValueError("the link must start with http:// or https://")
    app_id = short_hash(job_id or url or "", fold(company), fold(title), length=8)
    if app_id in _history(store):
        raise ValueError(f"already tracked as {app_id}; use update")
    _append(store, {
        "app_id": app_id, "job_id": job_id, "company_name": company, "title": title, "url": url,
        "status": status, "status_date": today,
        "follow_up_on": _default_follow_up(status, follow_up_on, today), "notes": notes,
    })  # fmt: skip
    return app_id


def update(
    store: Store,
    app_id: str,
    *,
    status: str | None = None,
    notes: str | None = None,
    follow_up_on: date | None = None,
    today: date,
) -> dict[str, Any]:
    """Change the status, notes or reminder of one application and return its new state."""
    current = _history(store).get(app_id)
    if current is None:
        raise ValueError(f"no application {app_id!r}")
    changed = dict(current)
    if status and status != current["status"]:
        _check_status(status)
        changed["status"], changed["status_date"] = status, today
        changed["follow_up_on"] = _default_follow_up(status, None, today)
    if notes is not None:
        changed["notes"] = notes
    if follow_up_on:
        changed["follow_up_on"] = follow_up_on
    _append(store, changed, previous=current["updated_at"])
    return _history(store)[app_id]


def _rows(connection: duckdb.DuckDBPyConnection, sql: str, *values: Any) -> list[dict[str, Any]]:
    cursor = connection.execute(sql, list(values))
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def list_applications(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Current state of every application, most recently changed first."""
    return _rows(connection, "SELECT * FROM applications ORDER BY updated_at DESC, app_id")


def due_follow_ups(connection: duckdb.DuckDBPyConnection, today: date) -> list[dict[str, Any]]:
    """Applications whose reminder date has arrived."""
    return _rows(
        connection,
        "SELECT * FROM applications WHERE follow_up_on <= ? AND status <> 'rejected' "
        "ORDER BY follow_up_on, app_id",
        today,
    )
