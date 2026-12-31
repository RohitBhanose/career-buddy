"""What every job-board adapter shares, and the list of adapters.

Each adapter only says how to list a board's rows and how to turn one row into a `Job`. The rules
that keep the data honest live here: any failure gives `ok=False`, never an empty success, and one
bad row is counted instead of stopping the rest.

Recruitee has no adapter: its documentation says the offers endpoint needs a per-company token
from 10 February 2027, which only the company itself can create.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from career_buddy import fields
from career_buddy.geo import parse_location
from career_buddy.http import FetchError
from career_buddy.models import FetchResult, Job

# What goes wrong when a payload or a row does not have the shape we expect.
BAD_DATA = (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError)


def feed_of(company: dict) -> str:
    """What a board's snapshots are stored under: the company id, or its own name outside the watchlist."""
    return company.get("feed") or company["id"]


class BoardAdapter:
    """Base class for one job-board provider."""

    name: str

    def fetch(self, company: dict, client, known_ids: set[str]) -> FetchResult:
        """All open jobs for one company, or `ok=False` with the reason."""
        try:
            return self.collect(company, client, known_ids)
        except FetchError as error:
            return FetchResult(ok=False, status=error.status, error=str(error))
        except BAD_DATA as error:
            return FetchResult(ok=False, error=f"malformed payload: {type(error).__name__}: {error}"[:300])

    def collect(self, company: dict, client, known_ids: set[str]) -> FetchResult:
        """Default for boards that return everything, descriptions included, in one list."""
        result = FetchResult(ok=True)
        for row in self.rows(company["board"], client):
            try:
                job = self.to_job(company, row)
            except BAD_DATA:
                result.rejected += 1
                # A posting we already hold is still open even if this copy of it is broken.
                self.keep_known(result, company, row, known_ids)
                continue
            if job is not None:
                result.jobs.append(job)
        return checked(result)

    def rows(self, board: dict, client) -> list[Any]:
        raise NotImplementedError

    def to_job(self, company: dict, row: Any) -> Job | None:
        """One `Job`, or None for a row that is deliberately skipped."""
        raise NotImplementedError

    def row_id(self, row: Any) -> Any:
        return row["id"]

    def job_id(self, company: dict, source_job_id: Any) -> str:
        return f"{self.name}:{feed_of(company)}:{source_job_id}"

    def keep_known(self, result: FetchResult, company: dict, row: Any, known_ids: set[str]) -> None:
        try:
            job_id = self.job_id(company, self.row_id(row))
        except BAD_DATA:
            return
        if job_id in known_ids:
            result.open_ids.append(job_id)

    def make_job(self, company: dict, **fields: Any) -> Job:
        """A `Job` with the fields every adapter fills the same way."""
        fields["source_job_id"] = str(fields["source_job_id"])
        return Job(
            source=self.name,
            feed_id=feed_of(company),
            company_id=company["id"],
            company_name=company["name"],
            **fields,
        )


def checked(result: FetchResult) -> FetchResult:
    """If every row was unreadable the format has changed, which is a failure and not an empty board."""
    if result.rejected and not result.jobs and not result.open_ids:
        return FetchResult(ok=False, rejected=result.rejected, error="no row could be parsed")
    return result


def expect_list(value: Any, what: str) -> list:
    if not isinstance(value, list):
        raise TypeError(f"{what} is not a list")
    return value


def join_places(places: list[str | None]) -> str | None:
    """All the locations of a posting as one string, without blanks or repeats."""
    unique = dict.fromkeys(place.strip() for place in places if place and place.strip())
    return "; ".join(unique) or None


def place_fields(location: str | None, *hints: str | None, remote: bool | None = None) -> dict:
    """`location`, `country` and `remote` for a job.

    `hints` are extra country names the board gives separately. `remote` is the board's own flag;
    when it is None the location text decides.
    """
    country, text_remote = parse_location(join_places([location, *hints]))
    return {"location": location, "country": country, "remote": text_remote if remote is None else remote}


def adapters() -> dict[str, BoardAdapter]:
    """Provider name (as written in companies.yaml) to adapter."""
    # Imported here because each adapter module imports the base class above.
    from career_buddy.sources.ashby import Ashby
    from career_buddy.sources.greenhouse import Greenhouse
    from career_buddy.sources.jobfeed import JobFeed
    from career_buddy.sources.keka import Keka
    from career_buddy.sources.lever import Lever
    from career_buddy.sources.smartrecruiters import SmartRecruiters
    from career_buddy.sources.workable import Workable

    known = (Greenhouse(), Lever(), Ashby(), SmartRecruiters(), Workable(), JobFeed(), Keka())
    return {adapter.name: adapter for adapter in known}


def iter_board_companies() -> Iterator[dict]:
    """Active companies in companies.yaml that have a board."""
    for company in fields.companies():
        if company.get("active", True) and company.get("board"):
            yield company


def board_name(feed: str) -> str:
    """The name a company has at its job-board provider, which is often not the id used here."""
    from career_buddy import directory  # it needs the adapters of this module

    boards = [*iter_board_companies(), *directory.companies(("greenhouse",))]
    return next((company["board"]["id"] for company in boards if feed_of(company) == feed), feed)
