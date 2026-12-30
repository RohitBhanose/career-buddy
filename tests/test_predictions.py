"""Logging calls and judging them later, with made-up data."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
import yaml

from career_buddy import clock
from career_buddy.radar.predictions import (
    backtest_path,
    log_predictions,
    outcome_months,
    resolve_due,
)
from career_buddy.radar.trends import COMPANY_BOARDS, HACKERNEWS, Trend
from career_buddy.storage.store import FrozenPartitionError

MADE_ON = date(2026, 12, 27)


def trend(entity="rust", call="Rising", source=HACKERNEWS):
    return Trend(source, "skill", entity, call, 100, 1000, 50, 1000, None, None, 0.01, 0.02,
                 "2026-09 to 2026-11", "2025-09 to 2025-11")  # fmt: skip


def months(store, per_month: dict[date, int]):
    store.write("mentions", "hackernews", [
        {"month": month, "source": "hackernews", "entity_type": "skill", "entity": "rust",
         "posts_with_mention": count, "total_posts": 1000}
        for month, count in per_month.items()
    ])  # fmt: skip


@pytest.fixture
def clock_on(monkeypatch):
    def set_day(day):
        monkeypatch.setattr(clock, "today_utc", lambda: day)
        monkeypatch.setattr(clock, "today_local", lambda: day)

    set_day(MADE_ON)
    return set_day


def test_outcome_months_all_come_after_the_month_of_the_call():
    assert outcome_months(MADE_ON) == [date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)]


def test_only_rising_and_fading_are_logged_once(buddy_home, store, clock_on):
    calls = [trend(), trend("cobol", "Fading"), trend("sql", "Steady"), trend("x", "Too little data")]
    assert log_predictions(store, calls, MADE_ON) == 2
    assert log_predictions(store, calls, MADE_ON) == 0
    clock_on(MADE_ON + timedelta(days=1))
    assert log_predictions(store, calls, MADE_ON + timedelta(days=1)) == 0  # still pending
    assert log_predictions(store, [trend(call="Fading")], MADE_ON + timedelta(days=1)) == 1

    first = {row["entity"]: row for row in store.read("predictions", MADE_ON)}
    assert set(first) == {"rust", "cobol"}
    row = first["rust"]
    assert (row["probability"], row["baseline_share"], row["horizon_days"]) == (0.5, 0.1, 90)
    assert row["resolves_on"] == date(2027, 3, 27)
    assert row["claim"].startswith("Rising: share over 2027-01 to 2027-03 will be above 10.00%")
    assert "no backtest" in row["claim"]


def test_probability_comes_from_the_backtest(buddy_home, store):
    path = backtest_path(store)
    path.parent.mkdir(parents=True)
    result = {"calls_rising": 18, "hits_rising": 5, "calls_fading": 0, "hits_fading": 0}
    path.write_text(json.dumps(result), encoding="utf-8")
    log_predictions(store, [trend(), trend("cobol", "Fading")], MADE_ON)
    rows = {row["entity"]: row for row in store.read("predictions")}
    assert rows["rust"]["probability"] == pytest.approx(6 / 20)
    assert "5 of 18" in rows["rust"]["claim"]
    assert rows["cobol"]["probability"] == 0.5


@pytest.mark.parametrize(
    ("call", "later", "outcome"),
    [
        ("Rising", 101, "correct"),
        ("Rising", 100, "wrong"),
        ("Fading", 99, "correct"),
        ("Fading", 101, "wrong"),
    ],
)
def test_resolution(buddy_home, store, clock_on, call, later, outcome):
    log_predictions(store, [trend(call=call)], MADE_ON)
    before = store.path("predictions", MADE_ON).read_bytes()
    months(store, {month: later for month in outcome_months(MADE_ON)})

    assert resolve_due(store, date(2027, 3, 26)) == []  # not due yet
    [waiting] = resolve_due(store, date(2027, 3, 31))  # due, but March has not ended
    assert waiting.outcome == "pending" and "2027-01 to 2027-03" in waiting.note

    clock_on(date(2027, 4, 1))
    [done] = resolve_due(store, date(2027, 4, 1))
    assert (done.outcome, done.observed_share) == (outcome, later / 1000)
    assert resolve_due(store, date(2027, 4, 2)) == []
    assert store.read("prediction_outcomes")[0]["outcome"] == outcome
    assert store.path("predictions", MADE_ON).read_bytes() == before
    assert log_predictions(store, [trend(call=call)], date(2027, 4, 1)) == 1  # may be called again


def test_a_missing_month_stays_pending(buddy_home, store):
    log_predictions(store, [trend()], MADE_ON)
    months(store, {month: 500 for month in outcome_months(MADE_ON)[:2]})
    [result] = resolve_due(store, date(2027, 6, 1))
    assert result.outcome == "pending"
    assert store.read("prediction_outcomes") == []


def test_past_predictions_cannot_be_rewritten(buddy_home, store, clock_on):
    log_predictions(store, [trend()], MADE_ON)
    clock_on(date(2027, 1, 10))
    with pytest.raises(FrozenPartitionError):
        log_predictions(store, [trend("go")], MADE_ON)


def test_board_predictions_resolve_from_new_postings(buddy_home, store):
    company = {"id": "acme", "name": "Acme", "type": "product", "coverage": "board"}
    (buddy_home / "config" / "fields" / "computing" / "companies.yaml").write_text(
        yaml.safe_dump({"companies": [company]}), "utf-8"
    )
    log_predictions(store, [trend(source=COMPANY_BOARDS)], MADE_ON)
    [pending] = resolve_due(store, date(2027, 3, 27))
    assert pending.outcome == "pending"

    end = date(2027, 3, 27)
    seen = end - timedelta(days=5)
    store.write("jobs", seen, [{
        "job_id": "new", "company_id": "acme", "feed_id": "acme", "source": "greenhouse", "title": "Engineer",
        "url": "https://example.com/j", "content_hash": "h", "fetched_at": datetime.combine(seen, datetime.min.time()),
    }])  # fmt: skip
    store.write(
        "job_labels", seen, [{"job_id": "new", "content_hash": "h", "role": "backend", "skills": ["rust"]}]
    )
    for n in range(28):
        day = end - timedelta(days=n)
        ids = ["new"] if day >= seen else []
        store.write(
            "job_snapshots", day, [{"date": day, "company_id": "acme", "fetch_ok": True, "open_job_ids": ids}]
        )
    [done] = resolve_due(store, end)
    assert (done.outcome, done.observed_share) == ("correct", 1.0)
