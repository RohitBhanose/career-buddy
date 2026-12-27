"""Models passed between modules. Every job source returns `Job` objects inside a `FetchResult`."""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from career_buddy.text import short_hash

ROLES = (
    "software", "backend", "frontend", "full_stack", "mobile", "data_engineer", "data_analyst",
    "data_scientist", "ml_engineer", "ai_llm_engineer", "research_scientist", "mlops",
    "devops_sre_platform", "security", "qa", "embedded", "other_tech", "not_tech",
)  # fmt: skip
TECH_ROLES = tuple(role for role in ROLES if role != "not_tech")
ELIGIBILITY = ("eligible_now", "eligible_later", "not_eligible", "unclear")
EVENT_TYPES = ("layoff", "hiring_drive", "hiring_freeze", "funding", "office_opening", "office_closing")
CONFIDENCE = ("confirmed", "reported", "unconfirmed")


class Job(BaseModel):
    """One posting as a source reported it. Text is plain text, never HTML."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source: str  # greenhouse, lever, ashby, student_list, adzuna, email, ...
    feed_id: str  # board or list it came from; matches job_snapshots.company_id
    source_job_id: str
    company_id: str  # id in companies.yaml, or a slug of the company name
    company_name: str
    title: str = Field(min_length=1)
    location: str | None = None
    country: str | None = None  # ISO-2 code when known, else None
    remote: bool | None = None
    description: str = ""
    url: str = Field(pattern=r"^https?://")
    posted_at: datetime | None = None
    deadline: date | None = None
    employment_type: str | None = None
    department: str | None = None
    private_only: bool = False  # licence says: do not publish

    @property
    def job_id(self) -> str:
        return f"{self.source}:{self.feed_id}:{self.source_job_id}"

    @property
    def content_hash(self) -> str:
        return short_hash(self.title, self.location, self.description)


class FetchResult(BaseModel):
    """What one feed returned. `ok=False` must never be read as "no jobs"."""

    ok: bool
    jobs: list[Job] = Field(default_factory=list)
    open_ids: list[str] = Field(default_factory=list)  # every open job_id, including ones not re-downloaded
    rejected: int = 0  # rows that could not be parsed
    status: int | None = None
    error: str | None = None


class BoardSource(Protocol):
    """Interface shared by every company job-board adapter."""

    name: str

    def fetch(self, company: dict, client, known_ids: set[str]) -> FetchResult:
        """Return all open jobs for one company. `known_ids` lets adapters skip detail calls."""
        ...
