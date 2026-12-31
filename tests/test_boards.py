"""Every adapter against small invented payloads."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from career_buddy.http import PoliteClient
from career_buddy.sources.boards import adapters, iter_board_companies

FIXTURES = Path(__file__).parent / "fixtures" / "boards"


def payload(provider: str):
    return json.loads((FIXTURES / f"{provider}.json").read_text(encoding="utf-8"))


def company(provider: str, **board) -> dict:
    return {"id": "acme", "name": "Acme", "board": {"provider": provider, "id": "acme", **board}}


def client_for(handler) -> PoliteClient:
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)


def client_returning(body, status: int = 200) -> PoliteClient:
    return client_for(lambda request: httpx.Response(status, json=body))


def fetch(provider: str, client: PoliteClient, known: set[str] = frozenset(), **board):
    return adapters()[provider].fetch(company(provider, **board), client, set(known))


def test_greenhouse_reads_jobs_and_counts_the_bad_row(buddy_home):
    result = fetch("greenhouse", client_returning(payload("greenhouse")))
    assert result.ok
    assert result.rejected == 1
    intern, backend = result.jobs
    assert intern.job_id == "greenhouse:acme:11"
    assert (intern.company_id, intern.feed_id, intern.company_name) == ("acme", "acme", "Acme")
    assert intern.description == "Requirements\n- Python & SQL"
    assert intern.posted_at == datetime(2026, 12, 1, 4, 30)
    assert intern.deadline == date(2027, 1, 15)
    assert (intern.country, intern.department) == ("IN", "Data")
    # "Hybrid" names no country, so the office is added.
    assert (backend.location, backend.country, backend.remote) == ("Hybrid; Pune, India", "IN", False)


def test_broken_copy_of_a_known_posting_stays_open(buddy_home):
    result = fetch("greenhouse", client_returning(payload("greenhouse")), known={"greenhouse:acme:13"})
    assert result.open_ids == ["greenhouse:acme:13"]


def test_lever_keeps_the_requirement_lists(buddy_home):
    (job,) = fetch("lever", client_returning(payload("lever"))).jobs
    assert job.description == (
        "About the team.\nWhat we need\n- Python\n- 2027 batch\nWe are an equal opportunity employer."
    )
    assert job.location == "Noida, Uttar Pradesh; Mumbai, Maharashtra"
    assert (job.country, job.remote, job.employment_type) == ("IN", False, "Internship")
    assert job.posted_at == datetime(2026, 12, 1, 10, 30)


def test_lever_falls_back_to_html_when_the_plain_text_is_empty(buddy_home):
    row = payload("lever")[0] | {"descriptionPlain": "", "description": "<p>Only HTML here.</p>", "lists": []}
    (job,) = fetch("lever", client_returning([row])).jobs
    assert job.description.startswith("Only HTML here.")


def test_ashby_skips_unlisted_and_finds_india_in_a_second_location(buddy_home):
    result = fetch("ashby", client_returning(payload("ashby")))
    (job,) = result.jobs
    assert result.rejected == 0
    assert job.location == "San Francisco; Bangalore"
    assert job.country == "IN"
    assert job.remote is False  # hybrid, although Ashby also says isRemote
    assert job.description == "Build things.\nCompensation: INR 10L"


def test_workable(buddy_home):
    (job,) = fetch("workable", client_returning(payload("workable"))).jobs
    assert (job.job_id, job.country, job.remote) == ("workable:acme:W1", "FR", True)
    assert job.posted_at == datetime(2026, 12, 5)


def smartrecruiters_client(seen: list[str], fail_detail: bool = False) -> PoliteClient:
    data = payload("smartrecruiters")

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        last = request.url.path.rsplit("/", 1)[-1]
        if last == "postings":
            offset = int(request.url.params["offset"])
            page = data["list"][offset : offset + 1]  # one per page, to exercise paging
            return httpx.Response(200, json={"totalFound": len(data["list"]), "content": page})
        if fail_detail:
            return httpx.Response(404)
        return httpx.Response(200, json=data["detail"] | {"id": last})

    return client_for(handler)


def test_smartrecruiters_pages_once_and_only_asks_for_new_details(buddy_home):
    seen: list[str] = []
    result = fetch(
        "smartrecruiters",
        smartrecruiters_client(seen),
        known={"smartrecruiters:acme:902"},
        filter={"country": "in"},
    )
    assert [job.job_id for job in result.jobs] == ["smartrecruiters:acme:901"]
    assert result.open_ids == ["smartrecruiters:acme:902"]
    assert result.jobs[0].description == "Job Description\nWrite code.\nQualifications\n- SQL"
    assert (result.jobs[0].country, result.jobs[0].remote) == ("IN", None)
    pages = [url for url in seen if "offset=" in url]
    assert len(pages) == 2 and all("country=in" in url for url in pages)
    assert len(seen) == 3


def test_smartrecruiters_failing_details_is_not_an_empty_board(buddy_home):
    result = fetch("smartrecruiters", smartrecruiters_client([], fail_detail=True))
    assert not result.ok
    assert result.rejected == 2


def test_smartrecruiters_failed_second_page_fails_the_whole_fetch(buddy_home):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "0":
            return httpx.Response(200, json={"totalFound": 2, "content": [{"id": "1", "name": "x"}]})
        return httpx.Response(500)

    result = fetch("smartrecruiters", client_for(handler))
    assert (result.ok, result.status, result.jobs, result.open_ids) == (False, 500, [], [])


PROVIDERS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable")


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("status", [403, 404, 500])
def test_http_failure_is_not_zero_jobs(buddy_home, provider, status):
    result = fetch(provider, client_returning({}, status))
    assert (result.ok, result.status) == (False, status)
    assert result.error


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("body", [{"unexpected": True}, "a string", {"jobs": None, "content": None}])
def test_malformed_payload_is_a_failure(buddy_home, provider, body):
    result = fetch(provider, client_returning(body))
    assert not result.ok
    assert result.error.startswith("malformed payload")


def test_html_error_page_is_a_failure(buddy_home):
    result = fetch("greenhouse", client_for(lambda r: httpx.Response(200, text="<html>oops</html>")))
    assert not result.ok


def test_every_row_unreadable_means_the_format_changed(buddy_home):
    result = fetch("greenhouse", client_returning({"jobs": [{"id": 1}, {"id": 2}]}))
    assert (result.ok, result.rejected) == (False, 2)


def test_a_really_empty_board_is_ok(buddy_home):
    result = fetch("greenhouse", client_returning({"jobs": []}))
    assert result.ok and result.jobs == []


def test_watchlist_boards_all_have_an_adapter(buddy_home):
    listed = list(iter_board_companies())
    assert len(listed) >= 25
    assert {c["board"]["provider"] for c in listed} <= set(adapters())


# --- Job feeds on an employer's own site ----------------------------------------------------------

ITEM = (
    "<item><title>{title} ({place})</title><link>https://careers.acme.example/job/{n}/</link>"
    "<description>&lt;p&gt;Batch records &amp;amp; GMP&lt;/p&gt;</description><g:id>{n}</g:id>"
    "<g:location>{place}</g:location><g:expiration_date>2027-01-30</g:expiration_date></item>"
)
PLACES = ("Halol, GJ, IN, 389350", "Gary, IN, US", "Colombo", "Mumbai, IN")


def job_feed(
    robots: str = "User-agent: *\nDisallow: /services/", start: str = ""
) -> tuple[PoliteClient, list]:
    items = "".join(ITEM.format(title="Officer - QA", place=place, n=n) for n, place in enumerate(PLACES))
    feed = f'{start}<rss xmlns:g="http://base.google.com/ns/1.0"><channel>{items}</channel></rss>'
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, text=robots if request.url.path == "/robots.txt" else feed)

    return client_for(answer), asked


def read_feed(client: PoliteClient):
    place = {"id": "careers.acme.example", "filter": {"country": "in"}}
    return fetch("jobfeed", client, **place)


def test_a_job_feed_keeps_only_posts_that_name_india(buddy_home):
    client, asked = job_feed()
    result = read_feed(client)
    assert result.ok and asked == ["/robots.txt", "/sitemal.xml"]
    assert [job.location for job in result.jobs] == ["Halol, GJ, IN, 389350", "Mumbai, IN"]
    first = result.jobs[0]
    assert (first.title, first.country, first.description) == ("Officer - QA", "IN", "Batch records & GMP")
    assert (
        first.deadline is None and first.posted_at is None
    )  # the feed's end date is only today plus thirty days


def test_a_job_feed_is_left_alone_when_the_site_says_so(buddy_home):
    client, asked = job_feed(robots="User-agent: *\nDisallow: /")
    assert not read_feed(client).ok
    assert asked == ["/robots.txt"]


def test_a_job_feed_with_its_own_entities_is_refused(buddy_home):
    assert not read_feed(job_feed(start='<!DOCTYPE x [<!ENTITY a "b">]>')[0]).ok
