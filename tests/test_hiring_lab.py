"""Indeed Hiring Lab parsing, with invented numbers."""

from __future__ import annotations

from datetime import date

import httpx

from career_buddy.http import PoliteClient
from career_buddy.sources import hiring_lab

# 2 and 4 January 2026 are in the same week; 5 January starts the next one.
POSTINGS = """date,jobcountry,indeed_job_postings_index,variable,display_name
2026-01-02,US,70.1,total postings,Software Development
2026-01-04,US,71.5,total postings,Software Development
2026-01-05,US,72.0,total postings,Software Development
2026-01-05,US,90.0,total postings,Nursing
2026-01-05,US,55.0,new postings,Data & Analytics
"""
AI_SHARE = """date,jobcountry,AI_share_postings
2026-01-03,US,4.5
2026-01-04,US,4.6
2026-01-04,GB,3.0
"""


def make_client(failing: str = "") -> PoliteClient:
    def reply(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if failing and failing in path:
            return httpx.Response(404)
        if path.endswith("AI_posting.csv"):
            return httpx.Response(200, text=AI_SHARE)
        country = path.rsplit("_", 1)[1].removesuffix(".csv")
        return httpx.Response(200, text=POSTINGS.replace(",US,", f",{country},"))

    return PoliteClient(transport=httpx.MockTransport(reply), sleep=lambda _: None)


def test_keeps_the_last_day_of_each_week_for_tech_sectors():
    rows = hiring_lab.parse_postings(POSTINGS)
    total = {r["date"]: r["value"] for r in rows if r["series"] == "Software Development, total postings"}
    assert total == {date(2026, 1, 4): 71.5, date(2026, 1, 5): 72.0}
    assert {r["series"] for r in rows} == {
        "Software Development, total postings",
        "Data & Analytics, new postings",
    }
    assert {r["unit"] for r in rows} == {"index, 1 Feb 2020 = 100"}


def test_collect_stores_both_sources(store):
    with make_client() as client:
        hiring_lab.collect(store, client)
    postings = store.read("market_series", "indeed_postings")
    assert {row["country"] for row in postings} == set(hiring_lab.COUNTRIES)
    shares = {(row["country"], row["value"]) for row in store.read("market_series", "indeed_ai_share")}
    assert shares == {("US", 4.6), ("GB", 3.0)}


def test_a_country_that_fails_keeps_its_old_rows(store):
    with make_client() as client:
        hiring_lab.collect(store, client)
    before = store.read("market_series", "indeed_postings")
    with make_client(failing="/DE/") as client:
        hiring_lab.collect(store, client)
    assert store.read("market_series", "indeed_postings") == before
    partial = [run for run in store.read("runs") if run["status"] == "partial"]
    assert [run["source"] for run in partial] == ["indeed_postings"]


def test_a_changed_format_is_recorded_as_a_failure(store):
    def reply(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="day,country\n2026-01-01,US\n")

    with PoliteClient(transport=httpx.MockTransport(reply), sleep=lambda _: None) as client:
        assert hiring_lab.collect(store, client) == 0
    assert {run["status"] for run in store.read("runs")} == {"failed"}
    assert store.read("market_series") == []
