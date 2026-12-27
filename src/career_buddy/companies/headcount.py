"""Quarterly headcount of the five large Indian IT companies.

The numbers are typed into `data/curated/headcount.yaml`, each with the page it was read from.
This module checks them, copies them into the `headcount` table and picks what to show.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import duckdb
import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from career_buddy import clock, config, runlog
from career_buddy.storage.schema import TABLES
from career_buddy.storage.store import Store

NUMBERS = ("headcount", "net_change", "freshers_hired")
QUARTER_ENDS = {(3, 31), (6, 30), (9, 30), (12, 31)}
MAX_QUOTE_WORDS = 24


class HeadcountRow(BaseModel):
    """One company, one quarter, as one source reports it. None means the source did not say."""

    model_config = ConfigDict(extra="forbid")

    company_id: Literal["tcs", "infosys", "hcltech", "wipro", "techmahindra"]
    period_end: date
    headcount: int | None = Field(None, gt=0)
    net_change: int | None = None
    freshers_hired: int | None = Field(None, ge=0)
    source_url: str = Field(pattern=r"^https?://\S+$")
    source_type: Literal["filing", "fact_sheet", "press_release", "news"]
    quote: str = Field(min_length=1)
    checked_at: datetime
    note: str | None = None

    @field_validator("period_end")
    @classmethod
    def ends_a_quarter(cls, value: date) -> date:
        if (value.month, value.day) not in QUARTER_ENDS:
            raise ValueError(f"{value} is not the last day of a quarter")
        return value

    @field_validator("quote")
    @classmethod
    def stays_short(cls, value: str) -> str:
        if len(value.split()) > MAX_QUOTE_WORDS:
            raise ValueError("quote must be under 25 words")
        return value

    @model_validator(mode="after")
    def states_a_number(self) -> HeadcountRow:
        if all(getattr(self, name) is None for name in NUMBERS):
            raise ValueError("a row needs headcount, net_change or freshers_hired")
        return self


def load(path: Path | None = None) -> list[HeadcountRow]:
    """Read and validate the curated file. One bad row fails the whole load."""
    path = path or config.data_dir() / "curated" / "headcount.yaml"
    rows = [HeadcountRow(**item) for item in yaml.safe_load(path.read_text(encoding="utf-8")) or []]
    keys = [(row.company_id, row.period_end, row.source_url) for row in rows]
    repeated = sorted(
        {
            f"{company} {period} {url}"
            for company, period, url in keys
            if keys.count((company, period, url)) > 1
        }
    )
    if repeated:
        raise ValueError(f"the same source is listed twice: {repeated}")
    return rows


def previous_quarter_end(period_end: date) -> date:
    return date(period_end.year, period_end.month - 2, 1) - timedelta(days=1)


def _by_quarter(rows: list[dict[str, Any]]) -> dict[tuple[str, date], list[dict[str, Any]]]:
    groups: dict[tuple[str, date], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["company_id"], row["period_end"]), []).append(row)
    return groups


def _preference(row: dict[str, Any]) -> tuple[bool, str]:
    """The company's own documents come before news; the URL only makes ties repeatable."""
    return row["source_type"] == "news", row["source_url"]


def _best(rows: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    """The most trusted row that states `name`."""
    return min((row for row in rows if row[name] is not None), key=_preference, default=None)


def arithmetic_note(
    row: dict[str, Any], quarters: dict[tuple[str, date], list[dict[str, Any]]]
) -> str | None:
    """Say so when a stated net change does not match the two headcounts. No number is altered."""
    if row["net_change"] is None:
        return None
    company, period = row["company_id"], row["period_end"]
    current = row if row["headcount"] is not None else _best(quarters.get((company, period), []), "headcount")
    before = _best(quarters.get((company, previous_quarter_end(period)), []), "headcount")
    if current is None or before is None:
        return None
    change = current["headcount"] - before["headcount"]
    if change == row["net_change"]:
        return None
    return (
        f"Arithmetic check: headcount went from {before['headcount']:,} to {current['headcount']:,} "
        f"({change:+,}), but this source states {row['net_change']:+,}."
    )


def collect(store: Store, now: datetime | None = None) -> int:
    """Replace the `headcount` table with the curated rows and return how many were stored.

    The curated file is the whole truth, so running this again changes nothing.
    """
    today = (now or clock.utcnow()).date()
    with runlog.record("headcount", store) as run:
        rows = [row.model_dump() for row in load(store.root / "curated" / "headcount.yaml")]
        unfinished = sorted({str(row["period_end"]) for row in rows if row["period_end"] >= today})
        if unfinished:
            raise ValueError(f"quarters that have not ended cannot be reported: {unfinished}")
        quarters = _by_quarter(rows)
        columns = TABLES["headcount"].schema.names
        table = []
        for row in rows:
            note = " ".join(filter(None, [row["note"], arithmetic_note(row, quarters)])) or None
            table.append({name: row[name] for name in columns} | {"note": note})
        run.rows = store.write("headcount", "headcount", table)
    return run.rows


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge the sources for one quarter, keeping the URL behind every number."""
    main = _best(rows, "headcount") or min(rows, key=_preference)
    summary = {
        name: main[name] for name in ("company_id", "period_end", "headcount", "source_url", "source_type")
    }
    for name in ("net_change", "freshers_hired"):
        best = _best(rows, name)
        summary[name] = best[name] if best else None
        summary[f"{name}_source_url"] = best["source_url"] if best else None
    summary["conflict"] = any(len({row[name] for row in rows} - {None}) > 1 for name in NUMBERS)
    summary["rows"] = sorted(rows, key=_preference)
    return summary


def latest(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Each company's newest quarter.

    `source_url` belongs to `headcount`; `net_change` and `freshers_hired` carry their own URL
    because the company's document often states only the total. `conflict` is True when two
    sources give different values, and `rows` holds what each one said.
    """
    cursor = connection.execute(
        "SELECT * FROM headcount "
        "QUALIFY period_end = max(period_end) OVER (PARTITION BY company_id) "
        "ORDER BY company_id, source_url"
    )
    names = [column[0] for column in cursor.description]
    rows = [dict(zip(names, values, strict=True)) for values in cursor.fetchall()]
    return [_summary(group) for group in _by_quarter(rows).values()]
