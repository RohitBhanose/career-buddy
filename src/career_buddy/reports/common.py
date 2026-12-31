"""Markdown pieces shared by the daily and weekly reports.

Everything that came from a job post, a news article or an error message is escaped here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import duckdb

from career_buddy import clock, config
from career_buddy.coach import match
from career_buddy.text import md_escape, md_link

NOT_ENOUGH = "Not enough data yet"
STUDENT_LIST_URL = "https://github.com/speedyapply/2027-AI-College-Jobs"
ADZUNA_URL = "https://www.adzuna.in"
HIMALAYAS_URL = "https://himalayas.app"
HACKER_NEWS_URL = "https://news.ycombinator.com/submitted?id=whoishiring"
STALE_AFTER_DAYS = 2
# Layoffs and freezes matter most to someone looking for work; funding rounds matter least.
EVENT_ORDER = {
    "layoff": 0, "hiring_freeze": 0, "hiring_drive": 1, "office_closing": 1, "office_opening": 2, "funding": 3,
}  # fmt: skip
CONFIDENCE_ORDER = {"confirmed": 0, "reported": 1, "unconfirmed": 2}
# Rows in `runs` that count calls made and do not report on a source.
CALL_COUNTERS = ("adzuna_calls",)


def rows(connection: duckdb.DuckDBPyConnection, sql: str, *values: Any) -> list[dict[str, Any]]:
    cursor = connection.execute(sql, list(values))
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def day(value: date | None) -> str:
    return f"{value.day} {value:%b %Y}" if value else "not stated"


def short(text: str | None, limit: int = 90) -> str:
    """Cut long untrusted text before it is escaped."""
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 3].rstrip() + "..."


def names(skill_ids: Iterable[str], limit: int = 6) -> str:
    ids = list(skill_ids)
    shown = ", ".join(md_escape(match.skill_name(skill)) for skill in ids[:limit])
    return shown + (f" and {len(ids) - limit} more" if len(ids) > limit else "")


def title_link(job: dict) -> str:
    return md_link(short(job["title"]), job["url"])


def source_note(job: dict) -> str:
    """Credit that the source's terms ask for, or an empty string."""
    if job["source"] == "adzuna":
        return f" · via {md_link('Adzuna', ADZUNA_URL)}"
    if job["source"] == "student_list":
        return f" · from the {md_link('speedyapply student list', STUDENT_LIST_URL)}"
    if job["source"] == "himalayas":
        return f" · via {md_link('Himalayas', HIMALAYAS_URL)}"
    if job["source"] == "hackernews_jobs":
        return f" · from {md_link('Hacker News', HACKER_NEWS_URL)}"
    if job["source"] == "manual":
        return " · added by you"
    return ""


def company_and_place(job: dict) -> str:
    location = re.sub(r"\s*,(?:\s*,)+", ",", job.get("location") or "")  # boards send "city, , country"
    place = short(location, 60) or ("Remote" if job.get("remote") else "place not stated")
    return f"{md_escape(short(job['company_name'], 50))}, {md_escape(place)}"


def requirements(job: dict) -> str:
    """What the post asks for, in one line."""
    parts = []
    required = job.get("skills_required") or []
    nice = job.get("skills_nice") or []
    if required:
        parts.append("required: " + names(required))
    if nice:
        parts.append("nice to have: " + names(nice, 4))
    if not required and not nice and job.get("skills"):
        parts.append("mentions: " + names(job["skills"]))
    if job.get("min_years") is not None:
        parts.append(f"minimum experience: {job['min_years']:g} years")
    if job.get("degree_required") not in (None, "none"):
        parts.append("degree: " + md_escape(short(str(job["degree_required"]).replace("_", " "), 40)))
    if job.get("batch_years"):
        parts.append("graduation batch " + "/".join(str(year) for year in job["batch_years"]))
    if job.get("duration_text"):
        parts.append("length: " + md_escape(short(job["duration_text"], 40)))
    if job.get("pay_text"):
        parts.append("pay: " + md_escape(short(job["pay_text"], 60)))
    return "; ".join(parts) or "nothing specific could be read from the post"


def seen_dates(connection: duckdb.DuckDBPyConnection) -> dict[str, date]:
    """Article link -> the India date it was first seen."""
    found = connection.execute("SELECT url, min(seen_at) FROM articles GROUP BY url").fetchall()
    return {url: clock.to_local(seen).date() for url, seen in found if seen}


def events_between(connection: duckdb.DuckDBPyConnection, since: date, today: date) -> list[dict[str, Any]]:
    """Events first seen from `since` to `today`, the most important first.

    An event without a stored article (for example a government notice) counts from its own date.
    """
    seen = seen_dates(connection)
    watchlist = {row[0] for row in connection.execute("SELECT id FROM companies").fetchall()}
    found = []
    for event in rows(connection, "SELECT * FROM company_events ORDER BY event_id"):
        links = [event["source_url"], *(event["source_urls"] or [])]
        first_seen = min((seen[url] for url in links if url in seen), default=event["date"])
        if first_seen and since <= first_seen <= today:
            found.append(event | {"seen_on": first_seen, "watched": event["company_id"] in watchlist})
    found.sort(key=lambda e: e["seen_on"], reverse=True)
    found.sort(key=event_priority)
    return found


