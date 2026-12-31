"""SmartRecruiters Posting API: https://developers.smartrecruiters.com/docs/posting-api

The list has no descriptions, so each posting we have not seen before needs one more call.
"""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import urlencode

from career_buddy.clock import to_utc_naive
from career_buddy.http import FetchError
from career_buddy.models import FetchResult, Job
from career_buddy.sources.boards import BAD_DATA, BoardAdapter, checked, expect_list, place_fields
from career_buddy.text import html_to_text

log = logging.getLogger(__name__)

PAGE_SIZE = 100
GIVE_UP_AFTER = 10  # detail calls failing in a row: the service is unwell, so stop asking
_SECTIONS = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")


def _description(detail: dict) -> str:
    sections = detail["jobAd"]["sections"]
    parts = []
    for key in _SECTIONS:
        section = sections.get(key) or {}
        if text := html_to_text(section.get("text")):
            parts += [section.get("title") or "", text]
    return "\n".join(part for part in parts if part)


class SmartRecruiters(BoardAdapter):
    name = "smartrecruiters"

    def collect(self, company: dict, client, known_ids: set[str]) -> FetchResult:
        board = company["board"]
        base = f"https://api.smartrecruiters.com/v1/companies/{board['id']}/postings"
        result = FetchResult(ok=True)
        failures_in_a_row = 0
        for posting_id, row in self.list_postings(
            base, board.get("filter") or {}, client, board.get("since")
        ).items():
            job_id = self.job_id(company, posting_id)
            if job_id in known_ids:
                result.open_ids.append(job_id)
                continue
            try:
                detail = client.get_json(f"{base}/{posting_id}")
                result.jobs.append(self.to_job(company, row | detail))
                failures_in_a_row = 0
            except (FetchError, *BAD_DATA) as error:
                # Left out entirely, so the next run tries this posting again.
                log.warning("%s: skipped posting %s: %s", company["id"], posting_id, error)
                result.rejected += 1
                failures_in_a_row += 1
                if failures_in_a_row >= GIVE_UP_AFTER:
                    raise
        return checked(result)

    def list_postings(
        self, base: str, filters: dict, client, since: datetime | None = None
    ) -> dict[str, dict]:
        """Every listed posting by id. A failed page raises, so half a list is never saved.

        With `since`, older postings are left out. The newest come first, so a page of old ones is the last one read.
        """

        def is_old(row: dict) -> bool:
            released = to_utc_naive(row.get("releasedDate")) if since else None
            return released is not None and released < since

        postings: dict[str, dict] = {}
        offset = 0
        while True:
            query = urlencode({"limit": PAGE_SIZE, "offset": offset, **filters})
            page = client.get_json(f"{base}?{query}")
            total, rows = int(page["totalFound"]), expect_list(page["content"], "content")
            if not rows:
                if offset < total:
                    raise ValueError(f"page at offset {offset} is empty but {total} postings exist")
                return postings
            fresh = {str(row["id"]): row for row in rows if not is_old(row)}
            postings.update(fresh)
            offset += len(rows)
            if offset >= total or not fresh:
                return postings

    def to_job(self, company: dict, row: dict) -> Job:
        place = row.get("location") or {}
        location = place.get("fullLocation") or ", ".join(
            part for part in (place.get("city"), place.get("region"), place.get("country")) if part
        )
        remote = True if place.get("remote") else False if place.get("hybrid") else None
        fields = place_fields(location or None, remote=remote)
        if fields["country"] != "IN" and place.get("country"):
            fields["country"] = place["country"].upper()
        return self.make_job(
            company,
            source_job_id=row["id"],
            title=row["name"],
            url=row["postingUrl"],
            **fields,
            description=_description(row),
            posted_at=to_utc_naive(row.get("releasedDate")),
            employment_type=(row.get("typeOfEmployment") or {}).get("label"),
            department=(row.get("department") or {}).get("label") or (row.get("function") or {}).get("label"),
        )
