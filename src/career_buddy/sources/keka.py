"""Careers pages on Keka, the HR system many Indian startups use.

A careers page at `<company>.keka.com/careers` reads its open jobs from one public address that needs no key.
It is not documented by Keka. The site's robots.txt closes everything except `/careers/`, where this address is,
and it is read before every visit. Keka's terms (read on 31 December 2026) say nothing against it.
"""

from __future__ import annotations

import re
from typing import Any

from career_buddy.clock import to_utc_naive
from career_buddy.models import Job
from career_buddy.sources.boards import BoardAdapter, expect_list, join_places, place_fields
from career_buddy.sources.news_feeds import Robots
from career_buddy.text import html_to_text


def _place(entry: dict) -> str:
    parts = (entry.get("city") or entry.get("name"), entry.get("state"), entry.get("countryName"))
    return ", ".join(part.strip() for part in parts if part and part.strip())


def _experience(value: str | None) -> str:
    """ "0-1" becomes a sentence that the rules for eligibility can read."""
    text = " ".join((value or "").split())
    if not text:
        return ""
    return f"Experience: {text}" if re.search(r"[a-z]", text, re.IGNORECASE) else f"Experience: {text} years"


class Keka(BoardAdapter):
    name = "keka"

    def rows(self, board: dict, client) -> list[Any]:
        url = f"https://{board['id']}.keka.com/careers/api/jobs/default/active"
        if not Robots(client).check(url):
            raise ValueError("robots.txt does not allow the careers page")
        return expect_list(client.get_json(url), "jobs")

    def to_job(self, company: dict, row: dict) -> Job:
        places = row.get("jobLocations") or []
        fields = place_fields(join_places([_place(entry) for entry in places]))
        if any((entry.get("countryCode") or "").upper() == "IN" for entry in places):
            fields["country"] = "IN"
        parts = (html_to_text(row.get("description")), _experience(row.get("experience")))
        return self.make_job(
            company,
            source_job_id=row["id"],
            title=row["title"],
            url=f"https://{company['board']['id']}.keka.com/careers/jobdetails/{row['id']}",
            **fields,
            description="\n".join(part for part in parts if part),
            posted_at=to_utc_naive(row.get("publishedOn")),
            department=row.get("departmentName"),
        )
