"""Lever postings: https://github.com/lever/postings-api"""

from __future__ import annotations

from typing import Any

from career_buddy.clock import to_utc_naive
from career_buddy.models import Job
from career_buddy.sources.boards import BoardAdapter, expect_list, join_places, place_fields
from career_buddy.text import html_to_text


def _description(row: dict) -> str:
    """The whole advert. The requirements usually sit in `lists`, not in `descriptionPlain`."""
    # Some postings fill only the HTML fields and leave the plain ones empty.
    parts = [row.get("descriptionPlain") or html_to_text(row.get("description"))]
    for block in row.get("lists") or []:
        parts.append(html_to_text(block.get("text")))
        parts.append(html_to_text(block.get("content")))
    parts.append(row.get("additionalPlain") or html_to_text(row.get("additional")))
    return "\n".join(part.strip() for part in parts if part and part.strip())


class Lever(BoardAdapter):
    name = "lever"

    def rows(self, board: dict, client) -> list[Any]:
        url = f"https://api.lever.co/v0/postings/{board['id']}?mode=json"
        return expect_list(client.get_json(url), "postings")

    def to_job(self, company: dict, row: dict) -> Job:
        categories = row.get("categories") or {}
        places = categories.get("allLocations") or [categories.get("location")]
        workplace = row.get("workplaceType")
        remote = (
            True if workplace == "remote" else False if workplace in ("onsite", "on-site", "hybrid") else None
        )
        fields = place_fields(join_places(places), remote=remote)
        # `country` is Lever's own code for the main location; our reading only fills gaps or finds India.
        if fields["country"] != "IN":
            fields["country"] = row.get("country") or fields["country"]
        return self.make_job(
            company,
            source_job_id=row["id"],
            title=row["text"],
            url=row["hostedUrl"],
            **fields,
            description=_description(row),
            posted_at=to_utc_naive(row.get("createdAt")),
            employment_type=categories.get("commitment"),
            department=categories.get("department") or categories.get("team"),
        )
