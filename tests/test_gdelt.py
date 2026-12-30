"""GDELT queries, parsing and failure handling, with a fake transport. All articles are made up."""

from datetime import datetime
from pathlib import Path

import httpx
import pytest

from career_buddy import fields
from career_buddy.http import PoliteClient
from career_buddy.sources import gdelt

ANSWER = (Path(__file__).parent / "fixtures" / "news" / "gdelt_artlist.json").read_text(encoding="utf-8")
NOW = datetime(2026, 3, 15, 6, 0)


def client(handler):
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)


def test_queries_fit_the_limit_and_cover_every_company(buddy_home):
    companies = fields.companies()
    queries = gdelt.build_queries(companies)
    assert all(len(q.text) <= gdelt.MAX_QUERY_LENGTH for q in queries)
    assert [q.name for q in queries[-2:]] == ["india_tech", "global_tech"]
    joined = " ".join(q.text for q in queries)
    assert all(company["name"] in joined for company in companies)


def test_parse_cleans_urls_and_skips_unusable_rows():
    (row,) = gdelt.parse_articles(ANSWER, gdelt.Query("global_tech", "x"))
    assert row["url"] == "https://www.example.com/story?id=1"
    assert (row["domain"], row["country"], row["seen_at"]) == (
        "example.com",
        "IN",
        datetime(2026, 3, 12, 10, 15),
    )
    with pytest.raises(ValueError, match="not JSON"):
        gdelt.parse_articles("Your query was too short.", gdelt.Query("x", "x"))


def test_collect_saves_once_however_often_it_runs(store):
    with client(lambda request: httpx.Response(200, text=ANSWER)) as web:
        first = gdelt.collect(store, web, NOW)
        second = gdelt.collect(store, web, NOW)
    assert sum(r.new for r in first) == 1 and sum(r.new for r in second) == 0
    assert len(store.read("articles")) == 1
    assert store.read("runs")[0]["status"] == "ok"


def test_collect_stops_after_repeated_refusals(store):
    with client(lambda request: httpx.Response(429)) as web:
        results = gdelt.collect(store, web, NOW, months=12)
    assert [r.ok for r in results] == [False, False]
    (run,) = store.read("runs")
    assert run["status"] == "failed" and "429" in run["error"]


def test_plain_text_with_status_200_is_a_failure(store):
    with client(lambda request: httpx.Response(200, text="Timespan too long")) as web:
        results = gdelt.collect(store, web, NOW)
    assert not any(r.ok for r in results)


def test_backfill_searches_newest_first_within_the_budget(store):
    seen = []

    def handler(request):
        seen.append(request.url.params["enddatetime"])
        return httpx.Response(200, text="{}")

    ticks = iter(range(0, 10_000, 100))
    with client(handler) as web:
        gdelt.collect(store, web, NOW, months=12, budget_minutes=30, timer=lambda: next(ticks))
    assert seen == sorted(seen, reverse=True) and seen[0] == "20260315060000"
    assert store.read("runs")[0]["error"] == "time budget reached"
