"""Boards beyond the watchlist: which are kept, how they are named, and what is collected. All made up."""

from __future__ import annotations

from datetime import date, timedelta

import httpx
import pytest

from career_buddy import clock, directory
from career_buddy.apply import forms
from career_buddy.collect import collect_directory
from career_buddy.directory import Board
from career_buddy.http import PoliteClient
from career_buddy.sources.boards import adapters

NOW = clock.utcnow().replace(hour=3, minute=0)  # past snapshot files are frozen, so start today
TODAY = date(2027, 1, 5)


def client_for(handler) -> PoliteClient:
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)


def greenhouse(places: dict[str, list[str] | int], asked: list[str] | None = None) -> PoliteClient:
    """Board name -> the places of its jobs, or an HTTP status."""

    def handler(request: httpx.Request) -> httpx.Response:
        board = request.url.path.split("/")[3]
        if asked is not None:
            asked.append(board)
        found = places[board]
        if isinstance(found, int):
            return httpx.Response(found)
        jobs = [
            {"id": n, "title": f"Intern {n}", "absolute_url": f"https://example.com/{board}/{n}", "location": {"name": p}}
            for n, p in enumerate(found, 1)
        ]  # fmt: skip
        return httpx.Response(200, json={"jobs": jobs})

    return client_for(handler)


@pytest.fixture
def boards(buddy_home):
    def keep(*rows: Board) -> None:
        directory.write(rows)

    keep()
    return keep


def test_the_file_survives_a_round_trip(boards):
    row = Board("greenhouse", "acme", 'Acme, "India"', 3, "2027-01-05")
    boards(row)
    assert directory.read() == [row]
    assert "CC BY 4.0" in directory.path().read_text(encoding="utf-8").splitlines()[0]


def test_only_boards_with_posts_in_india_are_kept(boards):
    client = greenhouse({"pune": ["Pune, India", "Berlin"], "indiana": ["Indianapolis, IN"], "gone": 404})
    listed = [("greenhouse", "pune", "Pune Labs"), ("greenhouse", "indiana", ""), ("greenhouse", "gone", "")]
    found = directory.scan(listed, client, TODAY)
    assert directory.read() == [Board("greenhouse", "pune", "Pune Labs", 1, "2027-01-05")]
    assert found == {"asked": 3, "boards": 1, "in_india": 1}


def test_a_scan_goes_on_where_it_was_and_asks_failures_again(boards):
    asked: list[str] = []
    listed = [("greenhouse", "good-co", ""), ("greenhouse", "ill", "")]
    directory.scan(listed, greenhouse({"good-co": ["Pune"], "ill": 500}, asked), TODAY)
    asked.clear()
    directory.scan(listed, greenhouse({"good-co": ["Pune"], "ill": ["Mumbai"]}, asked), TODAY)
    assert asked == ["ill"]
    assert [(b.id, b.name) for b in directory.read()] == [("good-co", "Good Co"), ("ill", "Ill")]


def test_a_new_scan_never_drops_a_board(boards):
    boards(Board("greenhouse", "old", "Old", 5, "2026-12-01"))
    directory.scan([("greenhouse", "old", "Old")], greenhouse({"old": 404}), TODAY)
    assert [board.id for board in directory.read()] == ["old"]


def test_watchlist_boards_are_left_out_and_names_never_clash(boards):
    boards(
        Board("greenhouse", "razorpaysoftwareprivatelimited", "Razorpay", 9, "x"),  # on the watchlist
        Board("lever", "groww", "Growww", 1, "x"),  # another company with the id of one on the watchlist
        Board("greenhouse", "twin", "Twin A", 1, "x"),
        Board("lever", "twin", "Twin B", 1, "x"),
    )
    assert {c["feed"] for c in directory.companies()} == {"groww-lever", "twin", "twin-lever"}
    # The name of a feed must not depend on which providers are asked for.
    assert {c["feed"] for c in directory.companies(["lever"])} == {"groww-lever", "twin-lever"}


def test_only_posts_in_india_are_collected(boards, store):
    boards(Board("greenhouse", "acme", "Acme", 1, "x"))
    client = greenhouse({"acme": ["Pune, India", "Berlin", "Remote - US"]})
    (saved,) = collect_directory(store, client, NOW, "more_boards", ["greenhouse"])
    assert (saved.feed_id, saved.open_jobs) == ("acme", 1)
    assert [job["job_id"] for job in store.read("jobs")] == ["greenhouse:acme:1"]
    (run,) = store.read("runs")
    assert (run["source"], run["status"], run["rows"]) == ("more_boards", "ok", 1)


def test_posts_older_than_a_year_are_left_out(boards, store):
    boards(Board("greenhouse", "acme", "Acme", 1, "x"))
    days = {"1": 10, "2": 400, "3": None}
    jobs = [
        {
            "id": int(n), "title": "Intern", "absolute_url": f"https://example.com/{n}", "location": {"name": "Pune"},
            "first_published": age and (NOW - timedelta(days=age)).isoformat() + "Z",
        }
        for n, age in days.items()
    ]  # fmt: skip
    client = client_for(lambda _: httpx.Response(200, json={"jobs": jobs}))
    collect_directory(store, client, NOW, "more_boards", ["greenhouse"])
    assert {job["source_job_id"] for job in store.read("jobs")} == {"1", "3"}
    assert directory.count_in_india("greenhouse", "acme", client, NOW) == 2


