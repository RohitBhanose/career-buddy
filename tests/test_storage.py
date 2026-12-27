"""Storage rules: rebuild is repeatable, history is frozen, closing needs two good fetches."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta

import pytest

from career_buddy import config
from career_buddy.storage import rebuild as rb
from career_buddy.storage.schema import TABLES
from career_buddy.storage.store import FrozenPartitionError

DAY = date(2026, 1, 1)


def job(
    job_id="t:acme:1",
    title="Data Intern",
    location="Pune",
    source="greenhouse",
    company="acme",
    on=DAY,
    **extra,
):
    row = {
        "job_id": job_id, "company_id": company, "company_name": "Acme", "source": source, "feed_id": company,
        "source_job_id": job_id.split(":")[-1], "title": title, "location": location, "country": "IN",
        "remote": False, "description": "Build pipelines in Python.", "url": f"https://example.com/{job_id}",
        "posted_at": None, "deadline": None, "employment_type": None, "department": None, "private_only": False,
        "content_hash": "h1", "fetched_at": datetime.combine(on, datetime.min.time()),
    }  # fmt: skip
    return row | extra


def snapshots(store, days, company="acme"):
    """`days` is a list of id lists; None means the fetch failed that day."""
    for offset, ids in enumerate(days):
        day = DAY + timedelta(days=offset)
        store.write("job_snapshots", day, [{
            "date": day, "company_id": company, "source": "greenhouse", "fetch_ok": ids is not None,
            "open_job_ids": ids or [], "note": None, "fetched_at": datetime.combine(day, datetime.min.time()),
        }])  # fmt: skip


def one(store, column, job_id="t:acme:1"):
    with rb.memory_db(store) as db:
        return db.execute(f"SELECT {column} FROM jobs WHERE job_id = ?", [job_id]).fetchone()[0]


def test_rebuild_from_empty_creates_every_table_twice(store, buddy_home):
    first = rb.rebuild(store)
    with rb.connect() as db:
        print_one = rb.fingerprint(db)
    second = rb.rebuild(store)
    with rb.connect() as db:
        print_two = rb.fingerprint(db)
    assert set(TABLES) - {"job_labels"} <= set(first)
    assert {"jobs", "job_labels", "companies", "predictions", "job_duplicates"} <= set(first)
    assert first == second and print_one == print_two


def test_one_missing_fetch_does_not_close(store):
    store.write("jobs", DAY, [job()])
    snapshots(store, [["t:acme:1"], []])
    assert one(store, "closed_at") is None


def test_two_missing_fetches_close(store):
    store.write("jobs", DAY, [job()])
    snapshots(store, [["t:acme:1"], [], []])
    assert one(store, "closed_at").date() == DAY + timedelta(days=2)


def test_failed_fetches_never_close(store):
    store.write("jobs", DAY, [job()])
    snapshots(store, [["t:acme:1"], None, None, None, []])
    assert one(store, "closed_at") is None


def test_returning_job_is_open_again_and_counts_as_repost(store):
    store.write("jobs", DAY, [job()])
    snapshots(store, [["t:acme:1"], [], [], ["t:acme:1"]])
    assert one(store, "closed_at") is None
    assert one(store, "repost_count") == 1


def test_repost_under_a_new_id_is_counted_within_window(store):
    later = DAY + timedelta(days=5)
    store.write("jobs", DAY, [job()])
    store.write("jobs", later, [job("t:acme:2", on=later)])
    snapshots(store, [["t:acme:1"], [], [], [], [], ["t:acme:2"]])
    assert one(store, "repost_count", "t:acme:2") == 1
    assert one(store, "repost_count", "t:acme:1") == 0


def test_past_snapshot_cannot_be_overwritten(store):
    snapshots(store, [["t:acme:1"]])
    with pytest.raises(FrozenPartitionError):
        snapshots(store, [[]])


def test_unknown_columns_are_refused(store):
    with pytest.raises(ValueError, match="unknown columns"):
        store.write("runs", DAY, [{"run_id": "1", "oops": 1}])


def test_upsert_twice_adds_nothing(store):
    assert store.upsert("jobs", DAY, [job()]) == 1
    assert store.upsert("jobs", DAY, [job()]) == 0
    assert len(store.read("jobs")) == 1


def test_duplicate_across_sources_but_not_within_one(store):
    store.write("jobs", DAY, [
        job(), job("t:acme:2"),
        job("student_list:x:9", source="student_list", description="", url="https://example.com/other"),
    ])  # fmt: skip
    with rb.memory_db(store) as db:
        rows = db.execute("SELECT job_id, duplicate_of FROM job_duplicates").fetchall()
    assert rows == [("student_list:x:9", "t:acme:1")]


def test_different_descriptions_are_not_duplicates(store):
    store.write("jobs", DAY, [
        job(), job("adzuna:in:7", source="adzuna", description="Sell insurance door to door across the city", url="https://example.com/z"),
    ])  # fmt: skip
    with rb.memory_db(store) as db:
        assert db.execute("SELECT count(*) FROM job_duplicates").fetchone()[0] == 0


def test_twins_that_closed_together_count_as_one_repost(store):
    twins = [job("t:acme:1"), job("t:acme:2")]
    again = job("t:acme:3", on=DAY + timedelta(days=4))
    store.write("jobs", DAY, twins)
    store.write("jobs", DAY + timedelta(days=4), [again])
    snapshots(store, [["t:acme:1", "t:acme:2"], [], [], [], ["t:acme:3"]])
    assert one(store, "repost_count", "t:acme:3") == 1


def test_a_file_written_in_the_same_clock_tick_still_refreshes_the_database(store):
    """Windows can stamp two files written in a row with the same time."""
    rb.rebuild(store)
    store.write("jobs", DAY, [job()])
    tick = store.path("jobs", DAY).stat().st_mtime_ns
    os.utime(config.db_path(), ns=(tick, tick))
    with rb.connect() as db:
        assert db.execute("SELECT count(*) FROM jobs").fetchone() == (1,)


def test_a_locked_database_falls_back_to_the_last_good_copy(store, monkeypatch):
    rb.rebuild(store)
    store.write("jobs", DAY, [job()])

    def locked(*_args):
        raise PermissionError("in use")

    monkeypatch.setattr(rb, "replace_file", locked)
    os.utime(config.db_path(), ns=(1, 1))
    assert "last good copy" in rb.ensure_current()
