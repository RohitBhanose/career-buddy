"""Saving feeds: reruns add nothing, failures never erase, sudden zeros need confirming."""

from __future__ import annotations

from datetime import date, timedelta

from career_buddy import clock
from career_buddy.ingest import SUSPICIOUS_ZERO, Ingest
from career_buddy.models import FetchResult, Job
from career_buddy.storage.rebuild import memory_db

NOW = clock.utcnow()  # past snapshot files are frozen, so these tests start today


def jobs(count, description="Work on data."):
    return [
        Job(source="lever", feed_id="acme", source_job_id=str(n), company_id="acme", company_name="Acme",
            title=f"Role {n}", description=description, url=f"https://example.com/{n}")
        for n in range(count)
    ]  # fmt: skip


def run(store, result, day=0):
    with Ingest(store, NOW + timedelta(days=day)) as ingest:
        return ingest.save("acme", "lever", result)


def test_same_day_rerun_adds_no_rows(store):
    assert run(store, FetchResult(ok=True, jobs=jobs(3))).new_versions == 3
    assert run(store, FetchResult(ok=True, jobs=jobs(3))).new_versions == 0
    assert len(store.read("jobs")) == 3
    assert len(store.read("job_snapshots")) == 1


def test_changed_text_is_a_new_version_on_a_later_day(store):
    run(store, FetchResult(ok=True, jobs=jobs(1)))
    assert run(store, FetchResult(ok=True, jobs=jobs(1, "New text")), day=1).new_versions == 1
    assert len(store.read("jobs")) == 2


def test_failed_rerun_keeps_the_good_snapshot(store):
    run(store, FetchResult(ok=True, jobs=jobs(3)))
    run(store, FetchResult(ok=False, error="HTTP 503"))
    snapshot = store.read("job_snapshots")[0]
    assert snapshot["fetch_ok"] and len(snapshot["open_job_ids"]) == 3


def test_sudden_zero_is_a_failure_until_the_next_run_confirms(store):
    run(store, FetchResult(ok=True, jobs=jobs(11)))
    first = run(store, FetchResult(ok=True), day=1)
    assert not first.fetch_ok and first.note == SUSPICIOUS_ZERO
    assert run(store, FetchResult(ok=True), day=2).fetch_ok


def test_zero_after_ten_or_fewer_is_believed(store):
    run(store, FetchResult(ok=True, jobs=jobs(10)))
    assert run(store, FetchResult(ok=True), day=1).fetch_ok


def test_open_ids_without_details_stay_open(store):
    first = jobs(2)
    run(store, FetchResult(ok=True, jobs=first))
    run(store, FetchResult(ok=True, open_ids=[job.job_id for job in first]), day=1)
    assert len(store.read("job_snapshots", (NOW + timedelta(days=1)).date())[0]["open_job_ids"]) == 2


def test_a_posting_seen_only_in_the_first_run_of_a_day_can_still_close(store):
    """Opened and gone between two runs of one day: it must not stay open for ever."""
    both, one = jobs(2), jobs(1)
    run(store, FetchResult(ok=True, jobs=both))
    run(store, FetchResult(ok=True, jobs=one))
    assert len(store.read("job_snapshots")[0]["open_job_ids"]) == 2
    for day in (1, 2):
        run(store, FetchResult(ok=True, jobs=one), day=day)
    with memory_db(store) as db:
        closed = db.execute("SELECT job_id FROM jobs WHERE closed_at IS NOT NULL").fetchall()
    assert closed == [(both[1].job_id,)]


def test_a_new_deadline_is_stored_although_the_text_is_the_same(store):
    job = jobs(1)[0]
    run(store, FetchResult(ok=True, jobs=[job.model_copy(update={"deadline": date(2026, 12, 22)})]))
    later = job.model_copy(update={"deadline": date(2027, 1, 31)})
    assert run(store, FetchResult(ok=True, jobs=[later]), day=1).new_versions == 1
    assert run(store, FetchResult(ok=True, jobs=[later]), day=2).new_versions == 0
    with memory_db(store) as db:
        assert db.execute("SELECT deadline FROM jobs").fetchall() == [(date(2027, 1, 31),)]


def test_a_run_that_passes_midnight_is_saved_under_the_new_day(store, monkeypatch):
    run(store, FetchResult(ok=True, jobs=jobs(1)))
    before = store.read("job_snapshots", NOW.date())
    with Ingest(store, NOW) as ingest:
        ingest.save("other", "lever", FetchResult(ok=True, jobs=jobs(2)))
        tomorrow = NOW.date() + timedelta(days=2)  # later than today in both UTC and India
        monkeypatch.setattr(clock, "today_utc", lambda: tomorrow)
        monkeypatch.setattr(clock, "today_local", lambda: tomorrow)
    assert store.read("job_snapshots", NOW.date()) == before
    moved = store.read("job_snapshots", tomorrow)
    assert [(row["company_id"], row["date"]) for row in moved] == [("other", tomorrow)]
    assert len(store.read("jobs", tomorrow)) == 1, "only what this run added, not the earlier rows"
