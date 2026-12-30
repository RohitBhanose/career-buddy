"""The growth model must not see the future or mistake noise for a trend. All data here is made up."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta

import pytest

from career_buddy.radar import forecast
from career_buddy.radar.trends import add_months

FIRST = date(2024, 1, 1)


def mentions(shares, months=35, posts=250, seed=0):
    """Hacker News rows: every posting mentions an entity with that month's chance."""
    generator = random.Random(seed)
    return [
        {"month": add_months(FIRST, i), "source": "hackernews", "entity_type": "skill", "entity": f"s{n}",
         "posts_with_mention": sum(generator.random() < path[i] for _ in range(posts)), "total_posts": posts}
        for n, path in enumerate(shares)
        for i in range(months)
    ]  # fmt: skip


def constant(entities=60, months=35):
    return [[0.03 + 0.004 * n] * months for n in range(entities)]


def waves(entities=60, months=35):
    """Long rises and falls, so the recent direction really does say what comes next."""
    paths = []
    for n in range(entities):
        path, share, up = [], 0.12, n % 2 == 0
        for i in range(months):
            if (i + n) % 12 == 0:
                up = not up
            share *= 1.13 if up else 1 / 1.13
            path.append(min(0.8, share))
        paths.append(path)
    return paths


def index_rows(value, months=60):
    return [
        {"date": add_months(FIRST, i) + timedelta(days=20), "source": "indeed_postings", "country": "US",
         "series": f"Software Development, {kind} postings", "value": value(i), "unit": "index"}
        for i in range(months)
        for kind in ("total", "new")
    ]  # fmt: skip


@pytest.mark.parametrize("seed", [0, 1])
def test_noise_around_unchanging_shares_does_not_pass(seed):
    result = forecast.score(forecast.replay(forecast.hackernews_examples(mentions(constant(), seed=seed))))
    assert result["test_months"] >= forecast.MIN_TEST_MONTHS
    assert not result["passes"]


def test_a_real_pattern_passes_and_only_then_are_forecasts_given():
    examples = forecast.hackernews_examples(mentions(waves(), posts=1000))
    result = forecast.evaluate(examples, 0.2)
    assert result["passes"] and result["latest"]
    assert result["forecast_month"] == "2026-11"
    assert all(0 < item["probability"] < 1 for item in result["latest"])


def test_later_months_never_change_an_earlier_forecast():
    rows = mentions(waves(30), posts=400)
    honest = forecast.replay(forecast.hackernews_examples(rows))
    cut = add_months(FIRST, 24)
    generator = random.Random(3)
    changed = [
        r if r["month"] <= cut else r | {"posts_with_mention": generator.randint(0, 400)} for r in rows
    ]

    def early(forecasts):
        return [
            (f.example.month, f.example.entity, f.probability) for f in forecasts if f.example.month <= cut
        ]

    assert early(honest)
    assert early(forecast.replay(forecast.hackernews_examples(changed))) == early(honest)


def test_training_uses_only_outcomes_known_by_that_month():
    examples = forecast.hackernews_examples(mentions(constant(5)))
    month = add_months(FIRST, 20)
    known = forecast.known_at(examples, month)
    # A Hacker News outcome ends four months after the month of the example.
    assert max(e.month for e in known) == add_months(month, -4)


def test_indeed_growth_is_judged_three_months_later():
    examples = forecast.indeed_examples(index_rows(lambda i: 100 * 1.02**i))
    assert all(e.grew for e in examples if e.grew is not None)  # 1.02 cubed is above 1.05
    assert [e.grew for e in examples[-3:]] == [None] * 3
    flat = forecast.indeed_examples(index_rows(lambda i: 100))
    assert not any(e.grew for e in flat)


def test_empty_data_says_not_enough_data(store):
    result = forecast.run(store, date(2026, 12, 29))
    assert forecast.shown(result) == []
    assert all("Not enough data yet" in line for line in forecast.summary(result))
    assert all("Not enough data yet" in line for line in forecast.summary(None))


def test_it_retrains_only_when_a_month_is_complete(store, monkeypatch):
    rows = mentions(constant(3), months=8)
    store.write("mentions", "hackernews", rows)
    first = forecast.run(store, date(2024, 8, 10))
    assert first["data_through"]["hackernews"] == "2024-07"  # August is not over
    monkeypatch.setattr(forecast, "evaluate", lambda *_: pytest.fail("trained again without a new month"))
    assert forecast.run(store, date(2024, 8, 11)) == first
    monkeypatch.undo()


def test_forecasts_of_a_failed_model_are_never_shown():
    item = {"entity_type": "skill", "entity": "x", "probability": 0.9, "usual": 0.2, "outcome_by": "2027-03"}
    result = {"panels": {"hackernews": {"passes": False, "latest": [item]}}}
    assert forecast.shown(result) == []
    result["panels"]["hackernews"]["passes"] = True
    assert [shown for _, shown in forecast.shown(result)] == [item]


def test_the_saved_result_can_be_read_back(store):
    result = forecast.run(store, date(2026, 12, 29))
    assert forecast.load(store.root) == json.loads(json.dumps(result))
