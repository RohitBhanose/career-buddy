"""Learn from past months which roles, skills and sectors will grow, and test that honestly.

Two panels, never mixed: Hacker News (roles and skills, share of postings) and Indeed Hiring Lab
(software and data postings in five countries). A logistic regression is replayed month by month: at each
month it is trained only on examples whose outcome was already known then. Its forecasts are shown only
if it beats every simple baseline. The thresholds below were fixed before the first run.

The first version also passed on made-up data in which nothing ever changes: a rare skill that dips by
chance bounces back by chance. The 'steady' and 'bounce back' baselines, added for that reason, know this
noise and no more, so the model has to find a real trend to beat them.
"""

from __future__ import annotations

import json
import random
import warnings
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from math import log, sqrt
from pathlib import Path
from typing import Any

from career_buddy import clock
from career_buddy.radar import trends as radar
from career_buddy.radar.predictions import outcome_months, smoothed_rate
from career_buddy.storage.store import Store

VERSION = 1  # raise it when the method changes, so the saved result is computed again
INDEED = "indeed_postings"
GROWTH = {radar.HACKERNEWS: 0.20, INDEED: 0.05}  # the rise that counts as growing; an index moves less
HORIZON_MONTHS = 3
HISTORY_MONTHS = 6  # months of the past that every example needs
STEADY_MONTHS = 12  # months that estimate the share of a role or skill that is not changing
MAX_Z = 5.0
SMOOTHING = 0.3  # weight of the newest month in exponential smoothing
STRENGTH = 10.0  # scikit-learn's alpha; large means strongly regularised, for few and noisy examples
MIN_TRAINING, MIN_TRAINING_MONTHS, MIN_OF_EACH = 100, 6, 10
MIN_TEST_MONTHS = 12
BLOCK_MONTHS, RESAMPLES = 4, 2000  # neighbouring months share data, so they are resampled together

PREDICTIVE = "beats every simple baseline"
NOT_PREDICTIVE = "does not reliably beat the simple baselines, so its forecasts are not shown"
TOO_LITTLE = "Not enough data yet"
VERDICTS = {True: PREDICTIVE, False: NOT_PREDICTIVE}
PANEL_NAMES = {
    radar.HACKERNEWS: "Hacker News roles and skills",
    INDEED: "Indeed Hiring Lab software and data postings (CC BY 4.0, India not included)",
}

METHOD = (
    "Walk-forward replay. For each month M a logistic regression is trained only on earlier examples whose "
    "outcome was complete by M, then gives a probability of growth. Hacker News: the share of postings over "
    "months M+2 to M+4 is at least 20% above the share over M-2 to M, for roles and skills with 30 or more "
    "mentions in the last six months. Indeed: the postings index three months later is at least 5% higher. "
    "Baselines: 'no change' says nothing grows; the base rate is how often growth happened before; smoothing "
    "uses only the gap between the latest value and its exponentially smoothed level; steady (Hacker News only) "
    "uses only how often chance alone would give such a rise if the true share of the last 12 months had never "
    "changed; bounce back combines those two. The model passes if its "
    "Brier score is below every baseline's, over at least 12 months, and the lower end of a 90% interval for "
    "the gain over the best baseline (resampling blocks of four months) is above zero. Indeed revises old "
    "values, so that replay sees slightly better numbers than were published at the time."
)


@dataclass(frozen=True)
class Example:
    """One role, skill or sector as it looked at the end of one month."""

    month: date
    entity_type: str
    entity: str
    features: tuple[float, ...]
    simple: dict[str, tuple[float, ...]]  # what each learned baseline may use; the model sees it all
    known_by: date  # the month whose end completes the outcome
    grew: bool | None  # None while the outcome months are not in the data


@dataclass(frozen=True)
class Forecast:
    example: Example
    probability: dict[str, float]  # "model" and every baseline


