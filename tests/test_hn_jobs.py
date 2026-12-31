"""Hacker News posts as jobs. Every post here is invented."""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest

from career_buddy.http import PoliteClient
from career_buddy.sources import hn_jobs

NOW = datetime(2026, 12, 20)


def comment(text: str, number: int = 1) -> dict:
    return {"id": number, "text": text, "created_at": "2026-12-02T10:00:00.000Z"}


def test_a_post_with_the_usual_first_line():
    job = hn_jobs.to_job(
        comment(
            "Acme (https:&#x2F;&#x2F;acme.example) | Backend Engineer Intern | Bengaluru, India | Full-time<p>We use Python."
        )
    )
    assert (job.company_name, job.title, job.country) == ("Acme", "Backend Engineer Intern", "IN")
    assert job.url == "https://news.ycombinator.com/item?id=1" and job.private_only
    assert "We use Python." in job.description


@pytest.mark.parametrize(
    "text",
    [
        "We are hiring engineers in Pune, write to me",  # no first line to read
        "Acme | Backend Engineer | Berlin, Germany",
        "Acme | Backend Engineer | Remote (US only)",
        "Acme | Pune, India | great culture",  # no role: never guessed
    ],
)
def test_posts_that_are_left_out(text):
    assert hn_jobs.to_job(comment(text)) is None


def client(story: httpx.Response) -> PoliteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if "search_by_date" in request.url.path:
            hits = [
                {"title": "Ask HN: Who is hiring? (November 2026)", "objectID": "1", "num_comments": 5},
                {"title": "Ask HN: Who is hiring? (December 2026)", "objectID": "2", "num_comments": 5},
            ]
            return httpx.Response(200, json={"hits": hits, "nbPages": 1})
        assert request.url.path.endswith("/items/2"), "only the newest thread is read"
        return story

    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)


def test_collect_saves_privately(buddy_home, store):
    posts = [comment("Acme | ML Engineer | Remote (Worldwide)", 5), {"id": 6, "text": None}]
    saved = hn_jobs.collect(store, client(httpx.Response(200, json={"children": posts})), hn_jobs.clock.utcnow().replace(year=2026, month=12, day=31))  # fmt: skip
    assert (saved.fetch_ok, saved.open_jobs) == (True, 1)
    assert store.read("jobs")[0]["private_only"] is True


@pytest.mark.parametrize("answer", [httpx.Response(500), httpx.Response(200, json={"oops": 1})])
def test_trouble_is_not_an_empty_thread(buddy_home, answer):
    assert not hn_jobs.fetch(client(answer), NOW).ok
