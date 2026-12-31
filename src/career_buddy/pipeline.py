"""The daily pipeline. Each step is independent: one failing never stops the others."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from career_buddy import clock, fields
from career_buddy.http import PoliteClient
from career_buddy.storage.rebuild import connect, rebuild
from career_buddy.storage.store import Store

log = logging.getLogger(__name__)
COUNTERS = {"adzuna_calls"}  # rows in `runs` that count calls and are not sources


HIRING_LAB_EVERY_DAYS = 6


def days_since_success(store: Store, source: str, now: datetime) -> float:
    """Days since `source` last worked; infinity if it never did."""
    good = [r["finished_at"] for r in store.read("runs") if r["source"] == source and r["status"] == "ok"]
    return (now - max(good)).total_seconds() / 86_400 if good else float("inf")


@dataclass(frozen=True)
class StepResult:
    name: str
    status: str  # ok | partial | failed | skipped
    detail: str
    seconds: float


def _summarise(runs: list[dict[str, Any]]) -> tuple[str, str]:
    """Combine the run log rows written during one step into one status line."""
    runs = [run for run in runs if run["source"] not in COUNTERS]
    if not runs:
        return "ok", "done"
    by_status = {s: [r for r in runs if r["status"] == s] for s in ("ok", "partial", "failed", "skipped")}
    rows = sum(run["rows"] or 0 for run in runs)
    detail = f"{rows:,} rows from {len(by_status['ok']) + len(by_status['partial'])} of {len(runs)} sources"
    if len(by_status["skipped"]) == len(runs):
        return "skipped", runs[0]["error"] or "skipped"
    bad = by_status["failed"] + by_status["partial"]
    if bad:
        detail += "; trouble: " + ", ".join(
            f"{run['source']} ({(run['error'] or '?')[:80]})" for run in bad[:4]
        )
        if len(bad) > 4:
            detail += f" and {len(bad) - 4} more"
    if len(by_status["failed"]) == len(runs):
        return "failed", detail
    return ("partial" if bad else "ok"), detail


def _recent_runs(store: Store, started: datetime) -> list[dict[str, Any]]:
    """Runs logged on the starting day and, if the pipeline ran past midnight UTC, on the next one."""
    return [run for day in sorted({started.date(), clock.today_utc()}) for run in store.read("runs", day)]


def run_step(name: str, action: Callable[[], Any], store: Store, started: datetime) -> StepResult:
    """Run one step, catch everything, and read what it logged to decide how it went."""
    before = {run["run_id"] for run in _recent_runs(store, started)}
    clock_start = time.monotonic()
    try:
        action()
    except Exception as exc:  # by design: report the failure and continue with the next step
        log.debug("step failed", exc_info=True)
        return StepResult(
            name, "failed", f"{type(exc).__name__}: {exc}"[:300], time.monotonic() - clock_start
        )
    new = [run for run in _recent_runs(store, started) if run["run_id"] not in before]
    status, detail = _summarise(new)
    return StepResult(name, status, detail, time.monotonic() - clock_start)


def collect_steps(store: Store, client: PoliteClient, now: datetime) -> list[tuple[str, Callable[[], Any]]]:
    """Every source, most valuable first. Imports are local so a broken module only fails its own step."""

    def boards():
        from career_buddy.collect import collect_boards

        return collect_boards(store, client, now)

    def indian_employers():
        from career_buddy.collect import QUICK, collect_directory

        return collect_directory(store, client, now, "keka_boards", QUICK)

    def more_boards():
        from career_buddy.collect import collect_directory
        from career_buddy.directory import SCANNED

        return collect_directory(store, client, now, "more_boards", SCANNED)

    def hacker_news_jobs():
        from career_buddy.sources import hn_jobs

        return hn_jobs.collect(store, client, now)

    def student_list():
        from career_buddy.sources import student_list

        return student_list.collect(store, client, now)

    def himalayas():
        from career_buddy.sources import himalayas

        return himalayas.collect(store, client, now)

    def adzuna():
        from career_buddy.sources import adzuna

        return adzuna.collect(store, client, now)

    def emails():
        from career_buddy.sources import email_alerts

        return email_alerts.collect(store, now)

    def feeds():
        from career_buddy.sources import news_feeds

        return news_feeds.collect(store, client, now)

    def gdelt():
        from career_buddy.sources import gdelt

        return gdelt.collect(store, client, now, budget_minutes=10)

    def warn():
        from career_buddy.sources import warn

        return warn.collect(store, client, now.date())

    def events():
        from career_buddy.companies.events import build_events

        return build_events(store, now.date())

    def headcount():
        from career_buddy.companies import headcount

        return headcount.collect(store, now)

    def hackernews():
        from career_buddy.sources import hackernews

        return hackernews.collect(store, client, now)

    def hiring_lab():
        from career_buddy.sources import hiring_lab

        ages = [days_since_success(store, source, now) for source in hiring_lab.RUN_NAMES]
        if max(ages) < HIRING_LAB_EVERY_DAYS:
            return None  # published weekly, and each download is about 60 MB

        return hiring_lab.collect(store, client, now)

    steps = [
        ("Company job boards", boards), ("Employers on Keka", indian_employers), ("Student list", student_list),
        ("Himalayas remote jobs", himalayas), ("Adzuna", adzuna),
        ("Job-alert emails", emails), ("Hacker News jobs", hacker_news_jobs),
        ("More company boards", more_boards), ("News feeds", feeds), ("GDELT news", gdelt),
        ("US layoff notices", warn), ("Build events", events), ("Headcount", headcount),
        ("Hacker News", hackernews), ("Indeed Hiring Lab", hiring_lab),
    ]  # fmt: skip
    left_out = fields.about()["left_out"]  # what says nothing about my field
    return [(name, action) for name, action in steps if name not in left_out]


def collect(store: Store | None = None, now: datetime | None = None) -> list[StepResult]:
    store, now = store or Store(), now or clock.utcnow()
    with PoliteClient() as client:
        return [run_step(name, action, store, now) for name, action in collect_steps(store, client, now)]


def classify(store: Store | None = None) -> dict[str, int]:
    """Label new postings, then let the optional AI look at unclear ones, if it is switched on."""
    from career_buddy.classify.assist import resolve_unclear
    from career_buddy.classify.pipeline import classify_all

    store = store or Store()
    counts = classify_all(store)
    resolve_unclear(store)
    return counts


def update_predictions(store: Store | None = None) -> tuple[int, int]:
    """Resolve predictions that are due, then log new Rising and Fading calls. Returns (resolved, new)."""
    from career_buddy.radar import backtest, predictions, trends

    store, today = store or Store(), clock.today_utc()
    judged = predictions.resolve_due(store, today)
    backtest.run(store)  # new predictions take their probability from this score
    calls: list[trends.Trend] = []
    with connect() as connection:
        month = trends.last_complete_month(today)
        for kind in ("role", "skill"):
            calls += trends.hackernews_trends(connection, month, kind)
            calls += trends.board_trends(connection, today, kind).trends
    new = predictions.log_predictions(store, calls, today)
    return sum(item.outcome != "pending" for item in judged), new


def update_forecast(store: Store | None = None) -> str:
    """Retrain and test the growth model when a new month is complete. Returns the newest month used."""
    from career_buddy.radar import forecast

    result = forecast.run(store or Store(), clock.today_utc())
    return f"tested with data to {result['data_through'][forecast.radar.HACKERNEWS] or 'no month yet'}"


def write_digest(store: Store | None = None):
    from career_buddy.reports.daily import write_daily

    with connect() as connection:
        return write_daily(connection, store or Store(), clock.today_local())


def write_weekly_report(store: Store | None = None):
    from career_buddy.reports.weekly import write_weekly

    with connect() as connection:
        return write_weekly(connection, store or Store(), clock.today_local())


def finish_steps(store: Store) -> list[tuple[str, Callable[[], Any]]]:
    """What follows once every source has been read."""
    return [
        ("Classify jobs", lambda: classify(store)),
        ("Rebuild database", rebuild),
        ("Predictions", lambda: update_predictions(store)),
        ("Growth forecast", lambda: update_forecast(store)),
        ("Rebuild with predictions", rebuild),
        ("Daily digest", lambda: write_digest(store)),
        ("Rebuild after digest", rebuild),
    ]


def daily(store: Store | None = None) -> list[StepResult]:
    """Collect, classify, rebuild, predict, report. Returns one result per step."""
    store, now = store or Store(), clock.utcnow()
    return collect(store, now) + [run_step(name, action, store, now) for name, action in finish_steps(store)]
