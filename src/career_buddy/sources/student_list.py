"""Internship and new-grad lists from the speedyapply/2027-AI-College-Jobs repository.

The repository has no licence file, so every row is `private_only`: used locally, linked back and
never republished. A change in the file's format fails the whole list loudly instead of quietly
saving fewer rows.

A list row has no description, so eligibility cannot be judged from it. For rows in India or
remote, a link to a Greenhouse, Lever, Ashby or SmartRecruiters posting is looked up in that
board's official API. Other apply sites are never scraped.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from career_buddy import fields
from career_buddy.geo import parse_location
from career_buddy.http import FetchError
from career_buddy.ingest import Ingest, Saved
from career_buddy.models import FetchResult, Job
from career_buddy.runlog import record
from career_buddy.sources.boards import BAD_DATA, adapters
from career_buddy.text import clean_url, fold, html_to_text, safe_url, short_hash, slugify

SOURCE = "student_list"
REPOSITORY = "https://raw.githubusercontent.com/speedyapply/2027-AI-College-Jobs/main"
LISTS = {"student_list_intern": "INTERN_INTL.md", "student_list_new_grad": "NEW_GRAD_INTL.md"}
SECTIONS = ("TABLE_FAANG", "TABLE_QUANT", "TABLE")
COLUMNS = ("company", "position", "location", "posting", "age")
MIN_ACCEPTED = 0.95

# Query parameters that only say where a click came from. `gh_jid` and friends identify the job.
_AGE = re.compile(r"^(\d+)d$")
_HREF = re.compile(r'href="([^"]*)"')
_GH_JID = re.compile(r"[?&]gh_jid=(\d+)")
_ORG = r"(?P<org>[A-Za-z0-9][\w.%-]*)"
_POSTING_URLS = {
    "greenhouse": rf"https?://(?:job-)?boards(?:\.eu)?\.greenhouse\.io/{_ORG}/jobs/(?P<id>\d+)",
    "lever": rf"https?://jobs(?P<eu>\.eu)?\.lever\.co/{_ORG}/(?P<id>[\w-]+)",
    "ashby": rf"https?://jobs\.ashbyhq\.com/{_ORG}/(?P<id>[\w-]+)",
    "smartrecruiters": rf"https?://jobs\.smartrecruiters\.com/{_ORG}/(?P<id>\d+)",
}


@dataclass
class ParsedList:
    """The rows of one list file. `error` is set when the file can no longer be trusted."""

    jobs: list[Job] = field(default_factory=list)
    total_rows: int = 0
    rejected: list[tuple[str, str]] = field(default_factory=list)  # (row, reason)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _watchlist() -> list[dict]:
    try:
        return fields.companies()
    except FileNotFoundError:
        return []


def watchlist_names() -> dict[str, str]:
    """Every folded name and alias of the watchlist with its company id. The first company wins."""
    names: dict[str, str] = {}
    for company in _watchlist():
        for known in (company["name"], *(company.get("aliases") or [])):
            names.setdefault(fold(known), company["id"])
    return names


def company_id_for(name: str, names: dict[str, str] | None = None) -> str:
    """The watchlist id when the name or an alias matches exactly, else a slug of the name.

    Whoever asks for many names passes `watchlist_names()`, so that it is worked out once.
    """
    names = watchlist_names() if names is None else names
    return names.get(fold(name)) or slugify(name) or short_hash(name)


@dataclass(frozen=True)
class PostingRef:
    """Where one posting lives in a job-board API."""

    provider: str
    org: str
    posting_id: str
    region: str = "global"


def posting_reference(url: str, board: dict | None = None) -> PostingRef | None:
    """Read the board and posting id from an apply link.

    A company's own careers page only shows `gh_jid`, so there the board name must come from the
    watchlist (`board`). It is never guessed.
    """
    for provider, pattern in _POSTING_URLS.items():
        if found := re.match(pattern, url):
            region = "eu" if found.groupdict().get("eu") else "global"
            return PostingRef(provider, found["org"], found["id"], region)
    number = _GH_JID.search(url)
    if number and board and board.get("provider") == "greenhouse":
        return PostingRef("greenhouse", board["id"], number.group(1))
    return None


class Postings:
    """Fetch single postings from the official board APIs, reusing the adapters' conversions."""

    def __init__(self, client):
        self.client = client
        self.failures: list[str] = []
        self._adapters = adapters()
        self._ashby_boards: dict[str, dict[str, dict]] = {}

    def _payload(self, ref: PostingRef) -> dict:
        if ref.provider == "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{ref.org}/jobs/{ref.posting_id}"
        elif ref.provider == "lever":
            host = "api.eu.lever.co" if ref.region == "eu" else "api.lever.co"
            url = f"https://{host}/v0/postings/{ref.org}/{ref.posting_id}"
        elif ref.provider == "smartrecruiters":
            url = f"https://api.smartrecruiters.com/v1/companies/{ref.org}/postings/{ref.posting_id}"
        else:
            return self._ashby_row(ref)
        return self.client.get_json(url)

    def _ashby_row(self, ref: PostingRef) -> dict:
        """Ashby only publishes whole boards, so each board is downloaded once."""
        if ref.org not in self._ashby_boards:
            rows = self._adapters["ashby"].rows({"id": ref.org}, self.client)
            self._ashby_boards[ref.org] = {row["id"]: row for row in rows}
        return self._ashby_boards[ref.org][ref.posting_id]

    def reference(self, job: Job) -> PostingRef | None:
        """Where to look this posting up, if it is within reach and on a supported board."""
        if job.country != "IN" and not job.remote:
            return None
        board = next((c.get("board") for c in _watchlist() if c["id"] == job.company_id), None)
        return posting_reference(job.url, board)

    def enrich(self, job: Job) -> Job:
        """Add description, deadline and employment type when the posting can be looked up."""
        ref = self.reference(job)
        if not ref:
            return job
        company = {"id": job.company_id, "name": job.company_name}
        try:
            posting = self._adapters[ref.provider].to_job(company, self._payload(ref))
        except (FetchError, *BAD_DATA) as exc:
            self.failures.append(f"{ref.provider}/{ref.org}/{ref.posting_id}: {exc}")
            return job
        if posting is None:  # an Ashby posting that is no longer listed
            return job
        return job.model_copy(update={
            "description": posting.description,
            "deadline": posting.deadline,
            "employment_type": posting.employment_type or job.employment_type,
        })  # fmt: skip


