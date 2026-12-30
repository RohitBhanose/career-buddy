"""Adzuna: no key means no request, the daily allowance is shared, and the key never escapes."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx
import pytest

from career_buddy.http import FetchError, PoliteClient
from career_buddy.sources import adzuna

NOW = datetime(2026, 12, 27, 6, 0)
APP_ID, APP_KEY = "test-app-id-123", "test-app-key-456"


def result(number: int) -> dict:
    return {
        "id": str(number),
        "title": f"<strong>Data</strong> Intern {number}",
        "company": {"display_name": "Invented Co"},
        "location": {"display_name": "Bengaluru, Karnataka"},
        "description": "Snippet",
        "created": "2026-12-26T10:00:00Z",
        "redirect_url": f"https://www.adzuna.in/land/ad/{number}?se=abc&utm_medium=api&utm_source={APP_ID}",
    }


def make_client(handler) -> PoliteClient:
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)


@pytest.fixture
def keys(store, monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", APP_ID)
    monkeypatch.setenv("ADZUNA_APP_KEY", APP_KEY)


def runs_of(store, source: str) -> list[dict]:
    return [row for row in store.read("runs") if row["source"] == source]


def test_without_a_key_nothing_is_requested(store):
    def never(request):
        raise AssertionError("no request expected")

    assert adzuna.collect(store, make_client(never), NOW) == []
    (run,) = runs_of(store, "adzuna")
    assert run["status"] == "skipped"
    assert "ADZUNA_APP_ID" in run["error"]


def test_results_are_saved_privately_without_closing_anything(store, keys):
    client = make_client(lambda request: httpx.Response(200, json={"results": [result(1)]}))

    (saved,) = adzuna.collect(store, client, NOW, queries=["data intern"])

    (job,) = store.read("jobs")
    assert saved.fetch_ok and job["private_only"] and job["country"] == "IN"
    assert job["title"] == "Data Intern 1"
    assert job["url"] == "https://www.adzuna.in/land/ad/1?se=abc"
    assert store.read("job_snapshots") == []


def test_the_daily_allowance_is_shared_between_runs(store, keys):
    requests = []

    def full_page(request):
        requests.append(request)
        return httpx.Response(200, json={"results": [result(n) for n in range(adzuna.PAGE_SIZE)]})

    client = make_client(full_page)
    queries = [f"query {n}" for n in range(10)]

    adzuna.collect(store, client, NOW, queries=queries)
    assert len(requests) == 25  # 10 queries, 3 pages each, stopped at the cap

    assert adzuna.collect(store, client, NOW + timedelta(hours=2), queries=queries) == []
    assert len(requests) == 25
    assert sorted(run["status"] for run in runs_of(store, "adzuna")) == ["ok", "skipped"]
    assert adzuna.calls_made(store, NOW) == 25

    adzuna.collect(store, client, NOW + timedelta(days=1), queries=queries[:1])
    assert len(requests) == 28


def test_a_refusal_stops_the_search(store, keys):
    requests = []

    def refuse(request):
        requests.append(request)
        return httpx.Response(401)

    (saved,) = adzuna.collect(store, make_client(refuse), NOW, queries=["a", "b", "c"])

    assert len(requests) == 1 and not saved.fetch_ok
    assert runs_of(store, "adzuna")[0]["status"] == "failed"


@pytest.mark.parametrize("status", [200, 401, 500])
def test_the_key_never_reaches_logs_or_data(store, keys, caplog, status):
    caplog.set_level(logging.DEBUG)
    body = {"results": [result(1)]} if status == 200 else {}
    client = make_client(lambda request: httpx.Response(status, json=body))

    adzuna.collect(store, client, NOW, queries=["data intern"])

    everything = caplog.text + repr(store.read("runs")) + repr(store.read("jobs"))
    assert "HTTP Request" in caplog.text  # httpx did log the call, with the key hidden
    assert APP_KEY not in everything
    assert APP_ID not in everything


# --- Adding a key in the app ----------------------------------------------------------------------


class Answers:
    """Stands in for the client: one status, and what it was asked."""

    def __init__(self, status: int | None):
        self.status, self.asked = status, []

    def get_json(self, url, params, attempts):
        self.asked.append((url, params, attempts))
        if self.status != 200:
            raise FetchError(f"{url}?app_key={params['app_key']}", self.status, "refused")
        return {"results": []}


@pytest.mark.parametrize(
    ("status", "words"), [(401, "Copy both"), (500, "did not answer"), (None, "did not answer")]
)
def test_a_wrong_key_is_refused_without_repeating_it(store, status, words):
    now = datetime(2027, 1, 5, 6, 0)
    with pytest.raises(ValueError, match=words) as problem:
        adzuna.check_key("id123", "secret456", store, Answers(status), now)
    assert "secret456" not in str(problem.value) and problem.value.__suppress_context__


def test_testing_a_key_is_one_counted_request(store):
    now, client = datetime(2027, 1, 5, 6, 0), Answers(200)
    adzuna.check_key("id123", "secret456", store, client, now)
    assert len(client.asked) == 1 and adzuna.calls_made(store, now) == 1
