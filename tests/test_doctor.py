"""Doctor: stale sources, falling counts, format changes and skipped sources."""

from __future__ import annotations

from datetime import datetime, timedelta

from career_buddy.doctor import check

NOW = datetime(2026, 1, 20, 2, 0)


def add_runs(store, source, runs):
    """`runs` is a list of (days_ago, status, rows, error)."""
    for number, (days_ago, status, rows, error) in enumerate(runs):
        at = NOW - timedelta(days=days_ago)
        store.upsert("runs", at.date(), [{"run_id": f"{source}{number}", "source": source, "started_at": at,
                     "finished_at": at, "status": status, "rows": rows, "error": error}])  # fmt: skip


def messages(store):
    return [f"{item.level} {item.message}" for item in check(store, NOW)]


def test_healthy_source_is_quiet(store):
    add_runs(store, "a", [(2, "ok", 100, None), (1, "ok", 98, None), (0, "ok", 103, None)])
    assert check(store, NOW) == []


def test_stale_source(store):
    add_runs(store, "a", [(3, "ok", 100, None)])
    assert messages(store) == ["warning stale: last success was 72 hours ago"]


def test_falling_rows(store):
    add_runs(store, "a", [(2, "ok", 100, None), (1, "ok", 100, None), (0, "ok", 49, None)])
    assert messages(store) == ["warning rows fell to 49 from a usual 100"]


def test_exactly_half_is_not_a_warning(store):
    add_runs(store, "a", [(2, "ok", 100, None), (1, "ok", 100, None), (0, "ok", 50, None)])
    assert check(store, NOW) == []


def test_format_change_is_named(store):
    add_runs(store, "a", [(1, "ok", 100, None), (0, "failed", 0, "expected columns are missing")])
    assert "problem the source may have changed its format" in messages(store)


def test_skipped_source_is_only_information(store):
    add_runs(store, "adzuna", [(0, "skipped", 0, "no key")])
    assert messages(store) == ["info skipped: no key"]


def test_no_new_labels_is_not_a_falling_source(store):
    add_runs(store, "classify", [(2, "ok", 8000, None), (1, "ok", 8000, None), (0, "ok", 0, None)])
    assert check(store, NOW) == []


def test_a_quiet_news_day_is_not_a_falling_source(store):
    add_runs(store, "news_feeds", [(2, "ok", 40, None), (1, "ok", 38, None), (0, "ok", 1, None)])
    assert check(store, NOW) == []


def test_a_weekly_download_is_stale_only_after_more_than_a_week(store):
    add_runs(store, "indeed_postings", [(6, "ok", 100, None)])
    assert check(store, NOW) == []
    add_runs(store, "indeed_ai_share", [(10, "ok", 100, None)])
    assert messages(store) == ["warning stale: last success was 240 hours ago"]


def test_a_partial_run_with_rows_counts_as_contact(store):
    add_runs(store, "gdelt", [(1, "partial", 60, "3 failed requests"), (0, "partial", 0, "4 of 6 failed")])
    assert messages(store) == ["problem last run partial: 4 of 6 failed"]


def test_a_source_that_only_ever_failed_is_named(store):
    add_runs(store, "gdelt", [(1, "failed", 0, "HTTP 429"), (0, "partial", 0, "HTTP 429")])
    assert "problem has never succeeded" in messages(store)
