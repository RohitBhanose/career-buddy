"""Greenhouse job boards: https://developers.greenhouse.io/job-board.html"""

from __future__ import annotations

from typing import Any

from career_buddy.clock import to_utc_naive
from career_buddy.geo import parse_location
from career_buddy.models import Job
from career_buddy.sources.boards import BoardAdapter, expect_list, join_places, place_fields
from career_buddy.text import html_to_text


def _location(row: dict) -> str | None:
    """The posting's own location; office names are added only when it names no known country."""
    main = (row.get("location") or {}).get("name")
    if parse_location(main)[0]:
        return main
    offices = [office.get("location") or office.get("name") for office in row.get("offices") or []]
    return join_places([main, *offices])


class Greenhouse(BoardAdapter):
    name = "greenhouse"

    def rows(self, board: dict, client) -> list[Any]:
        url = f"https://boards-api.greenhouse.io/v1/boards/{board['id']}/jobs?content=true"
        return expect_list(client.get_json(url)["jobs"], "jobs")

    def to_job(self, company: dict, row: dict) -> Job:
        departments = row.get("departments") or []
        deadline = to_utc_naive(row.get("application_deadline"))
        return self.make_job(
            company,
            source_job_id=row["id"],
            title=row["title"],
            url=row["absolute_url"],
            **place_fields(_location(row)),
            description=html_to_text(row.get("content")),
            posted_at=to_utc_naive(row.get("first_published")),
            deadline=deadline.date() if deadline else None,
            department=departments[0].get("name") if departments else None,
        )