def _cells(line: str) -> list[str]:
    """Split one table line on pipes that are not escaped."""
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [part.strip().replace("\\|", "|") for part in parts[1:-1]]


def _plain(cell: str) -> str:
    return " ".join(html_to_text(cell).split())


def _section(markdown: str, marker: str) -> tuple[list[str], list[str]]:
    """Header names and row lines of the table between one pair of markers."""
    found = re.search(rf"<!-- {marker}_START -->(.*?)<!-- {marker}_END -->", markdown, re.S)
    if not found:
        raise ValueError(f"markers {marker}_START/_END not found")
    lines = [line.strip() for line in found.group(1).splitlines() if line.strip()]
    header = [fold(cell) for cell in _cells(lines[0])] if lines else []
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        raise ValueError(f"{marker}: columns {', '.join(missing)} not found in the header")
    rows = [line for line in lines[1:] if not re.fullmatch(r"[|:\- ]+", line)]
    return header, rows


def _job(header: list[str], line: str, list_name: str, today: date) -> Job:
    """Turn one table line into a Job, or raise ValueError saying why it cannot be."""
    cells = _cells(line)
    if len(cells) != len(header):
        raise ValueError(f"expected {len(header)} cells, found {len(cells)}")
    row = dict(zip(header, cells, strict=True))
    company, title, location = _plain(row["company"]), _plain(row["position"]), _plain(row["location"])
    if not any(ch.isalnum() for ch in company):
        raise ValueError("no company name")
    links = _HREF.findall(row["posting"])
    url = safe_url(html.unescape(links[-1])) if links else None
    if not url:
        raise ValueError("no http apply link")
    age = _AGE.match(row["age"])
    if not age:
        raise ValueError(f"age {row['age']!r} is not a number of days")
    url = clean_url(url)
    country, remote = parse_location(location)
    return Job(
        source=SOURCE,
        feed_id=list_name,
        source_job_id=short_hash(url),
        company_id=company_id_for(company),
        company_name=company,
        title=title,
        location=location or None,
        country=country,
        remote=remote,
        url=url,
        posted_at=datetime.combine(today - timedelta(days=int(age.group(1))), time()),
        employment_type="Internship" if list_name.endswith("intern") else None,
        private_only=True,
    )