def test_the_text_of_an_old_post_is_never_asked_for(boards, store):
    """An agency left 8,447 posts from 2015 to 2017 behind, and each text is a request."""
    boards(Board("smartrecruiters", "acme", "Acme", 1, "x"))
    asked: list[str] = []

    def row(n: int, age: int) -> dict:
        released = (NOW - timedelta(days=age)).isoformat() + "Z"
        return {
            "id": str(n),
            "name": "Intern",
            "releasedDate": released,
            "location": {"city": "Pune", "country": "in"},
        }

    pages = {0: [row(1, 5), row(2, 900)], 2: [row(3, 901), row(4, 902)], 4: [row(5, 903), row(6, 904)]}

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path.rpartition("/")[2] + request.url.params.get("offset", ""))
        if asked[-1] == "1":
            detail = {"postingUrl": "https://example.com/1", "jobAd": {"sections": {}}}
            return httpx.Response(200, json=row(1, 5) | detail)
        page = pages[int(request.url.params["offset"])]
        return httpx.Response(200, json={"totalFound": 6, "content": page})

    collect_directory(store, client_for(handler), NOW, "more_boards", ["smartrecruiters"])
    assert asked == ["postings0", "postings2", "1"]
    assert [job["job_id"] for job in store.read("jobs")] == ["smartrecruiters:acme:1"]


def test_a_failing_board_is_named_and_a_closed_one_is_empty(boards, store):
    boards(*(Board("greenhouse", name, name, 1, "x") for name in ("fine", "closed", "ill")))
    client = greenhouse({"fine": ["Pune"], "closed": 404, "ill": 500})
    collect_directory(store, client, NOW, "more_boards", ["greenhouse"])
    snapshots = {row["company_id"]: row["fetch_ok"] for row in store.read("job_snapshots")}
    assert snapshots == {"fine": True, "closed": True, "ill": False}
    (run,) = store.read("runs")
    assert (
        run["status"] == "partial"
        and run["error"].startswith("1 of 3 boards failed")
        and "ill" in run["error"]
    )


def test_no_boards_is_skipped(boards, store):
    assert collect_directory(store, greenhouse({}), NOW, "keka_boards", ["keka"]) == []
    assert store.read("runs")[0]["status"] == "skipped"


def test_the_form_address_uses_the_boards_own_name(boards):
    boards(Board("greenhouse", "acme", "Acme", 1, "x"))

    def form(feed: str, url: str = "https://careers.example.com/1") -> str:
        job = {"source": "greenhouse", "feed_id": feed, "source_job_id": "1", "url": url}
        return forms.destination(job).url

    assert "for=razorpaysoftwareprivatelimited&token=1" in form("razorpay")
    assert "for=acme&token=1" in form("acme")
    assert "for=other&token=7" in form("razorpay", "https://job-boards.greenhouse.io/other/jobs/7")


# --- Keka -------------------------------------------------------------------------------------------

KEKA = {"id": "acme", "name": "Acme", "board": {"provider": "keka", "id": "acme"}}
ROBOTS = "User-agent: *\nDisallow: /\nAllow: /careers/"
ROW = {
    "id": 7, "title": "Data Intern", "description": "<div>Learn &amp; build</div>", "departmentName": "Data",
    "jobLocations": [{"name": "HQ", "city": "Kochi", "state": "KL", "countryCode": "IN", "countryName": "India"}],
    "experience": "0-1", "publishedOn": "2026-12-29T11:06:34.843Z",
}  # fmt: skip


def keka(robots: str, rows, asked: list[str]) -> PoliteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(200, json=rows)

    return client_for(handler)


def test_keka_reads_a_job(buddy_home):
    result = adapters()["keka"].fetch(KEKA, keka(ROBOTS, [ROW, {"id": 8}], []), set())
    (job,) = result.jobs
    assert result.ok and result.rejected == 1
    assert (job.job_id, job.country, job.location) == ("keka:acme:7", "IN", "Kochi, KL, India")
    assert job.description == "Learn & build\nExperience: 0-1 years"
    assert job.url == "https://acme.keka.com/careers/jobdetails/7"
    assert job.posted_at.date() == date(2026, 12, 29)


def test_keka_obeys_robots_txt(buddy_home):
    asked: list[str] = []
    result = adapters()["keka"].fetch(KEKA, keka("User-agent: *\nDisallow: /", [ROW], asked), set())
    assert not result.ok and asked == ["/robots.txt"]


def test_companies_of_one_service_wait_in_one_line(buddy_home):
    waits: list[float] = []
    client = PoliteClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)), sleep=waits.append)
    for company in ("a", "b", "c"):
        client.get(f"https://{company}.keka.com/careers/")
    assert len(waits) == 2 and waits[1] > waits[0] > 0