def hackernews_examples(rows: list[dict[str, Any]]) -> list[Example]:
    """One example per month for every role and skill with enough recent mentions."""
    examples = []
    for kind in ("role", "skill"):
        data = radar.Monthly(radar.mention_rows(rows, radar.HACKERNEWS, kind))
        for month in sorted(data.totals):
            past = [radar.add_months(month, offset) for offset in range(1 - HISTORY_MONTHS, 1)]
            if not data.has(past):
                continue
            later = outcome_months(radar.add_months(month, 1))
            for entity in data.entities(past):
                if data.count(entity, past) < radar.MIN_MENTIONS:
                    continue
                shares = [_share(data, entity, [m]) for m in past]
                recent, before = _share(data, entity, past[3:]), _share(data, entity, past[:3])
                gap, chance = log(_smoothed(shares) / recent), _steady_z(data, entity, month, past[3:])
                simple = {"smoothing": (gap,), "steady": (chance,), "bounce_back": (gap, chance)}
                features = (
                    gap,
                    chance,
                    log(recent / before),
                    log(shares[-1] / recent),
                    log(recent),
                    log(data.posts(past[3:]) / data.posts(past[:3])),
                    float(kind == "role"),
                )
                grew = _hn_grew(data, entity, past[3:], later)
                examples.append(Example(month, kind, entity, features, simple, later[-1], grew))
    return examples


def indeed_examples(rows: list[dict[str, Any]]) -> list[Example]:
    """One example per month for every country and sector, from the last value of each month."""
    latest: dict[tuple[str, str], dict[date, tuple[date, float]]] = defaultdict(dict)
    for row in rows:
        month = row["date"].replace(day=1)
        points = latest[row["country"], row["series"]]
        if month not in points or row["date"] > points[month][0]:
            points[month] = (row["date"], row["value"])

    examples = []
    for (country, series), points in sorted(latest.items()):
        sector, _, variable = series.rpartition(", ")
        if variable != "total postings":
            continue
        total = {month: value for month, (_, value) in points.items()}
        new = {month: value for month, (_, value) in latest[country, f"{sector}, new postings"].items()}
        for month in sorted(total):
            past = [radar.add_months(month, offset) for offset in range(-HISTORY_MONTHS, 1)]
            if not all(total.get(m) for m in past) or not new.get(month):
                continue
            now, end = total[month], radar.add_months(month, HORIZON_MONTHS)
            gap = log(_smoothed([total[m] for m in past]) / now)
            features = (
                gap,
                log(now / total[past[-2]]),
                log(now / total[past[-4]]),
                log(now / total[past[0]]),
                log(new[month] / now),
                float(sector == "Software Development"),
            )
            grew = total[end] >= now * (1 + GROWTH[INDEED]) if end in total else None
            examples.append(
                Example(month, "sector", f"{sector} ({country})", features, {"smoothing": (gap,)}, end, grew)
            )
    return examples


def known_at(examples: list[Example], month: date) -> list[Example]:
    """The examples that could be learned from at the end of `month`."""
    return [e for e in examples if e.known_by <= month and e.grew is not None]


def forecast(training: list[Example], current: list[Example]) -> list[Forecast]:
    """Probabilities for `current` from the model and the baselines; empty with too little to learn from."""
    grew = sum(bool(e.grew) for e in training)
    enough = len(training) >= MIN_TRAINING and min(grew, len(training) - grew) >= MIN_OF_EACH
    if not current or not enough or len({e.month for e in training}) < MIN_TRAINING_MONTHS:
        return []
    outcomes = [bool(e.grew) for e in training]
    columns = {"model": _fit([e.features for e in training], outcomes, [e.features for e in current])}
    for name in current[0].simple:
        columns[name] = _fit([e.simple[name] for e in training], outcomes, [e.simple[name] for e in current])
    columns["no_change"] = [0.0] * len(current)
    columns["base_rate"] = [smoothed_rate(grew, len(training))] * len(current)
    return [Forecast(e, {name: column[i] for name, column in columns.items()}) for i, e in enumerate(current)]


def replay(examples: list[Example]) -> list[Forecast]:
    """What would have been forecast at each past month, for every example whose outcome is now known."""
    forecasts = []
    for month in sorted({e.month for e in examples}):
        current = [e for e in examples if e.month == month and e.grew is not None]
        forecasts += forecast(known_at(examples, month), current)
    return forecasts


