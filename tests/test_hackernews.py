"""Hacker News counting, run against invented threads."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from career_buddy.http import PoliteClient
from career_buddy.sources import hackernews

FIXTURES = Path(__file__).parent / "fixtures" / "history"
NOW = datetime(2026, 3, 20, 12, 0)


@pytest.fixture
def calls() -> list[str]:
    return []


@pytest.fixture
def client(buddy_home, calls):
    threads = json.loads((FIXTURES / "threads.json").read_text(encoding="utf-8"))
    items = json.loads((FIXTURES / "items.json").read_text(encoding="utf-8"))

    def reply(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("search_by_date"):
            return httpx.Response(200, json=threads)
        return httpx.Response(200, json=items[request.url.path.rsplit("/", 1)[1]])

    with PoliteClient(transport=httpx.MockTransport(reply), sleep=lambda _: None) as polite:
        yield polite


def counts(store, month: date) -> dict[tuple[str, str], tuple[int, int]]:
    return {
        (row["entity_type"], row["entity"]): (row["posts_with_mention"], row["total_posts"])
        for row in store.read("mentions", "hackernews")
        if row["month"] == month
    }


def test_only_hiring_threads_inside_the_window(client):
    assert hackernews.find_threads(client, NOW) == {date(2026, 2, 1): 200, date(2026, 3, 1): 300}


def test_counts_top_level_posts_and_keeps_zeros(store, client):
    assert hackernews.collect(store, client, NOW) > 0
    march = counts(store, date(2026, 3, 1))
    assert march["role", "backend"] == (1, 2)  # the reply and the removed comments are not posts
    assert march["role", "ml_engineer"] == (1, 2)
    assert march["skill", "python"] == (1, 2)
    assert march["skill", "rust"] == (0, 2)  # only a reply mentions Rust
    assert march["role", "qa"] == (0, 2)
    assert counts(store, date(2026, 2, 1))["skill", "airflow"] == (1, 1)


def test_no_comment_text_reaches_data(store, client):
    hackernews.collect(store, client, NOW)
    saved = b"".join(path.read_bytes() for path in store.root.rglob("*") if path.is_file())
    assert b"Made Up Labs" not in saved and b"Invented Co" not in saved
    assert hackernews.threads(store)["2026-03-01"]["url"] == "https://news.ycombinator.com/item?id=300"


def test_second_run_only_reads_the_open_month(store, client, calls):
    hackernews.collect(store, client, NOW)
    before = store.read("mentions", "hackernews")
    calls.clear()
    later = datetime(2026, 3, 21, 12, 0)
    hackernews.collect(store, client, later)
    # February was read after it had settled; March is still open.
    assert [path.rsplit("/", 1)[1] for path in calls] == ["search_by_date", "300"]
    assert store.read("mentions", "hackernews") == before


def test_recount_needs_no_network(store, client, calls):
    hackernews.collect(store, client, NOW)
    calls.clear()
    assert hackernews.recount(store) == len(store.read("mentions", "hackernews"))
    assert calls == []


def test_a_failed_thread_is_recorded_and_the_rest_still_counts(store, buddy_home):
    threads = json.loads((FIXTURES / "threads.json").read_text(encoding="utf-8"))
    items = json.loads((FIXTURES / "items.json").read_text(encoding="utf-8"))

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("search_by_date") and "story_" not in str(request.url):
            return httpx.Response(200, json=threads)
        if request.url.path.endswith("items/200"):
            return httpx.Response(200, json=items["200"])
        return httpx.Response(403)

    with PoliteClient(transport=httpx.MockTransport(reply), sleep=lambda _: None) as polite:
        assert hackernews.collect(store, polite, NOW) > 0
    run = store.read("runs")[-1]
    assert run["status"] == "partial" and "2026-03" in run["error"]
    assert counts(store, date(2026, 3, 1)) == {}