def parse(markdown: str, list_name: str, today: date) -> ParsedList:
    """Read every table of one list file. A posting linked twice is kept once."""
    parsed = ParsedList()
    jobs: dict[str, Job] = {}
    try:
        sections = [_section(markdown, marker) for marker in SECTIONS]
    except ValueError as exc:
        parsed.error = f"{list_name}: format changed: {exc}"
        return parsed
    for header, rows in sections:
        for line in rows:
            parsed.total_rows += 1
            try:
                job = _job(header, line, list_name, today)
            except ValueError as exc:  # pydantic's validation error is a ValueError too
                parsed.rejected.append((line, str(exc)))
                continue
            jobs.setdefault(job.job_id, job)
    parsed.jobs = list(jobs.values())
    accepted = parsed.total_rows - len(parsed.rejected)
    if not parsed.total_rows:
        parsed.error = f"{list_name}: format changed: the tables have no rows"
    elif accepted < MIN_ACCEPTED * parsed.total_rows:
        first = parsed.rejected[0][1]
        parsed.error = f"{list_name}: only {accepted} of {parsed.total_rows} rows parsed (first: {first})"
    return parsed


def _unreadable_ids(parsed: ParsedList, list_name: str) -> set[str]:
    """job_ids of rows that could not be read but still show their link: listed means open."""
    urls = (
        safe_url(html.unescape(links[-1])) for line, _ in parsed.rejected if (links := _HREF.findall(line))
    )
    return {f"{SOURCE}:{list_name}:{short_hash(clean_url(url))}" for url in urls if url}


def _fetch_list(
    client, list_name: str, known: set[str], without_text: set[str], today: date, postings
) -> FetchResult:
    """Download one list. Postings already stored are only reported as still open.

    One stored without its text because the lookup failed that day is looked up again.
    """
    try:
        markdown = client.get(f"{REPOSITORY}/{LISTS[list_name]}").text
    except FetchError as exc:
        return FetchResult(ok=False, status=exc.status, error=str(exc))
    parsed = parse(markdown, list_name, today)
    if not parsed.ok:
        return FetchResult(ok=False, rejected=len(parsed.rejected), error=parsed.error)
    # Saving a known row again would replace its downloaded description with an empty one.
    new = [postings.enrich(job) for job in parsed.jobs if job.job_id not in known]
    again = [
        postings.enrich(job) for job in parsed.jobs if job.job_id in without_text and postings.reference(job)
    ]
    still_open = {job.job_id for job in parsed.jobs} | _unreadable_ids(parsed, list_name)
    return FetchResult(
        ok=True,
        jobs=[*new, *(job for job in again if job.description)],
        open_ids=sorted(still_open & known),
        rejected=len(parsed.rejected),
    )


def collect(store, client, now: datetime) -> list[Saved]:
    """Fetch, enrich and save both lists, logging one run for each."""
    saved: list[Saved] = []
    postings = Postings(client)
    with Ingest(store, now) as ingest:
        for list_name in LISTS:
            with record(list_name, ingest.store) as run:
                failed_before = len(postings.failures)
                known, without_text = ingest.known_ids(list_name), ingest.without_text(list_name)
                result = _fetch_list(client, list_name, known, without_text, now.date(), postings)
                outcome = ingest.save(list_name, SOURCE, result)
                saved.append(outcome)
                run.rows = outcome.open_jobs
                failures = postings.failures[failed_before:]
                if not outcome.fetch_ok:
                    run.status, run.error = "failed", outcome.note
                elif failures:
                    run.status = "partial"
                    run.error = f"{len(failures)} postings not enriched (first: {failures[0]})"
    return saved
