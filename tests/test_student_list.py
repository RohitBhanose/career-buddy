"""The student list parser. The fixtures are invented but shaped like the real files."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from career_buddy.http import PoliteClient
from career_buddy.sources import student_list

FIXTURES = Path(__file__).parent / "fixtures" / "lists"
TODAY = date(2026, 12, 27)
INTERN = (FIXTURES / "INTERN_INTL.md").read_text(encoding="utf-8")


def parse(markdown: str = INTERN):
    return student_list.parse(markdown, "student_list_intern", TODAY)


def test_all_sections_are_read_even_with_different_columns(buddy_home):
    parsed = parse()

    assert parsed.ok and not parsed.rejected
    assert parsed.total_rows == 7
    assert [job.company_name for job in parsed.jobs] == [
        "BigCo", "Acme", "Globex", "Initech", "Umbrella", "Hooli",
    ]  # fmt: skip


def test_a_row_becomes_a_private_job(buddy_home):
    bigco, acme, globex = parse().jobs[:3]

    assert bigco.url == "https://bigco.example/jobs/1"  # tracking parameters dropped
    assert bigco.posted_at == datetime(2026, 12, 19)
    assert acme.url.endswith("?gh_jid=101")  # this one identifies the job
    assert (acme.country, acme.private_only, acme.employment_type) == ("IN", True, "Internship")
    assert globex.title == "ML Intern | Search & Ranking"
    assert globex.remote is True
    assert globex.description == ""


def test_the_same_link_gives_the_same_id_with_or_without_tracking(buddy_home):
    first = parse().jobs[0]
    again = parse(INTERN.replace("?utm_source=list&ref=abc", "?utm_campaign=other")).jobs[0]

    assert first.job_id == again.job_id


def test_company_ids_follow_the_watchlist_names_and_aliases(buddy_home):
    watchlist = buddy_home / "config" / "fields" / "computing" / "companies.yaml"
    watchlist.write_text(
        "companies:\n- {id: acme-labs, name: Acme Labs, aliases: [ACME]}\n", encoding="utf-8"
    )

    assert student_list.company_id_for("acme") == "acme-labs"
    assert student_list.company_id_for("Globex Corp") == "globex-corp"


def test_company_ids_without_a_watchlist_file(buddy_home):
    (buddy_home / "config" / "fields" / "computing" / "companies.yaml").unlink(missing_ok=True)

    assert student_list.company_id_for("Acme Labs") == "acme-labs"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("<!-- TABLE_END -->", "", "markers TABLE_START/_END not found"),
        ("| Posting |", "| Apply |", "columns posting not found"),
        ("| 1d |", "| yesterday |", "only 6 of 7 rows parsed"),
    ],
)
def test_a_changed_format_is_loud(buddy_home, old, new, message):
    parsed = parse(INTERN.replace(old, new))

    assert not parsed.ok
    assert message in parsed.error


def test_a_rejected_row_keeps_its_reason(buddy_home):
    parsed = parse(INTERN.replace("jobs.ashbyhq.com/initech/bbbb-2222", "not a link"))

    ((row, reason),) = parsed.rejected
    assert "Initech" in row
    assert reason == "no http apply link"


# --- collecting and enrichment -------------------------------------------------------------------

NOW = datetime(2026, 12, 27, 6, 0)
ADVERT = "Invented advert: students graduating in 2029 may apply."
POSTINGS = {
    "/v1/boards/acme/jobs/101": {
        "id": 101,
        "title": "Data Engineer Intern",
        "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/101",
        "content": f"&lt;p&gt;{ADVERT}&lt;/p&gt;",
        "application_deadline": "2027-01-15T00:00:00Z",
    },
    "/v0/postings/globex/aaaa-1111": {
        "id": "aaaa-1111",
        "text": "ML Intern",
        "hostedUrl": "https://jobs.lever.co/globex/aaaa-1111",
        "descriptionPlain": ADVERT,
        "categories": {"commitment": "Intern"},
    },
    "/posting-api/job-board/initech": {
        "jobs": [
            {
                "id": "bbbb-2222",
                "title": "AI Intern",
                "jobUrl": "https://jobs.ashbyhq.com/initech/bbbb-2222",
                "descriptionPlain": ADVERT,
                "employmentType": "Intern",
            }
        ]
    },
    "/v1/companies/Umbrella/postings/744000000000001": {
        "id": "744000000000001",
        "name": "Analyst Intern",
        "postingUrl": "https://jobs.smartrecruiters.com/Umbrella/744000000000001",
        "jobAd": {"sections": {"jobDescription": {"title": "Job", "text": f"<p>{ADVERT}</p>"}}},
    },
}


class FakeInternet:
    """Serves the invented lists and postings, and remembers every address asked for."""

    def __init__(self, lists: str = INTERN, missing: tuple[str, ...] = ()):
        self.lists, self.missing, self.asked = lists, missing, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(f"{request.url.host}{path}")
        if request.url.host == "raw.githubusercontent.com":
            return httpx.Response(200, text=self.lists)
        if path in self.missing or path not in POSTINGS:
            return httpx.Response(404)
        return httpx.Response(200, json=POSTINGS[path])


def collect(store, internet, when: datetime = NOW):
    client = PoliteClient(transport=httpx.MockTransport(internet), sleep=lambda _: None)
    return student_list.collect(store, client, when)


def stored(store, list_name: str = "student_list_intern") -> dict[str, dict]:
    return {job["company_name"]: job for job in store.read("jobs") if job["feed_id"] == list_name}


def test_india_and_remote_postings_get_their_description(store):
    saved = collect(store, FakeInternet())

    assert [(s.feed_id, s.fetch_ok, s.open_jobs) for s in saved] == [
        ("student_list_intern", True, 6),
        ("student_list_new_grad", True, 6),
    ]
    jobs = stored(store)
    for company in ("Acme", "Globex", "Initech", "Umbrella"):
        assert ADVERT in jobs[company]["description"], company
    assert jobs["Acme"]["deadline"] == date(2027, 1, 15)
    assert jobs["Globex"]["employment_type"] == "Intern"
    assert jobs["Acme"]["title"] == "Data Engineer Intern"  # the list's own identity is kept
    assert jobs["Acme"]["source"] == "student_list"
    assert jobs["Hooli"]["description"] == ""  # Workday is not scraped
    assert jobs["BigCo"]["description"] == ""  # not in India and not remote


def test_a_rerun_downloads_no_posting_and_keeps_the_descriptions(store):
    collect(store, FakeInternet())
    again = FakeInternet()

    saved = collect(store, again, NOW + timedelta(days=1))

    assert all("raw.githubusercontent.com" in address for address in again.asked)
    assert [s.new_versions for s in saved] == [0, 0]
    assert ADVERT in stored(store)["Acme"]["description"]


def test_a_posting_that_cannot_be_fetched_is_still_listed(store):
    (saved, _) = collect(store, FakeInternet(missing=("/v1/boards/acme/jobs/101",)))

    assert saved.fetch_ok and saved.open_jobs == 6
    assert stored(store)["Acme"]["description"] == ""
    run = next(r for r in store.read("runs") if r["source"] == "student_list_intern")
    assert run["status"] == "partial"
    assert "greenhouse/acme/101" in run["error"]


def test_a_broken_list_saves_no_jobs_and_fails_the_run(store):
    saved = collect(store, FakeInternet(lists="# the page moved"))

    assert [s.fetch_ok for s in saved] == [False, False]
    assert store.read("jobs") == []
    assert all(row["fetch_ok"] is False for row in store.read("job_snapshots"))
    assert {r["status"] for r in store.read("runs")} == {"failed"}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/acme/jobs/5?gh_jid=5", ("greenhouse", "acme", "5", "global")),
        ("https://jobs.eu.lever.co/acme/ab-12/apply", ("lever", "acme", "ab-12", "eu")),
        (
            "https://jobs.smartrecruiters.com/Acme1/744-data-intern",
            ("smartrecruiters", "Acme1", "744", "global"),
        ),
        ("https://acme.example/careers?gh_jid=5", None),
        ("https://acme.wd1.myworkdayjobs.com/x/job/R1", None),
    ],
)
def test_reading_the_posting_from_an_apply_link(url, expected):
    ref = student_list.posting_reference(url)

    assert (ref and (ref.provider, ref.org, ref.posting_id, ref.region)) == expected


def test_a_careers_page_uses_the_watchlist_board():
    board = {"provider": "greenhouse", "id": "acme"}

    ref = student_list.posting_reference("https://acme.example/careers?gh_jid=5", board)

    assert (ref.org, ref.posting_id) == ("acme", "5")


def test_a_failed_lookup_is_tried_again_on_the_next_run(store):
    collect(store, FakeInternet(missing=("/v1/boards/acme/jobs/101",)))

    collect(store, FakeInternet(), NOW + timedelta(days=1))

    assert (
        ADVERT
        in {job["job_id"]: job for job in store.read("jobs")}[stored(store)["Acme"]["job_id"]]["description"]
    )


def test_a_known_row_that_can_no_longer_be_read_stays_open(store, monkeypatch):
    monkeypatch.setattr(student_list, "MIN_ACCEPTED", 0.5)
    collect(store, FakeInternet())
    acme = stored(store)["Acme"]["job_id"]
    row = next(line for line in INTERN.splitlines() if "Acme" in line)
    broken = INTERN.replace(row, row[: row.rstrip().rstrip("|").rindex("|")] + "| 1mo |")

    saved = collect(store, FakeInternet(lists=broken), NOW + timedelta(days=1))

    assert saved[0].fetch_ok and saved[0].open_jobs == 6
    newest = max(store.partitions("job_snapshots"))
    ids = next(
        r["open_job_ids"]
        for r in store.read("job_snapshots", newest)
        if r["company_id"] == "student_list_intern"
    )
    assert acme in ids
