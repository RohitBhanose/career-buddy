"""`buddy doctor`: warn about stale sources, falling row counts and changed formats."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from career_buddy.sources import hiring_lab
from career_buddy.storage.store import Store

STALE_AFTER = timedelta(hours=36)  # one missed daily run is a warning
FALL_BELOW = 0.5  # fewer than half the usual rows is suspicious
STALE_LATER = {name: timedelta(days=9) for name in hiring_lab.RUN_NAMES}  # downloaded about once a week
USUAL_RUNS = 7
# Steps that count new work instead of fetched rows: zero is normal when nothing changed.
NO_USUAL_ROWS = {"classify", "news_feeds", "gdelt", "hackernews"}
FORMAT_WORDS = ("format", "column", "marker", "json", "validation", "keyerror", "parse")


@dataclass(frozen=True)
class Finding:
    source: str
    level: str  # problem | warning | info
    message: str


def _check_source(source: str, runs: list[dict[str, Any]], now: datetime) -> list[Finding]:
    """`runs` belong to one source, oldest first."""
    found: list[Finding] = []
    latest = runs[-1]
    good = [run for run in runs if run["status"] == "ok"]
    if latest["status"] == "skipped":
        return [Finding(source, "info", f"skipped: {latest['error'] or 'no reason recorded'}")]
    if latest["status"] in {"failed", "partial"}:
        error = latest["error"] or "no detail recorded"
        found.append(Finding(source, "problem", f"last run {latest['status']}: {error}"))
        if any(word in error.lower() for word in FORMAT_WORDS):
            found.append(Finding(source, "problem", "the source may have changed its format"))
    # A partial run did bring something, so it counts as contact with the source.
    reached = [run for run in runs if run["status"] == "ok" or (run["status"] == "partial" and run["rows"])]
    if not reached:
        found.append(Finding(source, "problem", "has never succeeded"))
        return found
    age = now - reached[-1]["finished_at"]
    if age > STALE_LATER.get(source, STALE_AFTER):
        found.append(
            Finding(
                source, "warning", f"stale: last success was {age.days * 24 + age.seconds // 3600} hours ago"
            )
        )
    before = [run["rows"] or 0 for run in good[:-1]][-USUAL_RUNS:]
    fell = (
        bool(good)
        and len(before) >= 2
        and median(before) >= 10
        and (good[-1]["rows"] or 0) < FALL_BELOW * median(before)
    )
    if fell and source not in NO_USUAL_ROWS:
        found.append(
            Finding(source, "warning", f"rows fell to {good[-1]['rows']} from a usual {median(before):.0f}")
        )
    return found


def check(store: Store | None = None, now: datetime | None = None) -> list[Finding]:
    """Look at the run history of every source and return what needs attention, worst first."""
    from career_buddy import clock

    store, now = store or Store(), now or clock.utcnow()
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in sorted(store.read("runs"), key=lambda r: r["started_at"]):
        if run["source"] != "adzuna_calls":  # a call counter, not a source
            by_source[run["source"]].append(run)
    order = {"problem": 0, "warning": 1, "info": 2}
    found = [item for source, runs in by_source.items() for item in _check_source(source, runs, now)]
    return sorted(found, key=lambda item: (order[item.level], item.source))
