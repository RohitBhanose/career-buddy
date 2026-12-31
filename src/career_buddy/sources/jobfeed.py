"""The job feed on an employer's own careers site, for employers whose sites run on SAP SuccessFactors.

Such a site publishes its open jobs as `/sitemal.xml`, a feed in the format that Google's job search reads. It needs
no key. The same sites also have an RSS feed under `/services/`, but their robots.txt asks programs to stay away
from it, so it is never used. robots.txt is read before every visit.
"""

from __future__ import annotations

import re
from typing import Any
from xml.etree import ElementTree

from career_buddy.models import Job
from career_buddy.sources.boards import BoardAdapter, place_fields
from career_buddy.sources.news_feeds import Robots
from career_buddy.text import html_to_text

_G = "{http://base.google.com/ns/1.0}"
_POSTCODE = re.compile(r"(?i)[,\s]+(?:\d[\d\s-]{3,}|n/a)$")


def country_code(location: str) -> str | None:
    """The country at the end of "Halol, GJ, IN, 389350". There IN is India; in "Gary, IN, US" it is Indiana."""
    last = _POSTCODE.sub("", location).rsplit(",", 1)[-1].strip()
    return last if re.fullmatch(r"[A-Z]{2}", last) else None


class JobFeed(BoardAdapter):
    name = "jobfeed"

    def rows(self, board: dict, client) -> list[Any]:
        url = f"https://{board['id']}/sitemal.xml"
        if not Robots(client).check(url):
            raise ValueError("robots.txt does not allow the job feed")
        content = client.get(url).content
        if b"<!DOCTYPE" in content[:2000] or b"<!ENTITY" in content:
            raise ValueError("the feed defines its own entities")  # never needed, and a way to do harm
        channel = ElementTree.fromstring(content).find("channel")  # noqa: S314 - entities are refused above
        if channel is None:
            raise ValueError("not a job feed")
        wanted = (board.get("filter") or {}).get("country", "").upper()
        return [
            # A place that names no country is left out: on these sites it is Colombo or Casablanca, not Pune.
            item
            for item in channel.findall("item")
            if not wanted or self._place(item)["country"] == wanted
        ]

    def _place(self, item: ElementTree.Element) -> dict:
        location = " ".join((item.findtext(f"{_G}location") or "").split()) or None
        fields = place_fields(location)
        if location and (code := country_code(location)):
            fields["country"] = code
        return fields

    def row_id(self, row: ElementTree.Element) -> str:
        found = (row.findtext(f"{_G}id") or row.findtext("guid") or "").strip()
        if not found:
            raise ValueError("a posting without a number")
        return found

    def to_job(self, company: dict, row: ElementTree.Element) -> Job:
        fields = self._place(row)
        title = " ".join((row.findtext("title") or "").split())
        # The feed writes "Executive (Halol, IN)". The place has its own field.
        title = title.removesuffix(f"({fields['location']})").strip()
        # No date is taken over: the feed has none for the start, and its end is always thirty days from today.
        return self.make_job(
            company,
            source_job_id=self.row_id(row),
            title=title,
            url=row.findtext("link"),
            **fields,
            description=html_to_text(html_to_text(row.findtext("description"))),
            department=(row.findtext(f"{_G}job_function") or "").strip() or None,
        )