def score(forecasts: list[Forecast]) -> dict[str, Any]:
    """Brier scores (lower is better), the gain over the best baseline and the verdict."""
    months = sorted({f.example.month for f in forecasts})
    result: dict[str, Any] = {
        "forecasts": len(forecasts),
        "test_months": len(months),
        "first_test_month": f"{months[0]:%Y-%m}" if months else None,
        "last_test_month": f"{months[-1]:%Y-%m}" if months else None,
        "grew": sum(bool(f.example.grew) for f in forecasts),
    }
    if len(months) < MIN_TEST_MONTHS:
        return result | {"passes": False, "verdict": TOO_LITTLE}
    brier = {name: _brier(forecasts, name) for name in forecasts[0].probability}
    best = min((name for name in brier if name != "model"), key=brier.__getitem__)
    low, high = _gain_interval(forecasts, best)
    passes = brier["model"] < brier[best] and low > 0
    return result | {
        **{f"brier_{name}": value for name, value in brier.items()},
        "best_baseline": best,
        "gain": brier[best] - brier["model"],
        "gain_low": low,
        "gain_high": high,
        "passes": passes,
        "verdict": VERDICTS[passes],
    }


def evaluate(examples: list[Example], growth: float) -> dict[str, Any]:
    """Score one panel. The latest forecasts are included only when the model passes."""
    result = {"growth": growth, **score(replay(examples)), "forecast_month": None, "latest": []}
    if not examples or not result["passes"]:
        return result
    month = max(e.month for e in examples)
    latest = forecast(known_at(examples, month), [e for e in examples if e.month == month])
    return result | {
        "forecast_month": f"{month:%Y-%m}",
        "latest": [
            {
                "entity_type": f.example.entity_type, "entity": f.example.entity,
                "probability": round(f.probability["model"], 3),
                "usual": round(f.probability["base_rate"], 3),
                "outcome_by": f"{f.example.known_by:%Y-%m}",
            }
            for f in sorted(latest, key=lambda f: (-f.probability["model"], f.example.entity))
        ],
    }  # fmt: skip


def summary(result: dict[str, Any] | None) -> list[str]:
    """Plain sentences for the terminal, the dashboard and the weekly report. One for each panel."""
    lines = []
    for source, name in PANEL_NAMES.items():
        panel = (result or {}).get("panels", {}).get(source)
        if not panel or "brier_model" not in panel:
            months = panel["test_months"] if panel else 0
            lines.append(f"{name}: {TOO_LITTLE}, {months} of the {MIN_TEST_MONTHS} months a test needs.")
            continue
        baseline = panel["best_baseline"]
        close = not panel["passes"] and panel["brier_model"] < panel[f"brier_{baseline}"]
        lines.append(
            f"{name}: the trained model {VERDICTS[panel['passes']]}. Error score (Brier, lower is better) "
            f"{panel['brier_model']:.3f} against {panel[f'brier_{baseline}']:.3f} for the best baseline "
            f"({baseline.replace('_', ' ')}), on {panel['forecasts']} past forecasts, "
            f"{panel['first_test_month']} to {panel['last_test_month']}."
            + (" The difference is too small to tell from chance." if close else "")
        )
    return lines


def shown(result: dict[str, Any] | None) -> list[tuple[str, dict[str, Any]]]:
    """(panel name, forecast) for panels that passed. Empty when no model has earned it."""
    panels = (result or {}).get("panels", {})
    return [
        (PANEL_NAMES[source], item)
        for source, panel in panels.items()
        if panel["passes"]
        for item in panel["latest"]
    ]


def load(store_root: Path) -> dict[str, Any] | None:
    path = store_root / "evaluations" / "forecast.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def forecast_path(store: Store) -> Path:
    return store.root / "evaluations" / "forecast.json"


