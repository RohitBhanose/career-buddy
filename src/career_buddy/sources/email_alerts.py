"""Read job-alert emails: `.eml` files in `inbox/`, and my mailbox when I connected it (`mailbox.py`).

Status: experimental: no real sample was available, so the rules below are general guesses.
The email is untrusted data. No link is opened, no instruction is followed and tracking links are
kept as they are. A link with no company name next to it is skipped rather than guessed.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from functools import partial
from pathlib import Path

from career_buddy import config
from career_buddy.geo import parse_location
from career_buddy.ingest import Ingest, Saved
from career_buddy.models import FetchResult, Job
from career_buddy.runlog import record
from career_buddy.sources import mailbox
from career_buddy.sources.student_list import company_id_for
from career_buddy.text import fold, html_to_text, safe_url, short_hash

SOURCE = "email"
FEED = "email_alerts"

_ANCHOR = re.compile(r"(?is)<a\b[^>]*?\bhref\s*=\s*([\"'])(.*?)\1[^>]*>(.*?)</a\s*>")
_URL = re.compile(r"https?://[^\s<>\"']+")
_ROLE = re.compile(
    r"(?i)\b(intern|internship|engineer|developer|analyst|scientist|programmer|trainee|associate|"
    r"consultant|architect|researcher|designer|administrator)\b"
)
# Buttons and footers that mention jobs but are not one.
_NOT_A_JOB = re.compile(
    r"(?i)^(view|see|search|apply|browse|find|manage|unsubscribe|update|create|read|open)\b|\bjobs\b"
)
_SEPARATOR = re.compile(r"\s+(?:-|–|—|\||·|•)\s+|\s*[·•|]\s*")
# Links to one posting on the sites that send alerts. Internshala calls an internship just "Data Science".
_POSTING = re.compile(
    r"(?i)^https?://(?:[\w-]+\.)*(?:internshala\.com/(?:internship|job)/detail/|unstop\.com/(?:internships|jobs)/|"
    r"linkedin\.com/(?:comm/)?jobs/view/|naukri\.com/job-listings-|indeed\.com/(?:rc/clk|viewjob|pagead/clk))"
)
_INTERNSHIP = re.compile(r"(?i)^https?://(?:[\w-]+\.)*(?:internshala|unstop)\.com/internships?/")
_AT = re.compile(r"^(.+?)\s+(?:at|@)\s+(.+)$")
_LINK_MARK = "\x02"


@dataclass(frozen=True)
class Alert:
    title: str
    company: str
    location: str | None
    url: str


def _looks_like_title(line: str) -> bool:
    return 0 < len(line) <= 150 and bool(_ROLE.search(line)) and not _NOT_A_JOB.search(line)


def _is_title(label: str, url: str) -> bool:
    """A job word in the label, or a link that can only lead to one posting."""
    return _looks_like_title(label) or bool(
        0 < len(label) <= 150 and _POSTING.match(url) and not _NOT_A_JOB.search(label)
    )


def _company_and_location(lines: list[str]) -> tuple[str, str | None] | None:
    """Read "Company · Place", or a company line with the place on the line below."""
    if not lines or _looks_like_title(lines[0]) or _NOT_A_JOB.search(lines[0]) or _URL.search(lines[0]):
        return None
    company, *rest = _SEPARATOR.split(lines[0], maxsplit=1)
    place = rest[0] if rest else None
    if place is None and len(lines) > 1 and any(part is not None for part in parse_location(lines[1])):
        place = lines[1]
    return (company, place) if 0 < len(company) <= 80 else None


def _alert(label: str, following: list[str], url: str) -> Alert | None:
    """Build an alert from a job title and the lines around its link, or None if no company."""
    title, *rest = _SEPARATOR.split(label, maxsplit=1)
    found = None
    if at := _AT.match(title):
        title, found = at.group(1), (at.group(2), rest[0] if rest else None)
    elif rest:
        found = _company_and_location(rest)
    found = found or _company_and_location(following)
    if not found or not _is_title(title, url):
        return None
    return Alert(title, found[0], found[1], url)


def _from_html(body: str) -> tuple[list[Alert], int]:
    """Pair every link whose text is a job title with the lines that follow it."""
    links: list[tuple[str, str]] = []

    def mark(match: re.Match) -> str:
        links.append((html.unescape(match.group(2)), " ".join(html_to_text(match.group(3)).split())))
        return f"<br>{_LINK_MARK}{len(links) - 1}<br>"

    lines = html_to_text(_ANCHOR.sub(mark, body.replace(_LINK_MARK, " "))).splitlines()
    alerts, skipped = [], 0
    for position, line in enumerate(lines):
        if not line.startswith(_LINK_MARK):
            continue
        url, label = links[int(line[1:])]
        if not safe_url(url) or not _is_title(label, url.strip()):
            continue
        following = []
        for later in lines[position + 1 : position + 3]:
            if later.startswith(_LINK_MARK):
                break
            following.append(later)
        alert = _alert(label, following, url.strip())
        alerts += [alert] if alert else []
        skipped += not alert
    return alerts, skipped


def _from_text(body: str) -> tuple[list[Alert], int]:
    """Each blank-line-separated block with a link is read as one posting."""
    alerts, skipped = [], 0
    for block in re.split(r"\n\s*\n", body):
        lines: list[str] = []
        for raw in block.splitlines():
            link = _URL.search(raw)
            text = " ".join((raw[: link.start()] if link else raw).split()).rstrip(" :-<([")
            if text:
                lines.append(text)
            if not link:
                continue
            url = safe_url(link.group(0).rstrip(".,;)]>"))
            titles = [i for i, line in enumerate(lines) if _looks_like_title(line)]
            if url and titles:
                alert = _alert(lines[titles[-1]], lines[titles[-1] + 1 :], url)
                alerts += [alert] if alert else []
                skipped += not alert
            lines = []
    return alerts, skipped


def read_message(message: EmailMessage) -> tuple[list[Alert], int]:
    """Alerts found in one email, and how many job links had to be skipped."""
    part = message.get_body(preferencelist=("html", "plain"))
    if part is None:
        return [], 0
    body = part.get_content()
    return _from_html(body) if part.get_content_subtype() == "html" else _from_text(body)


def read_email(path: Path) -> tuple[list[Alert], int]:
    """The same for one `.eml` file."""
    with path.open("rb") as handle:
        return read_message(BytesParser(policy=policy.default).parse(handle))


def _job(alert: Alert) -> Job:
    country, remote = parse_location(alert.location)
    return Job(
        source=SOURCE,
        feed_id=FEED,
        # Alert links often differ in every email, so the visible words identify the posting.
        source_job_id=short_hash(fold(alert.title), fold(alert.company), fold(alert.location)),
        company_id=company_id_for(alert.company),
        company_name=alert.company,
        title=alert.title,
        location=alert.location,
        country=country,
        remote=remote,
        url=alert.url,
        employment_type="Internship" if _INTERNSHIP.match(alert.url) else None,
        private_only=True,
    )


def _read_all(files: list[Path], mails: list[EmailMessage]) -> tuple[list[Alert], int, list[str]]:
    """(alerts, job links that had to be skipped, what could not be read)."""
    readers = [(path.name, partial(read_email, path)) for path in files]
    readers += [("a mail in the mailbox", partial(read_message, mail)) for mail in mails]
    alerts, skipped, unreadable = [], 0, []
    for name, reader in readers:
        try:
            found, missed = reader()
        except (OSError, LookupError, ValueError) as exc:
            unreadable.append(f"{name}: {type(exc).__name__}")
            continue
        alerts += found
        skipped += missed
    return alerts, skipped, unreadable


def collect(store, now: datetime, inbox: Path | None = None) -> Saved | None:
    """Read `inbox/` and the mailbox. Returns None when there is neither a file nor a mailbox."""
    files = sorted((inbox or config.home() / "inbox").glob("*.eml"))
    with record(FEED, store) as run:
        if not files and not mailbox.is_on():
            run.status, run.error = "skipped", "no mailbox connected and no .eml files in inbox/"
            return None
        mails, trouble = [], []
        if mailbox.is_on():
            try:
                mails = mailbox.messages(now)
            except (mailbox.MailboxError, ValueError) as exc:
                trouble.append(str(exc))
        alerts, skipped, unreadable = _read_all(files, mails)
        jobs: dict[str, Job] = {}
        for alert in alerts:
            try:
                job = _job(alert)
            except ValueError:
                skipped += 1
                continue
            jobs.setdefault(job.job_id, job)
        result = FetchResult(ok=True, jobs=list(jobs.values()), rejected=skipped)
        with Ingest(store, now) as ingest:
            saved = ingest.save(FEED, SOURCE, result, snapshot=False)
        run.rows = saved.open_jobs
        trouble += unreadable
        if skipped:
            trouble.append(f"{skipped} job links without a company")
        if mails and not alerts:  # the likeliest sign that a site writes its mails in a way not known here
            trouble.append(f"no job found in {len(mails)} alert mails")
        if trouble:
            run.status = "partial" if jobs or files or mails else "failed"
            run.error = "; ".join(trouble)[:500]
        return saved
    return None
