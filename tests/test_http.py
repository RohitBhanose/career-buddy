"""The shared client: honest retries, and it waits when a server asks it to."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from career_buddy.http import FetchError, PoliteClient, _retry_after


def client(replies, slept):
    """Answers with each reply in turn; the last one repeats."""
    sent = []

    def answer(request):
        sent.append(request)
        return replies[min(len(sent), len(replies)) - 1]

    return PoliteClient(transport=httpx.MockTransport(answer), sleep=slept.append), sent


def test_three_attempts_with_growing_waits(buddy_home):
    slept = []
    polite, sent = client([httpx.Response(503)], slept)
    with pytest.raises(FetchError):
        polite.get("https://a.example/x")
    assert len(sent) == 3
    assert [wait for wait in slept if wait >= 5] == [5, 15]


def test_a_short_retry_after_is_obeyed(buddy_home):
    slept = []
    polite, sent = client([httpx.Response(429, headers={"Retry-After": "60"}), httpx.Response(200)], slept)
    assert polite.get("https://a.example/x").status_code == 200
    assert len(sent) == 2 and 60 in slept


def test_a_long_retry_after_means_no_retry(buddy_home):
    polite, sent = client([httpx.Response(429, headers={"Retry-After": "3600"})], [])
    with pytest.raises(FetchError):
        polite.get("https://a.example/x")
    assert len(sent) == 1


def test_a_pause_holds_every_request_to_that_host_only(buddy_home):
    polite, _ = client([httpx.Response(429, headers={"Retry-After": "90"})], [])
    with pytest.raises(FetchError):
        polite.request("GET", "https://a.example/x", attempts=1)
    assert polite._next_slot["a.example"] - time.monotonic() > 80
    assert "b.example" not in polite._next_slot


def test_retry_after_can_be_a_date():
    soon = format_datetime(datetime.now(UTC) + timedelta(seconds=100), usegmt=True)
    assert 90 < _retry_after(soon) <= 100
    assert _retry_after("30") == 30
    assert _retry_after("") is None and _retry_after("soon") is None
