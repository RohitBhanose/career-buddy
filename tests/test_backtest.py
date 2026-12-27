"""The backtest must not see the future. All data here is made up."""

from __future__ import annotations

import json
import random
from datetime import date

import pytest

from career_buddy import clock
from career_buddy.radar import backtest
from career_buddy.radar.backtest import NOT_PREDICTIVE, PREDICTIVE, replay, score
from career_buddy.radar.predictions import backtest_path, smoothed_rate
from career_buddy.radar.trends import add_months, hackernews_trends

FIRST = date(2024, 1, 1)


def make_rows(shape, months=36, entities=("a", "b", "c", "d", "e", "f")):
    """`shape(entity, month_index)` gives the mentions out of 1000 posts."""
    return [
        {"month": add_months(FIRST, i), "source": "hackernews", "entity_type": kind, "entity": entity,
         "posts_with_mention": shape(entity, i), "total_posts": 1000}
        for i in range(months)
        for kind, entity in [("skill", e) for e in entities] + [("role", "backend")]
    ]  # fmt: skip


def noisy_rows(seed=1):
    """Slow random walks, so that the rule makes a mix of calls."""
    generator = random.Random(seed)
    level: dict[str, int] = {}

    def shape(entity, _):
        level[entity] = min(400, max(5, level.get(entity, 80) + generator.randint(-15, 15)))
        return level[entity]

    return make_rows(shape)


def calls_up_to(decisions, month):
    """Everything decided by `month`, leaving out the outcome, which does depend on later months."""
    return [
        (d.month, d.entity_type, d.entity, d.call, d.baseline_share, d.probability, d.base_rate)
        for d in decisions
        if d.month <= month
    ]


def future_changes_the_calls(rows, rule=hackernews_trends) -> bool:
    """Corrupt, then delete, every month after each cut-off and see whether earlier calls move."""
    honest = replay(rows, rule)
    generator = random.Random(2)
    for cut in sorted({r["month"] for r in rows})[14:-1]:
        corrupted = [
            r if r["month"] <= cut else r | {"posts_with_mention": generator.randint(0, 900)} for r in rows
        ]
        deleted = [r for r in rows if r["month"] <= cut]
        for changed in (corrupted, deleted):
            if calls_up_to(replay(changed, rule), cut) != calls_up_to(honest, cut):
                return True
    return False


def peeking_rule(rows, month, entity_type):
    """A deliberately wrong rule: it uses the newest month it can find, whatever month it is told."""
    return hackernews_trends(rows, max(r["month"] for r in rows), entity_type)


def test_calls_do_not_change_when_the_future_is_corrupted_or_deleted():
    rows = noisy_rows()
    assert len({d.call for d in replay(rows)}) == 2  # the data does produce both kinds of call
    assert not future_changes_the_calls(rows)


def test_even_a_peeking_rule_cannot_see_past_the_slice():
    assert not future_changes_the_calls(noisy_rows(), peeking_rule)


def test_a_leaky_replay_is_caught(monkeypatch):
    monkeypatch.setattr(backtest, "visible_at", lambda rows, month: rows)
    assert future_changes_the_calls(noisy_rows(), peeking_rule)
    assert future_changes_the_calls(noisy_rows())  # the probabilities alone would leak


def test_probabilities_use_only_outcomes_finished_by_then():
    decisions = replay(noisy_rows())
    assert decisions[0].probability == 0.5
    for d in decisions:
        finished = [e for e in decisions if e.call == d.call and add_months(e.month, 4) <= d.month]
        assert d.probability == pytest.approx(
            smoothed_rate(sum(e.came_true for e in finished), len(finished))
        )
    last_month = add_months(FIRST, 35)
    assert all((d.came_true is None) == (add_months(d.month, 4) > last_month) for d in decisions)


def test_a_steady_trend_beats_the_baseline():
    slopes = {"a": 5, "b": 4, "c": -4, "d": -5, "e": 0, "f": 0}
    rows = make_rows(lambda entity, i: 200 + slopes.get(entity, 0) * i)
    result = score(replay(rows))
    assert result["hit_rate_rising"] == result["hit_rate_fading"] == 1.0
    assert result["brier_rule"] < result["brier_baseline"] <= 0.25
    assert result["better_than_baseline"] and result["verdict"] == PREDICTIVE


def test_a_rule_that_is_usually_wrong_never_counts_as_predicting():
    """Short spikes: by the time they are called they are over. A calibrated low probability would
    still beat the baselines, which is why the hit rate is checked too."""
    rows = make_rows(lambda entity, i: 200 if i % 15 >= 12 else 50)
    result = score(replay(rows))
    assert result["decisions"] > 0 and result["hit_rate"] < 0.5
    assert not result["better_than_baseline"] and result["verdict"] == NOT_PREDICTIVE


def test_nothing_to_score():
    result = score(replay(noisy_rows()[: 7 * 10]))
    assert (result["decisions"], result["brier_rule"], result["verdict"]) == (0, None, NOT_PREDICTIVE)


def test_run_saves_the_result_and_skips_the_unfinished_month(buddy_home, store, monkeypatch):
    monkeypatch.setattr(clock, "today_utc", lambda: date(2026, 12, 27))
    store.write("mentions", "hackernews", noisy_rows())  # January 2024 to December 2026
    result = backtest.run(store)
    saved = json.loads(backtest_path(store).read_text(encoding="utf-8"))
    assert saved == result
    assert (result["months_used"], result["first_month"], result["last_month"]) == (35, "2024-01", "2026-11")
    assert {"run_at", "decisions", "brier_rule", "brier_baseline", "hit_rate_rising", "hit_rate_fading",
            "better_than_baseline", "verdict", "method"} <= set(result)  # fmt: skip
