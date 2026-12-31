"""Jobs that I add myself: the text of a post I found on LinkedIn, on Naukri or on a college notice board.

I paste the text, so no site is asked for anything. They live in a file of their own, `manual`, because the daily
run rewrites the file of its day and would lose what I add in the meantime. They are private, and stay until I
remove them, as no feed says when they close.
"""

from __future__ import annotations

from datetime import date

from pydantic import Field

from career_buddy import clock, config
from career_buddy.classify import pipeline
from career_buddy.geo import parse_location
from career_buddy.models import Job
from career_buddy.sources.student_list import company_id_for
from career_buddy.storage.store import Store
from career_buddy.text import fold, safe_url, short_hash

SOURCE = PARTITION = "manual"
KINDS = {"Internship": "Internship", "Job": "Full-time", "Not sure": None}
SHORTEST, LONGEST = 150, 40_000  # a title alone cannot be compared; a whole web page is not a post


class ManualJob(Job):
    url: str = Field("", pattern=r"^(https?://.+)?$")  # a poster on a notice board has no link


def _problem(title: str, company: str, text: str, link: str) -> str | None:
    if not title or not company:
        return "Fill in the job title and the company."
    if len(text) < SHORTEST:
        return "Paste the whole post, with what it asks for. This is too short to compare with your resume."
    if len(text) > LONGEST:
        return "This is too long for one job post. Paste only the part about this job."
    if link and not safe_url(link):
        return "The link must start with http:// or https://. You can also leave it empty."
    return None


def add(
    store: Store, title: str, company: str, text: str, place: str = "", link: str = "", kind: str = "Not sure",
    today: date | None = None,
) -> str:  # fmt: skip
    """Store and judge one post, and return its id. The same title, company and place again replaces the old text."""
    title, company, text, place, link = (part.strip() for part in (title, company, text, place, link))
    if problem := _problem(title, company, text, link):
        raise ValueError(problem)
    country, remote = parse_location(place or None)
    job = ManualJob(
        source=SOURCE,
        feed_id=SOURCE,
        source_job_id=short_hash(fold(title), fold(company), fold(place)),
        company_id=company_id_for(company),
        company_name=company,
        title=title,
        location=place or None,
        country=country,
        remote=remote,
        description=text,
        url=link,
        employment_type=KINDS[kind],
        private_only=True,
    )
    row = job.model_dump() | {
        "job_id": job.job_id, "content_hash": job.content_hash, "fetched_at": clock.utcnow(),
    }  # fmt: skip
    label = pipeline.label_job(row, config.profile(), today or clock.today_local())
    remove(store, job.job_id)
    store.upsert("job_labels", PARTITION, [label])
    store.upsert("jobs", PARTITION, [row])
    return job.job_id


def remove(store: Store, job_id: str) -> None:
    """Forget a job I added. What I track on the Applications page keeps its own copy of title and company."""
    for table in ("jobs", "job_labels"):
        rows = store.read(table, PARTITION)
        kept = [row for row in rows if row["job_id"] != job_id]
        if len(kept) < len(rows):
            store.write(table, PARTITION, kept)
