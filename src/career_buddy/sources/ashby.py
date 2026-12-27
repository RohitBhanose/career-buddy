"""Ashby job boards: https://developers.ashbyhq.com/docs/public-job-posting-api"""

from __future__ import annotations

from typing import Any

from career_buddy.clock import to_utc_naive
from career_buddy.models import Job
from career_buddy.sources.boards import BoardAdapter, expect_list, join_places, place_fields
from career_buddy.text import html_to_text


def _country_name(place: dict) -> str | None:
    """Ashby gives the address separately, which helps when the location is only an office name."""
    address = (place.get("address") or {}).get("postalAddress") or place.get("address") or {}
    return address.get("addressCountry")


def _remote(row: dict) -> bool | None:
    """`workplaceType` wins: Ashby sets `isRemote` on many hybrid office jobs too."""
    if row.get("workplaceType") in ("OnSite", "Hybrid"):
        return False
    return True if row.get("isRemote") or row.get("workplaceType") == "Remote" else None


def _description(row: dict) -> str:
    text = html_to_text(row.get("descriptionHtml")) or (row.get("descriptionPlain") or "").strip()
    pay = (row.get("compensation") or {}).get("compensationTierSummary")
    return f"{text}\nCompensation: {pay}" if pay else text


class Ashby(BoardAdapter):
    name = "ashby"

    def rows(self, board: dict, client) -> list[Any]:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{board['id']}?includeCompensation=true"
        return expect_list(client.get_json(url)["jobs"], "jobs")

    def to_job(self, company: dict, row: dict) -> Job | None:
        if row.get("isListed") is False:
            return None
        places = [row, *(row.get("secondaryLocations") or [])]
        location = join_places([place.get("location") for place in places])
        return self.make_job(
            company,
            source_job_id=row["id"],
            title=row["title"],
            url=row["jobUrl"],
            **place_fields(location, *(_country_name(place) for place in places), remote=_remote(row)),
            description=_description(row),
            posted_at=to_utc_naive(row.get("publishedAt")),
            employment_type=row.get("employmentType"),
            department=row.get("department") or row.get("team"),
        )
