"""Replay the radar's rule month by month over Hacker News history and score it.

At each decision month the rule is handed only the rows up to that month (`visible_at`), so it cannot
see the future. The same slice is all that the probabilities are estimated from.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from career_buddy import clock
from career_buddy.radar import trends as radar
from career_buddy.radar.predictions import backtest_path, came_true, outcome_months, smoothed_rate
from career_buddy.storage.store import Store

NOT_PREDICTIVE = "describes the present, does not predict"
PREDICTIVE = "predicts better than a no-change baseline"
COIN_FLIP = 0.5

METHOD = (
    "Walk-forward replay. For each month M the rule sees only months up to M. A call is judged on the "
    "months M+2 to M+4: the three months after the month in which it could first be made. Rising is right "
    "if the share is then higher than in M-2 to M, Fading if lower. The rule's probability is the smoothed "
    "hit rate, (hits+1)/(calls+2), of earlier calls in the same direction whose outcome was complete by M. "
    "Baselines: 'no change' says an unchanged share is as likely to drift up as down (0.5); the base rate "
    "is how often any tested role or skill moved that way, from outcomes complete by M. The rule must "
    "beat the better of the two on the Brier score and be right more than half the time. Decisions are "
    "not independent: neighbouring months share data, the same entity is called repeatedly and many "
    "companies post every month, so the number of decisions overstates the evidence."
)

Rule = Callable[[list[dict[str, Any]], date, str], list[radar.Trend]]


@dataclass(frozen=True)
class Decision:
    month: date  # the last month the rule could see
    entity_type: str
    entity: str
    call: str
    baseline_share: float
    probability: float
    base_rate: float
    came_true: bool | None = None  # None while the outcome months are not in the data


@dataclass(frozen=True)
class _Movement:
    """One tested entity at one month, remembered to learn how often shares rise or fall."""

    month: date
    entity_type: str
    entity: str
    baseline_share: float


def visible_at(rows: list[dict[str, Any]], month: date) -> list[dict[str, Any]]:
    """Physically drop every later month."""
    return [row for row in rows if row["month"] <= month]


def replay(rows: list[dict[str, Any]], rule: Rule = radar.hackernews_trends) -> list[Decision]:
    """Every Rising or Fading call the rule would have made, scored where the outcome is known."""
    entity_types = sorted({row["entity_type"] for row in rows})
    decisions: list[Decision] = []
    movements: list[_Movement] = []
    for month in sorted({row["month"] for row in rows}):
        visible = visible_at(rows, month)
        known = _monthly(visible)
        probability = {call: _past_hit_rate(decisions, known, call) for call in (radar.RISING, radar.FADING)}
        base_rate = {call: _past_base_rate(movements, known, call) for call in (radar.RISING, radar.FADING)}
        for entity_type in entity_types:
            for trend in rule(visible, month, entity_type):
                if trend.p_value is None:
                    continue
                movements.append(_Movement(month, entity_type, trend.entity, trend.share))
                if trend.call in probability:
                    decisions.append(
                        Decision(
                            month,
                            entity_type,
                            trend.entity,
                            trend.call,
                            trend.share,
                            probability[trend.call],
                            base_rate[trend.call],
                        )
                    )
    everything = _monthly(rows)
    return [replace(d, came_true=_outcome(d, everything, d.call)) for d in decisions]


def score(decisions: list[Decision]) -> dict[str, Any]:
    """Brier scores (mean squared error of the probability; lower is better) and the verdict."""
    scored = [d for d in decisions if d.came_true is not None]
    result: dict[str, Any] = {
        "decisions": len(scored),
        "decisions_pending": len(decisions) - len(scored),
        "distinct_entities": len({(d.entity_type, d.entity) for d in scored}),
    }
    for call in (radar.RISING, radar.FADING):
        outcomes = [d.came_true for d in scored if d.call == call]
        name = call.lower()
        result[f"calls_{name}"], result[f"hits_{name}"] = len(outcomes), sum(outcomes)
        result[f"hit_rate_{name}"] = sum(outcomes) / len(outcomes) if outcomes else None

    rule = _brier(scored, lambda d: d.probability)
    coin = _brier(scored, lambda d: COIN_FLIP)
    base = _brier(scored, lambda d: d.base_rate)
    baseline = min(coin, base) if scored else None
    hit_rate = sum(d.came_true for d in scored) / len(scored) if scored else None
    better = bool(scored) and rule < baseline and hit_rate > 0.5

    months = sorted({d.month for d in scored})
    months_better = 0
    for month in months:
        group = [d for d in scored if d.month == month]
        best = min(_brier(group, lambda d: COIN_FLIP), _brier(group, lambda d: d.base_rate))
        months_better += _brier(group, lambda d: d.probability) < best

    return result | {
        "hit_rate": hit_rate,
        "brier_rule": rule,
        "brier_baseline": baseline,
        "brier_no_change": coin,
        "brier_base_rate": base,
        "decision_months": len(months),
        "decision_months_rule_better": months_better,
        "better_than_baseline": better,
        "verdict": PREDICTIVE if better else NOT_PREDICTIVE,
    }


def run(store: Store) -> dict[str, Any]:
    """Backtest the stored Hacker News months and save data/evaluations/backtest.json."""
    complete = radar.last_complete_month(clock.today_utc())
    rows = [r for r in store.read("mentions", radar.HACKERNEWS) if r["month"] <= complete]
    months = sorted({r["month"] for r in rows})
    result = {
        "run_at": clock.utcnow().isoformat() + "Z",
        "months_used": len(months),
        "first_month": months[0].strftime("%Y-%m") if months else None,
        "last_month": months[-1].strftime("%Y-%m") if months else None,
        **score(replay(rows)),
        "method": METHOD,
    }
    path = backtest_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def _monthly(rows: list[dict[str, Any]]) -> dict[str, radar.Monthly]:
    by_type: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_type.setdefault(row["entity_type"], []).append(row)
    return {entity_type: radar.Monthly(group) for entity_type, group in by_type.items()}


def _outcome(item: Decision | _Movement, known: dict[str, radar.Monthly], call: str) -> bool | None:
    """Did the share move the claimed way? None if `known` does not hold the outcome months yet."""
    made_on = radar.add_months(item.month, 1)  # the first day on which month M is complete
    months = outcome_months(made_on)
    data = known.get(item.entity_type)
    if data is None or not data.has(months):
        return None
    observed = data.count(item.entity, months) / data.posts(months)
    return came_true(call, observed, item.baseline_share)


def _past_hit_rate(decisions: list[Decision], known: dict[str, radar.Monthly], call: str) -> float:
    outcomes = [_outcome(d, known, call) for d in decisions if d.call == call]
    done = [o for o in outcomes if o is not None]
    return smoothed_rate(sum(done), len(done))


def _past_base_rate(movements: list[_Movement], known: dict[str, radar.Monthly], call: str) -> float:
    outcomes = [_outcome(m, known, call) for m in movements]
    done = [o for o in outcomes if o is not None]
    return smoothed_rate(sum(done), len(done))


def _brier(decisions: list[Decision], probability: Callable[[Decision], float]) -> float | None:
    if not decisions:
        return None
    return sum((probability(d) - d.came_true) ** 2 for d in decisions) / len(decisions)
