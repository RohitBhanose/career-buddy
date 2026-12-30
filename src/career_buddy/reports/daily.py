"""The daily digest: what to apply to today, readable in two minutes.

What has been shown is remembered in `digest_log`. A job shown on an earlier day is never listed as
new again. Running twice on one day gives the same file and adds nothing to the log.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb

from career_buddy import config, fields
from career_buddy.coach import applications, match
from career_buddy.coach.match import ScoredJob
from career_buddy.coach.recommend import MAX_PER_COMPANY
from career_buddy.models import ELIGIBILITY
from career_buddy.reports import common
from career_buddy.storage.store import Store
from career_buddy.text import md_escape, md_link

TOP_JOBS, NEARLY_JOBS, UNCLEAR_JOBS, NEWS_ITEMS, DEADLINE_ITEMS = 10, 5, 3, 8, 8
Group = list[ScoredJob]


class Shown:
    """What earlier digests already listed.

    A posting counts as shown if its id was logged, or if the same title at the same company was
    logged within the repost window (a repost or another city is not a new job).
    """

    def __init__(self, connection: duckdb.DuckDBPyConnection, store: Store, today: date):
        window = config.settings()["jobs"]["repost_window_days"]
        logged = [row for row in store.read("digest_log") if row["shown_on"] < today]
        jobs = {
            job["job_id"]: job
            for job in common.rows(connection, "SELECT job_id, company_id, title, location FROM jobs")
        }
        self.ids: dict[str, set[str]] = {}
        self.openings: dict[str, set[tuple]] = {}
        for row in logged:
            self.ids.setdefault(row["section"], set()).add(row["job_id"])
            job = jobs.get(row["job_id"])
            if job and (today - row["shown_on"]).days <= window:
                self.openings.setdefault(row["section"], set()).add(match.opening_key(job)[:2])

    def before(self, group: Group, *sections: str) -> bool:
        return any(
            item.job["job_id"] in self.ids.get(section, set())
            or match.opening_key(item.job)[:2] in self.openings.get(section, set())
            for section in sections
            for item in group
        )


def _nearness(job: dict) -> int | None:
    """How close a "one thing missing" job really is: smaller is closer, None is out of reach.

    A PhD, a Master's, years of experience or another country's work permit are not nearly eligible.
    """
    missing = job.get("missing_one")
    if not missing or job.get("seniority") in ("mid", "senior", "lead", "manager"):
        return None
    if missing == "being in a later year of study":
        return 0
    if job.get("location_fit") == "other_india_city" and missing in (job.get("location") or ""):
        # Only internships: a full-time job elsewhere would still need a finished degree.
        return 1 if job.get("internship") else None
    if job.get("eligibility") == "eligible_later":
        return 2  # a later graduation batch or a finished degree
    years = job.get("min_years")
    if missing.endswith("years of experience") and years is not None and years <= 2:
        return 3
    return None


def _missing_words(job: dict) -> str:
    """The one missing thing, spelled out when it is only the city."""
    missing = common.short(job["missing_one"], 100)
    if job.get("location_fit") == "other_india_city" and missing in (job.get("location") or ""):
        return f"a city you can work in (on-site in {missing}); check the rest of the post too"
    return missing


def _split(groups: list[Group], shown: Shown, *sections: str) -> tuple[list[Group], list[Group]]:
    """(groups never listed in these sections, groups already listed)."""
    old = [group for group in groups if shown.before(group, *sections)]
    return [group for group in groups if group not in old], old


def _spread(groups: list[Group], limit: int) -> list[Group]:
    """The best `limit` openings, at most `MAX_PER_COMPANY` from one company while others are left."""
    taken: Counter[str] = Counter()
    first, rest = [], []
    for group in groups:
        company = group[0].job["company_id"]
        (first if taken[company] < MAX_PER_COMPANY else rest).append(group)
        taken[company] += 1
    return (first + rest)[:limit]


def _also_open(group: Group) -> str:
    links = [
        md_link(common.short(other.job.get("location"), 40) or "another opening", other.job["url"])
        for other in group[1:6]
    ]
    more = f" and {len(group) - 6} more" if len(group) > 6 else ""
    return ", ".join(links) + more


def _flags(job: dict) -> str:
    return " · possibly inactive" if job.get("possibly_inactive") else ""


def _entry(number: int, group: Group, public: bool) -> list[str]:
    item = group[0]
    job, score = item.job, item.score
    head = (
        f"### {number}. {common.title_link(job)}\n"
        f"{common.company_and_place(job)} · **{score.total:.0f}/100**{common.source_note(job)}{_flags(job)}"
    )
    lines = [head]
    if not public:
        lines.append(f"- Why: {md_escape(score.why)}")
        missing = common.names(score.missing) if score.missing else "nothing the post names"
        if not item.skills_read:
            missing = "unknown, no skills could be read from the post"
        lines.append(f"- Missing: {missing}")
    lines.append(f"- Needs: {common.requirements(job)}")
    label = md_escape(item.label) if item.label else "not on the watchlist"
    lines.append(f"- Deadline: {common.day(job.get('apply_by'))} · Company: {label}")
    if len(group) > 1:
        lines.append(f"- Also open: {_also_open(group)}")
    if not public:
        lines.append(f"- Track it: `uv run buddy apply add {job['job_id'].replace('`', '')}`")
    return [*lines, ""]


def _one_line(item: ScoredJob, extra: str = "") -> str:
    job = item.job
    return (
        f"- {common.title_link(job)}, {common.company_and_place(job)}"
        f"{common.source_note(job)}{_flags(job)}{extra}"
    )


def _top_section(top: list[Group], old: list[Group], qualified: int, checked: int, public: bool) -> list[str]:
    lines = ["## 1. Top jobs you can apply for", ""]
    if not qualified:
        lines += [
            f"{common.NOT_ENOUGH}: none of the {checked:,} open {fields.word()} postings collected is marked as one "
            "you can apply for today.",
            "",
        ]
    elif not top:
        lines += ["Nothing new since the last digest.", ""]
    elif len(top) < TOP_JOBS:
        lines += [f"Only {len(top)} new jobs qualify, so {len(top)} are shown.", ""]
    for number, group in enumerate(top, start=1):
        lines += _entry(number, group, public)
    if old:
        best = ", ".join(common.title_link(group[0].job) for group in old[:3])
        lines += [f"Still open from earlier digests: {len(old)} (best: {best}).", ""]
    return lines


def _unclear_section(new: list[Group], total: int) -> list[str]:
    if not total:
        return []
    lines = [
        "### The post does not say whether you can apply",
        f"{total} open jobs in your roles are like this. Check before applying.",
    ]
    if new and not any(group[0].job.get("internship") for group in new):
        lines.append("None of those listed here is an internship, and full-time jobs usually need a degree.")
    lines.append("")
    for group in new[:UNCLEAR_JOBS]:
        reasons = group[0].job.get("reasons") or ["the post does not say"]
        lines.append(_one_line(group[0], f". {md_escape(common.short(reasons[0].split(': "')[0], 120))}"))
    return [*lines, ""]


def _deadline_section(
    connection: duckdb.DuckDBPyConnection, today: date, jobs: list[dict], public: bool
) -> list[str]:
    due = [
        job
        for job in jobs
        if job.get("eligibility") in ("eligible_now", "unclear")
        and job.get("apply_by")
        and today <= job["apply_by"] <= today + timedelta(days=7)
    ]
    due.sort(key=lambda job: (job["apply_by"], job["eligibility"], job["job_id"]))
    lines = ["## 2. Deadlines in the next 7 days", ""]
    for job in due[:DEADLINE_ITEMS]:
        note = "" if job["eligibility"] == "eligible_now" else " (check that you can apply)"
        lines.append(
            f"- **{common.day(job['apply_by'])}**: {common.title_link(job)}, "
            f"{common.company_and_place(job)}{common.source_note(job)}{note}"
        )
    if len(due) > DEADLINE_ITEMS:
        lines.append(f"- and {len(due) - DEADLINE_ITEMS} more.")
    if not due:
        lines.append("No open job you could apply for states a deadline in the next 7 days.")
    if not public:
        for row in applications.due_follow_ups(connection, today):
            lines.append(
                f"- Follow up: {md_link(common.short(row['title']), row['url'])} at "
                f"{md_escape(row['company_name'])} ({row['status']}, due {common.day(row['follow_up_on'])})"
            )
    return [*lines, ""]


def _news_section(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    events = common.events_between(connection, today - timedelta(days=1), today)
    lines = ["## 3. Company news from the last day", ""]
    lines += [common.event_line(event) for event in events[:NEWS_ITEMS]]
    if len(events) > NEWS_ITEMS:
        lines.append(f"- and {len(events) - NEWS_ITEMS} more events.")
    if not events:
        lines.append("No layoff, hiring, funding or office event was seen in the last day.")
    return [*lines, ""]


def _nearly_section(new: list[Group], old: list[Group]) -> list[str]:
    lines = ["## 4. Nearly eligible: one thing missing", ""]
    for group in new[:NEARLY_JOBS]:
        item = group[0]
        lines.append(_one_line(item, f". Missing: {md_escape(_missing_words(item.job))}"))
    if not new:
        lines.append("No new job is one step away today.")
    if old:
        lines.append(f"- {len(old)} listed in earlier digests are still open.")
    return [*lines, ""]


def _log(store: Store, today: date, sections: dict[str, list[Group]]) -> None:
    entries: list[dict[str, Any]] = [
        {"job_id": item.job["job_id"], "shown_on": today, "section": section, "rank": number,
         "score": item.score.total}
        for section, groups in sections.items()
        for number, group in enumerate(groups, start=1)
        for item in group
    ]  # fmt: skip
    if entries:
        store.upsert("digest_log", today, entries)


def write_daily(connection: duckdb.DuckDBPyConnection, store: Store, today: date) -> Path:
    """Write reports/daily/<date>.md and remember which jobs it listed."""
    public = config.is_public_mode()
    profile = config.profile()
    shown = Shown(connection, store, today)
    preferred = set(profile.get("preferred_roles") or [])

    every = match.rank(connection, today, profile, ELIGIBILITY)  # scored once, then split

    def of(*kinds: str) -> list[ScoredJob]:
        return [item for item in every if item.job["eligibility"] in kinds]

    qualified = match.group_openings(of("eligible_now"))
    new, old = _split(qualified, shown, "top")
    top = _spread(new, TOP_JOBS)

    unclear = match.group_openings([s for s in of("unclear") if s.job["role"] in preferred])
    unclear_new, _ = _split(unclear, shown, "unclear", "top")
    unclear_new.sort(key=lambda g: not g[0].job.get("internship"))  # a student needs internships first

    not_yet = of("eligible_later", "not_eligible", "unclear")
    nearly = match.group_openings([s for s in not_yet if _nearness(s.job) is not None])
    nearly.sort(
        key=lambda g: (g[0].job["role"] not in preferred, _nearness(g[0].job), not g[0].job.get("internship"))
    )
    nearly_new, nearly_old = _split(nearly, shown, "nearly", "top")

    listed_nearly = {item.job["job_id"] for group in nearly_new[:NEARLY_JOBS] for item in group}
    unclear_new = [g for g in unclear_new if not any(item.job["job_id"] in listed_nearly for item in g)]

    lines = [
        f"# Career Buddy, {today:%A} {common.day(today)}",
        "",
        f"Job boards last collected: {common.data_as_of(connection)}. "
        f"{len(qualified)} openings you can apply for now; {len(new)} not shown before.",
        "",
    ]
    lines += _top_section(top, old, len(qualified), len(every), public)
    lines += _unclear_section(unclear_new, len(unclear))
    lines += _deadline_section(connection, today, [item.job for item in every], public)
    lines += _news_section(connection, today)
    lines += _nearly_section(nearly_new, nearly_old)
    problems = common.data_problems(connection, today)
    lines += ["## 5. Data problems", "", *(problems or ["Nothing went wrong today."])]

    path = common.save("daily", today.isoformat(), lines)
    _log(
        store, today, {"top": top, "unclear": unclear_new[:UNCLEAR_JOBS], "nearly": nearly_new[:NEARLY_JOBS]}
    )
    return path