def event_priority(event: dict) -> tuple[bool, int, int]:
    """Watchlist companies first, then by how much the event matters, then by how sure it is."""
    return (
        not event["watched"],
        EVENT_ORDER.get(event["type"], 3),
        CONFIDENCE_ORDER.get(event["confidence"], 3),
    )


def event_size(event: dict) -> str:
    low, high, people = event.get("people_low"), event.get("people_high"), event.get("people")
    parts = []
    if low is not None and high is not None and low != high:
        parts.append(f"{low:,} to {high:,} people")
    elif people is not None:
        parts.append(f"{people:,} people")
    if event.get("percent") is not None:
        parts.append(f"{event['percent']:g}% of staff")
    return ", ".join(parts)


def event_sources(event: dict) -> str:
    urls = event.get("source_urls") or [event["source_url"]]
    # Named after the link itself, so that a link can never carry another publisher's name.
    return ", ".join(md_link(urlsplit(url).netloc.removeprefix("www.") or "source", url) for url in urls[:3])


def event_line(event: dict) -> str:
    """One company event with its date, confidence word and source links."""
    kind = md_escape(str(event["type"]).replace("_", " "))
    details = [text for text in (event_size(event), md_escape(event.get("country"))) if text]
    detail = f" ({'; '.join(details)})" if details else ""
    headline = f' "{md_escape(short(event["headline"], 110))}"' if event.get("headline") else ""
    return (
        f"- **{md_escape(short(event['company_name'], 50))}**: {kind}{detail}, {day(event['date'])}, "
        f"{md_escape(event['confidence'])}.{headline} Source: {event_sources(event)}"
    )


def _run_problems(connection: duckdb.DuckDBPyConnection, today: date) -> tuple[list[str], int]:
    """(problem lines from today's latest run of each source, number of runs today)."""
    latest: dict[str, dict] = {}
    todays = 0
    zone = clock.display_tz()  # read once, not for every run
    for run in rows(connection, "SELECT * FROM runs WHERE started_at >= ? ORDER BY started_at, run_id",
                    today - timedelta(days=1)):  # fmt: skip
        if run["source"] not in CALL_COUNTERS and clock.to_local(run["started_at"], zone).date() == today:
            latest[run["source"]] = run
            todays += 1
    lines = []
    for source, run in sorted(latest.items()):
        if run["status"] != "ok":
            why = f": {md_escape(short(run['error'], 140))}" if run["error"] else ""
            lines.append(f"- {md_escape(source)} {run['status']} at {clock.show(run['started_at'])}{why}")
    return lines, todays


def _stale_feeds(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    """Feeds that have not been fetched successfully for a while, or whose newest try failed."""
    feeds = rows(
        connection,
        """SELECT company_id AS feed, max(date) AS last_try, max(date) FILTER (fetch_ok) AS last_good,
                  arg_max(note, date) AS note, arg_max(fetch_ok, date) AS ok_now
           FROM job_snapshots GROUP BY company_id ORDER BY company_id""",
    )
    lines = []
    for feed in feeds:
        good = feed["last_good"]
        stale = good is None or (today - good).days > STALE_AFTER_DAYS
        if stale or not feed["ok_now"]:
            note = f" ({md_escape(short(feed['note'], 100))})" if feed["note"] else ""
            since = f"last good fetch {day(good)}" if good else "never fetched successfully"
            lines.append(f"- Job feed {md_escape(feed['feed'])}: {since}{note}")
    return lines


def data_problems(connection: duckdb.DuckDBPyConnection, today: date, limit: int = 12) -> list[str]:
    lines, runs_today = _run_problems(connection, today)
    lines += _stale_feeds(connection, today)
    if not runs_today:
        lines.insert(0, "- No collection run is recorded for today, so the data may be out of date.")
    unclassified = connection.execute("SELECT count(*) FROM open_jobs WHERE role IS NULL").fetchone()[0]
    if unclassified:
        lines.append(f"- {unclassified:,} open postings are not classified yet, so they are not ranked.")
    if len(lines) > limit:
        lines = [*lines[:limit], f"- and {len(lines) - limit} more; run `buddy doctor` for the full list."]
    return lines


def data_as_of(connection: duckdb.DuckDBPyConnection) -> str:
    newest = connection.execute("SELECT max(fetched_at) FROM job_snapshots WHERE fetch_ok").fetchone()[0]
    return clock.show(newest) if newest else "no job board has been collected yet"


def save(folder: str, name: str, lines: list[str]) -> Path:
    path = config.reports_dir() / folder / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
    return path
