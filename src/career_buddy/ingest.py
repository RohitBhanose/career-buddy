"""Save what a feed returned: new posting versions and today's snapshot.

Every job source goes through `Ingest`, so the rules about failed fetches, suspicious zeros and
duplicates live in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from career_buddy import clock, config
from career_buddy.models import FetchResult, Job
from career_buddy.storage.store import Store

SUSPICIOUS_ZERO = "suspicious_zero"


@dataclass(frozen=True)
class Saved:
    feed_id: str
    fetch_ok: bool
    open_jobs: int
    new_versions: int  # postings that are new or whose text changed
    note: str | None = None


class Ingest:
    """Collects results from many feeds and writes them once at the end.

    Use as a context manager: whatever was gathered is written even if a later feed crashes.
    """

    def __init__(self, store: Store | None = None, now: datetime | None = None):
        self.store, self.now = store or Store(), now or clock.utcnow()
        self.today = self.now.date()
        latest: dict[str, dict[str, Any]] = {}
        self._todays_jobs: dict[str, dict[str, Any]] = {}
        self._fresh_jobs: set[str] = set()  # what this run adds, as opposed to what was stored before
        self._fresh_feeds: set[str] = set()
        for partition in self.store.partitions("jobs"):
            for row in self.store.read("jobs", partition):
                job_id = row["job_id"]
                if job_id not in latest or row["fetched_at"] >= latest[job_id]["fetched_at"]:
                    latest[job_id] = row
                if partition == self.today.isoformat():
                    self._todays_jobs[job_id] = row
        # The deadline is compared too: a board can extend it without touching the text.
        self._latest = {job_id: (row["content_hash"], row["deadline"]) for job_id, row in latest.items()}
        self._without_text = {job_id for job_id, row in latest.items() if not row["description"]}
        self._todays_snapshots = {r["company_id"]: r for r in self.store.read("job_snapshots", self.today)}
        self._earlier_snapshots = self._load_earlier_snapshots()

    def _load_earlier_snapshots(self) -> dict[str, list[dict[str, Any]]]:
        history: dict[str, list[dict[str, Any]]] = {}
        for partition in self.store.partitions("job_snapshots"):
            if partition < self.today.isoformat():
                for row in self.store.read("job_snapshots", partition):
                    history.setdefault(row["company_id"], []).append(row)
        return history

    def __enter__(self) -> Ingest:
        return self

    def __exit__(self, *_: object) -> None:
        self.flush()

    def known_ids(self, feed_id: str) -> set[str]:
        """job_ids already stored for this feed, so adapters can skip downloading details again."""
        marker = f":{feed_id}:"
        return {job_id for job_id in self._latest if marker in job_id}

    def without_text(self, feed_id: str) -> set[str]:
        """Known job_ids stored without a description, so a failed lookup can be tried again."""
        return {job_id for job_id in self.known_ids(feed_id) if job_id in self._without_text}

    def _is_suspicious_zero(self, feed_id: str) -> bool:
        """Zero jobs after more than ten is treated as a failure until the next daily run agrees."""
        earlier = self._earlier_snapshots.get(feed_id, [])
        if earlier and earlier[-1]["note"] == SUSPICIOUS_ZERO:
            return False  # the previous run saw zero as well, so believe it
        today = self._todays_snapshots.get(feed_id)
        good = [row for row in [*earlier, *([today] if today else [])] if row["fetch_ok"]]
        limit = config.settings()["jobs"]["suspicious_zero_after_more_than"]
        return bool(good) and len(good[-1]["open_job_ids"]) > limit

    def save(self, feed_id: str, source: str, result: FetchResult, *, snapshot: bool = True) -> Saved:
        """Store one feed's result. `snapshot=False` is for searches that never list everything."""
        ids = sorted({job.job_id for job in result.jobs} | set(result.open_ids))
        ok, note = result.ok, result.error
        if ok and not ids and self._is_suspicious_zero(feed_id):
            ok, note = False, SUSPICIOUS_ZERO
        new_versions = sum(self._add_version(job) for job in result.jobs) if ok else 0

        if snapshot:
            existing = self._todays_snapshots.get(feed_id)
            # A failed rerun must not erase a good fetch from earlier the same day.
            earlier_ok = bool(existing and existing["fetch_ok"])
            if ok or not earlier_ok:
                # A day's list holds everything seen open that day. Without the earlier ids, a posting
                # that opened and closed between two runs would be in no list and could never close.
                seen = set(ids) | set(existing["open_job_ids"] if earlier_ok else [])
                self._todays_snapshots[feed_id] = {
                    "date": self.today, "company_id": feed_id, "source": source, "fetch_ok": ok,
                    "open_job_ids": sorted(seen) if ok else [], "note": note, "fetched_at": self.now,
                }  # fmt: skip
                self._fresh_feeds.add(feed_id)
        return Saved(feed_id, ok, len(ids) if ok else 0, new_versions, note)

    def _add_version(self, job: Job) -> bool:
        digest = job.content_hash
        if self._latest.get(job.job_id) == (digest, job.deadline):
            return False
        self._latest[job.job_id] = (digest, job.deadline)
        self._fresh_jobs.add(job.job_id)
        self._todays_jobs[job.job_id] = job.model_dump() | {
            "job_id": job.job_id, "content_hash": digest, "fetched_at": self.now,
        }  # fmt: skip
        return True

    def _move_to_new_day(self) -> None:
        """A run that passed midnight belongs to the new day, because the old day is closed for good."""
        fresh_jobs = {job_id: self._todays_jobs[job_id] for job_id in self._fresh_jobs}
        fresh_feeds = {feed_id: self._todays_snapshots[feed_id] for feed_id in self._fresh_feeds}
        self.today = clock.today_utc()
        self._todays_jobs = {r["job_id"]: r for r in self.store.read("jobs", self.today)} | fresh_jobs
        self._todays_snapshots = {r["company_id"]: r for r in self.store.read("job_snapshots", self.today)}
        for feed_id, row in fresh_feeds.items():
            self._todays_snapshots[feed_id] = row | {"date": self.today}

    def flush(self) -> None:
        if self._fresh_feeds and self.store.is_frozen("job_snapshots", self.today):
            self._move_to_new_day()
        if self._todays_jobs:
            self.store.write("jobs", self.today, self._todays_jobs.values())
        if self._todays_snapshots:
            self.store.write("job_snapshots", self.today, self._todays_snapshots.values())
