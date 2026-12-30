"""Himalayas: full walk of the pages, honest failures, and locations the eligibility rules understand."""

from __future__ import annotations

from datetime import datetime

import httpx

from career_buddy.http import PoliteClient
from career_buddy.sources import himalayas

NOW = datetime(2026, 1, 10)


def row(number, countries=("India",), expires=1_900_000_000, **extra):
    return {
        "title": f"Data Intern {number}", "companyName": "Acme", "employmentType": "Intern", "seniority": ["Entry-level"],
        "minSalary": 100, "maxSalary": None, "currency": "USD", "salaryPeriod": "monthly",
        "locationRestrictions": list(countries), "description": "<p>Learn <b>SQL</b></p>", "pubDate": 1_760_000_000,
        "expiryDate": expires, "applicationLink": f"https://himalayas.app/companies/acme/jobs/data-{number}?utm_source=api",
        "guid": f"https://himalayas.app/companies/acme/jobs/data-{number}",
    } | extra  # fmt: skip


def client(pages):
    def answer(request):
        page = int(request.url.params["page"])
        reply = pages[page - 1] if page <= len(pages) else []
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json={"jobs": reply})

    return PoliteClient(transport=httpx.MockTransport(answer), sleep=lambda _: None)


def test_walks_past_short_pages_until_an_empty_one(buddy_home):
    result = himalayas.fetch(client([[row(1)], [row(2), row(2)], [row(3)]]), NOW)
    assert result.ok and [job.title for job in result.jobs] == [
        "Data Intern 1",
        "Data Intern 2",
        "Data Intern 3",
    ]
    job = result.jobs[0]
    assert job.job_id == "himalayas:himalayas_india:acme/data-1"
    assert job.url.endswith("utm_source=api"), "the terms require the apply link to stay unchanged"
    assert (job.country, job.remote, job.private_only) == ("IN", True, True)
    assert "Learn SQL" in job.description and "USD 100 (monthly)" in job.description


def test_expired_jobs_are_dropped_and_bad_rows_counted(buddy_home):
    broken = row(3)
    del broken["title"]
    result = himalayas.fetch(client([[row(1), row(2, expires=1_000_000_000), broken]]), NOW)
    assert len(result.jobs) == 1
    assert result.rejected == len(himalayas.searches()), "the same broken row came back from every search"


def test_failure_on_a_later_page_is_not_a_short_list(buddy_home):
    result = himalayas.fetch(client([[row(1)], httpx.Response(429)]), NOW)
    assert not result.ok and result.status == 429 and result.jobs == []


def test_never_ending_pages_are_a_failure(buddy_home, monkeypatch):
    monkeypatch.setattr(himalayas, "MAX_PAGES", 2)
    assert not himalayas.fetch(client([[row(1)], [row(2)], [row(3)]]), NOW).ok


def test_places():
    assert himalayas.place([]) == ("Remote - Worldwide", None)
    assert himalayas.place(["India"]) == ("Remote - India", "IN")
    assert himalayas.place(["Japan", "India", "Nepal", "Iran", "Iraq"]) == (
        "Remote - India; Japan, Nepal, Iran and 1 more",
        "IN",
    )


def test_a_known_job_whose_row_breaks_is_still_open(buddy_home):
    broken = row(1)
    del broken["title"]
    known = {"himalayas:himalayas_india:acme/data-1"}
    assert himalayas.fetch(client([[broken]]), NOW, known).open_ids == list(known)
    assert himalayas.fetch(client([[broken]]), NOW).open_ids == []
