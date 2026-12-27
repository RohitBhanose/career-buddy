"""Write the radar's Rising and Fading calls down, and check them when they fall due.

A call made in month M is judged on the three months after M, none of which had happened when it was
made. "Rising" comes true if the share over those months (in all postings) is above `baseline_share`,
the share the call was based on; "Fading" comes true if it is below. An equal share is a miss.
For company boards the outcome is the share of new postings in the 28 days ending on `resolves_on`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from career_buddy.radar import trends as radar
from career_buddy.storage.rebuild import memory_db
from career_buddy.storage.store import Store
from career_buddy.text import short_hash

HORIZON_DAYS = 90


@dataclass(frozen=True)
class Resolution:
    id: str
    entity: str
    claim: str
    outcome: str  # correct | wrong | pending
    observed_share: float | None
    note: str


def backtest_path(store: Store) -> Path:
    return store.root / "evaluations" / "backtest.json"


def smoothed_rate(hits: int, calls: int) -> float:
    """Hit rate with one imagined hit and one miss added, so it starts at 0.5 and is never 0 or 1."""
    return (hits + 1) / (calls + 2)


def outcome_months(made_on: date) -> list[date]:
    """The three calendar months after the month the call was made."""
    return radar.months_ending(radar.add_months(made_on, radar.WINDOW_MONTHS))


def came_true(call: str, observed: float, baseline: float) -> bool:
    return observed > baseline if call == radar.RISING else observed < baseline


def log_predictions(store: Store, trends: list[radar.Trend], made_on: date) -> int:
    """Log each Rising or Fading call unless the same one is still pending. Returns how many were new."""
    resolved = {row["id"] for row in store.read("prediction_outcomes")}
    logged = store.read("predictions")
    ids = {row["id"] for row in logged}
    pending = {_key(row, row["claim"].partition(":")[0]) for row in logged if row["id"] not in resolved}

    new_rows = []
    for trend in trends:
        key = (trend.source, trend.entity_type, trend.entity, trend.call)
        prediction_id = short_hash(made_on.isoformat(), *key)
        if trend.call not in (radar.RISING, radar.FADING) or key in pending or prediction_id in ids:
            continue
        pending.add(key)
        probability, how = _probability(store, trend)
        side = "above" if trend.call == radar.RISING else "below"
        resolves_on = made_on + timedelta(days=HORIZON_DAYS)
        if trend.source == radar.HACKERNEWS:
            months = outcome_months(made_on)
            window = f"over {months[0]:%Y-%m} to {months[-1]:%Y-%m}"
        else:
            window = f"in new postings in the {radar.BOARD_PERIOD_DAYS} days ending {resolves_on}"
        new_rows.append({
            "id": prediction_id, "made_on": made_on, "entity_type": trend.entity_type,
            "entity": trend.entity, "source": trend.source,
            "claim": f"{trend.call}: share {window} will be {side} {trend.share:.2%} "
                     f"(the share in {trend.period}). Probability: {how}.",
            "probability": probability, "horizon_days": HORIZON_DAYS,
            "resolves_on": resolves_on, "baseline_share": trend.share,
        })  # fmt: skip
    if new_rows:
        store.upsert("predictions", made_on, new_rows)
    return len(new_rows)


def resolve_due(store: Store, today: date) -> list[Resolution]:
    """Judge every pending prediction that is due. Those without data stay pending and are reported."""
    resolved = {row["id"] for row in store.read("prediction_outcomes")}
    due = [r for r in store.read("predictions") if r["id"] not in resolved and r["resolves_on"] <= today]
    results = [_judge(store, row, today) for row in sorted(due, key=lambda r: (r["resolves_on"], r["id"]))]
    outcomes = [
        {"id": r.id, "resolved_on": today, "outcome": r.outcome, "observed_share": r.observed_share,
         "note": r.note}
        for r in results
        if r.outcome != "pending"
    ]  # fmt: skip
    if outcomes:
        store.upsert("prediction_outcomes", today, outcomes)
    return results


def _key(row: dict[str, Any], call: str) -> tuple[str, str, str, str]:
    return row["source"], row["entity_type"], row["entity"], call


def _probability(store: Store, trend: radar.Trend) -> tuple[float, str]:
    """The smoothed backtest hit rate for this direction, or 0.5 when nothing has been tested."""
    path = backtest_path(store)
    if trend.source != radar.HACKERNEWS or not path.exists():
        return 0.5, "0.5, because no backtest covers this source yet"
    result = json.loads(path.read_text(encoding="utf-8"))
    direction = trend.call.lower()
    calls, hits = result[f"calls_{direction}"], result[f"hits_{direction}"]
    if not calls:
        return 0.5, f"0.5, because the backtest scored no {trend.call} call"
    return smoothed_rate(hits, calls), f"backtest hit rate, {hits} of {calls} {trend.call} calls, smoothed"


def _judge(store: Store, row: dict[str, Any], today: date) -> Resolution:
    if row["source"] == radar.HACKERNEWS:
        observed, note = _hackernews_share(store, row, today)
    else:
        observed, note = _board_share(store, row)
    if observed is None:
        outcome = "pending"
    else:
        call = row["claim"].partition(":")[0]
        outcome = "correct" if came_true(call, observed, row["baseline_share"]) else "wrong"
    return Resolution(row["id"], row["entity"], row["claim"], outcome, observed, note)


def _hackernews_share(store: Store, row: dict[str, Any], today: date) -> tuple[float | None, str]:
    months = outcome_months(row["made_on"])
    data = radar.Monthly(
        radar.mention_rows(store.read("mentions", radar.HACKERNEWS), radar.HACKERNEWS, row["entity_type"])
    )
    span = f"{months[0]:%Y-%m} to {months[-1]:%Y-%m}"
    if months[-1] > radar.last_complete_month(today) or not data.has(months):
        return None, f"Waiting for complete data for {span}."
    mentions, posts = data.count(row["entity"], months), data.posts(months)
    return mentions / posts, f"{mentions} of {posts} posts, {span}."


def _board_share(store: Store, row: dict[str, Any]) -> tuple[float | None, str]:
    end = row["resolves_on"]
    period = (end - timedelta(days=radar.BOARD_PERIOD_DAYS - 1), end)
    with memory_db(store) as connection:
        companies = radar.good_companies(connection, [period])
        counts, total = radar.board_counts(connection, companies, period, row["entity_type"])
    if not total:
        return None, f"Waiting for data: no well-fetched new postings from {period[0]} to {period[1]}."
    mentions = counts.get(row["entity"], 0)
    return mentions / total, f"{mentions} of {total} new postings from {len(companies)} companies."
