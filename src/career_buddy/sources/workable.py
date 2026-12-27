"""Workable's public jobs endpoint: https://help.workable.com/hc/en-us/articles/115012771647"""

from __future__ import annotations

from typing import Any

from career_buddy.clock import to_utc_naive
from career_buddy.models import Job
from career_buddy.sources.boards import BoardAdapter, expect_list, join_places, place_fields
from career_buddy.text import html_to_text


def _place(entry: dict) -> str:
    parts = (entry.get("city"), entry.get("region") or entry.get("state"), entry.get("country"))
    return ", ".join(part for part in parts if part)


class Workable(BoardAdapter):
    name = "workable"

    def rows(self, board: dict, client) -> list[Any]:
        url = f"https://www.workable.com/api/accounts/{board['id']}?details=true"
        return expect_list(client.get_json(url)["jobs"], "jobs")

    def row_id(self, row: dict) -> str:
        return row["shortcode"]

    def to_job(self, company: dict, row: dict) -> Job:
        entries = [e for e in row.get("locations") or [] if not e.get("hidden")] or [row]
        remote = True if row.get("telecommuting") else None
        return self.make_job(
            company,
            source_job_id=row["shortcode"],
            title=row["title"],
            url=row["url"],
            **place_fields(join_places([_place(entry) for entry in entries]), remote=remote),
            description=html_to_text(row.get("description")),
            posted_at=to_utc_naive(row.get("published_on")),
            employment_type=row.get("employment_type"),
            department=row.get("department"),
        )
