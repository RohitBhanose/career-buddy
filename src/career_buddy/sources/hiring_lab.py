"""Indeed Hiring Lab's published series: job postings by sector and the share of postings naming AI.

Data: https://github.com/hiring-lab/job_postings_tracker and https://github.com/hiring-lab/ai-tracker
Licence: CC BY 4.0, credit "Indeed Hiring Lab". India is in neither dataset.

The source files are daily. Only the last day of each week is kept, which is enough to see a trend
and keeps the files small. Both series are already seven-day averages.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from typing import Any

from career_buddy import runlog
from career_buddy.http import FetchError, PoliteClient
from career_buddy.storage.store import Store

RAW = "https://raw.githubusercontent.com/hiring-lab"
POSTINGS_URL = RAW + "/job_postings_tracker/master/{country}/job_postings_by_sector_{country}.csv"
AI_SHARE_URL = RAW + "/ai-tracker/main/AI_posting.csv"
RUN_NAMES = ("indeed_postings", "indeed_ai_share")  # one row in `runs` for each dataset
COUNTRIES = ("US", "GB", "CA", "AU", "DE")  # sector files; the AI file has its own country list
SECTORS = ("Software Development", "Data & Analytics")
POSTINGS_UNIT = "index, 1 Feb 2020 = 100"
AI_SHARE_UNIT = "% of postings"
CREDIT = "Indeed Hiring Lab, CC BY 4.0"
BIAS_NOTE = (
    f"Source: {CREDIT}. Postings on Indeed in a few rich countries only; India is not included, so "
    "this does not describe the Indian job market. The index shows change since 1 February 2020, not "
    "a number of jobs, and Indeed decides which titles belong to each sector."
)


def _weekly(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the latest day of each ISO week for every country and series."""
    latest: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        key = (row["country"], row["series"], row["date"].isocalendar()[:2])
        if key not in latest or row["date"] > latest[key]["date"]:
            latest[key] = row
    return list(latest.values())


def _csv_rows(text: str, columns: set[str]) -> Iterator[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    missing = columns - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"the file format changed: columns {sorted(missing)} are gone")
    return iter(reader)


def parse_postings(text: str) -> list[dict[str, Any]]:
    """Weekly `market_series` rows for the software and data sectors of one country file."""
    value_column = "indeed_job_postings_index"
    columns = {"date", "jobcountry", "variable", "display_name", value_column}
    return _weekly(
        {
            "date": date.fromisoformat(row["date"]), "source": "indeed_postings",
            "country": row["jobcountry"], "series": f"{row['display_name']}, {row['variable']}",
            "value": float(row[value_column]), "unit": POSTINGS_UNIT,
        }
        for row in _csv_rows(text, columns)
        if row["display_name"] in SECTORS and row[value_column]
    )  # fmt: skip


def parse_ai_share(text: str) -> list[dict[str, Any]]:
    """Weekly share of postings that mention AI, for every country in the file."""
    columns = {"date", "jobcountry", "AI_share_postings"}
    return _weekly(
        {
            "date": date.fromisoformat(row["date"]), "source": "indeed_ai_share",
            "country": row["jobcountry"], "series": "Postings that mention AI",
            "value": float(row["AI_share_postings"]), "unit": AI_SHARE_UNIT,
        }
        for row in _csv_rows(text, columns)
        if row["AI_share_postings"]
    )  # fmt: skip


def _collect_postings(store: Store, client: PoliteClient) -> int:
    with runlog.record(RUN_NAMES[0], store) as run:
        rows: list[dict[str, Any]] = []
        failures: dict[str, str] = {}
        for country in COUNTRIES:
            try:
                found = parse_postings(client.get(POSTINGS_URL.format(country=country)).text)
                if not found:
                    raise ValueError("no software or data rows")
                rows += found
            except (FetchError, ValueError) as error:
                failures[country] = f"{country}: {error}"
        if rows:
            # A country that failed today keeps what it had; the others are replaced (series get revised).
            kept = [r for r in store.read("market_series", "indeed_postings") if r["country"] in failures]
            store.write("market_series", "indeed_postings", kept + rows)
        run.rows = len(rows)
        if failures:
            run.status = "partial" if rows else "failed"
            run.error = "; ".join(failures.values())[:500]
    return run.rows


def _collect_ai_share(store: Store, client: PoliteClient) -> int:
    with runlog.record(RUN_NAMES[1], store) as run:
        rows = parse_ai_share(client.get(AI_SHARE_URL).text)
        if not rows:
            raise ValueError("the AI share file has no rows")
        run.rows = store.write("market_series", "indeed_ai_share", rows)
    return run.rows


def collect(store: Store, client: PoliteClient, now: datetime | None = None) -> int:
    """Download both datasets. Returns the number of weekly points stored from this download.

    `now` is accepted so every collector is called the same way; the files carry their own dates.
    """
    return _collect_postings(store, client) + _collect_ai_share(store, client)