def run(store: Store, today: date) -> dict[str, Any]:
    """Retrain when a new complete month has arrived; otherwise return the saved result.

    One more day changes a three-month forecast very little, so the daily run usually does nothing here.
    """
    complete = radar.last_complete_month(today)
    mentions = [r for r in store.read("mentions", radar.HACKERNEWS) if r["month"] <= complete]
    series = [r for r in store.read("market_series", INDEED) if r["date"].replace(day=1) <= complete]
    through = {
        radar.HACKERNEWS: _newest(r["month"] for r in mentions),
        INDEED: _newest(r["date"] for r in series),
    }
    path = forecast_path(store)
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("version") == VERSION and saved.get("data_through") == through:
            return saved
    result = {
        "version": VERSION,
        "run_at": clock.utcnow().isoformat() + "Z",
        "data_through": through,
        "panels": {
            radar.HACKERNEWS: evaluate(hackernews_examples(mentions), GROWTH[radar.HACKERNEWS]),
            INDEED: evaluate(indeed_examples(series), GROWTH[INDEED]),
        },
        "method": METHOD,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def _newest(days: Any) -> str | None:
    newest = max(days, default=None)
    return f"{newest:%Y-%m}" if newest else None


def _share(data: radar.Monthly, entity: str, months: list[date]) -> float:
    """Share of postings with half a mention added, so a month without mentions has a logarithm."""
    return (data.count(entity, months) + 0.5) / (data.posts(months) + 1)


def _hn_grew(data: radar.Monthly, entity: str, recent: list[date], later: list[date]) -> bool | None:
    if not data.has(later):
        return None
    before = data.count(entity, recent) / data.posts(recent)
    return data.count(entity, later) / data.posts(later) >= before * (1 + GROWTH[radar.HACKERNEWS])


def _steady_z(data: radar.Monthly, entity: str, month: date, recent: list[date]) -> float:
    """How many standard errors above a never-changing share the growth line lies. High means unlikely."""
    window = [radar.add_months(month, offset) for offset in range(1 - STEADY_MONTHS, 1)]
    usual = _share(data, entity, window)
    line = data.count(entity, recent) / data.posts(recent) * (1 + GROWTH[radar.HACKERNEWS])
    z = (line - usual) / sqrt(usual * (1 - usual) / data.posts(recent))
    return max(-MAX_Z, min(MAX_Z, z))


def _smoothed(values: list[float]) -> float:
    level = values[0]
    for value in values[1:]:
        level = SMOOTHING * value + (1 - SMOOTHING) * level
    return level


def _fit(
    features: list[tuple[float, ...]], outcomes: list[bool], current: list[tuple[float, ...]]
) -> list[float]:
    """Train a scaled logistic regression and return the probability of growth for `current`."""
    # Imported here because it is slow to load and most commands never need it.
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    model = make_pipeline(StandardScaler(), LogisticRegression(alpha=STRENGTH, max_iter=1000))
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)  # an unfinished fit must not pass silently
        model.fit(features, outcomes)
    return [float(p) for p in model.predict_proba(current)[:, 1]]


def _error(item: Forecast, name: str) -> float:
    return (item.probability[name] - bool(item.example.grew)) ** 2


def _brier(forecasts: list[Forecast], name: str) -> float:
    return sum(_error(f, name) for f in forecasts) / len(forecasts)


def _gain_interval(forecasts: list[Forecast], baseline: str) -> tuple[float, float]:
    """90% interval of the Brier gain over `baseline`, resampling blocks of neighbouring months."""
    gains: dict[date, list[float]] = defaultdict(list)
    for item in forecasts:
        gains[item.example.month].append(_error(item, baseline) - _error(item, "model"))
    months = [(sum(gains[month]), len(gains[month])) for month in sorted(gains)]
    rng = random.Random(0)  # fixed, so the same data always gives the same verdict
    means = sorted(_resampled_mean(months, rng.randrange) for _ in range(RESAMPLES))
    return means[int(0.05 * RESAMPLES)], means[int(0.95 * RESAMPLES) - 1]


def _resampled_mean(months: list[tuple[float, int]], pick: Callable[[int], int]) -> float:
    chosen: list[tuple[float, int]] = []
    while len(chosen) < len(months):
        start = pick(len(months))
        chosen += [months[(start + step) % len(months)] for step in range(BLOCK_MONTHS)]
    kept = chosen[: len(months)]
    return sum(total for total, _ in kept) / sum(count for _, count in kept)
