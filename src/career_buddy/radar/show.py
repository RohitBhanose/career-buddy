"""Terminal tables for `buddy radar`. Each source keeps its own table and states its bias."""

from __future__ import annotations

import json
from datetime import date

import duckdb
from rich.table import Table

from career_buddy import config
from career_buddy.radar import forecast
from career_buddy.radar import trends as radar
from career_buddy.sources import hackernews

MARKS = {radar.RISING: "^ Rising", radar.FADING: "v Fading", radar.STEADY: "= Steady"}


def _percent(value: float | None, signed: bool = False) -> str:
    return "-" if value is None else f"{value:{'+' if signed else ''}.1%}"


def _trend_table(title: str, before: str, caption: str, found: list[radar.Trend], limit: int) -> Table:
    table = Table(title=title, caption=caption)
    for heading in (
        "Name",
        "Call",
        "Share now",
        before,
        "Change",
        "Just before",
        "Mentions",
        "p (corrected)",
    ):
        table.add_column(heading, justify="left" if heading in {"Name", "Call"} else "right")
    for trend in [t for t in found if t.call != radar.TOO_LITTLE][:limit]:
        table.add_row(
            trend.entity, MARKS[trend.call], _percent(trend.share), _percent(trend.share_before),
            _percent(trend.change, signed=True), _percent(trend.share_previous), f"{trend.mentions} + {trend.mentions_before}",
            "-" if trend.p_corrected is None else f"{trend.p_corrected:.3f}",
        )  # fmt: skip
    return table


def _hackernews(connection: duckdb.DuckDBPyConnection, today: date, kind: str, limit: int) -> Table | str:
    found = radar.hackernews_trends(connection, radar.last_complete_month(today), kind)
    few = sum(trend.call == radar.TOO_LITTLE for trend in found)
    if not found or not found[0].posts or not found[0].posts_before:
        return (
            f"Hacker News {kind}s: Not enough data yet. The last three months and the same months a year "
            "earlier must both be loaded. Run: buddy collect"
        )
    caption = (
        f"{found[0].period} ({found[0].posts:,} posts) against {found[0].compared_with} "
        f"({found[0].posts_before:,} posts). {few} more had fewer than {radar.MIN_MENTIONS} mentions. "
        f"{hackernews.BIAS_NOTE}"
    )
    return _trend_table(f"Hacker News hiring posts: {kind}s", "Year earlier", caption, found, limit)


def _verdict() -> str:
    """What the backtest says about using these calls as forecasts."""
    path = config.data_dir() / "evaluations" / "backtest.json"
    if not path.exists():
        return "The rule has not been backtested yet."
    score = json.loads(path.read_text(encoding="utf-8"))
    if not score["decisions"]:
        return "Backtest: Not enough data yet, no past call could be scored."
    return (
        f"Backtest: this radar {score['verdict']}. Brier score {score['brier_rule']:.3f}, no-change baseline "
        f"{score['brier_baseline']:.3f} (lower is better), {score['decisions']} past calls."
    )


def _forecast() -> list[Table | str]:
    """The trained model's own test, and its forecasts only if it passed."""
    result = forecast.load(config.data_dir())
    lines: list[Table | str] = [f"Growth forecast. {line}" for line in forecast.summary(result)]
    items = forecast.shown(result)
    if items:
        table = Table(title="Chance of growing over the next months")
        for heading in ("Source", "Name", "Chance", "Usual chance", "Known by"):
            table.add_column(heading)
        for source, item in items:
            table.add_row(
                source,
                item["entity"],
                f"{item['probability']:.0%}",
                f"{item['usual']:.0%}",
                item["outcome_by"],
            )
        lines.append(table)
    return lines


def _openness(connection: duckdb.DuckDBPyConnection) -> Table | str:
    rows = radar.fresher_openness(connection)
    if not rows:
        return "How open each role is to freshers: Not enough data yet, no postings are classified. Run: buddy classify"
    table = Table(title="How open each role is to freshers", caption="Open postings on the watchlist today")
    for heading in ("Role", "Open postings", "You could apply now or later", "Post does not say"):
        table.add_column(heading, justify="left" if heading == "Role" else "right")
    for item in rows:
        table.add_row(item.role, str(item.open_postings), _percent(item.share), _percent(item.unclear_share))
    return table


def _market(connection: duckdb.DuckDBPyConnection) -> Table | str:
    rows = [row for row in radar.market_series_summary(connection) if row.country in {"US", "GB"}]
    if not rows:
        return "Indeed Hiring Lab: Not enough data yet, no series are loaded. Run: buddy collect"
    table = Table(title="Indeed Hiring Lab (CC BY 4.0)", caption=rows[0].bias)
    for heading in ("Country", "Series", "Unit", "Latest", "Date", "Change in a year"):
        table.add_column(heading)
    for row in rows:
        change = "-" if row.change is None else f"{row.change:+.1f}"
        table.add_row(
            row.country, row.series, row.unit or "", f"{row.latest:.1f}", str(row.latest_date), change
        )
    return table


def radar_tables(connection: duckdb.DuckDBPyConnection, today: date, limit: int) -> list[Table | str]:
    """Every panel, in the order they are most useful."""
    boards = radar.board_trends(connection, today, "role")
    return [
        _hackernews(connection, today, "role", limit),
        _hackernews(connection, today, "skill", limit),
        _verdict(),
        *_forecast(),
        f"Watchlist job boards: {boards.message}" if boards.status != "ok"
        else _trend_table("Watchlist job boards: roles", "28 days before", boards.message, boards.trends, limit),
        _openness(connection),
        _market(connection),
    ]  # fmt: skip
