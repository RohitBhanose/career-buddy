"""Skill gaps: what the postings I could get ask for, and I do not yet have.

score = share of postings asking for the skill x distance (learning 0.5, missing 1) x rising boost.
Postings are those marked eligible_now or eligible_later in my preferred roles that name at least one
skill. One title at one company counts once, so a job listed in five cities cannot inflate a skill.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import duckdb

from career_buddy.coach import match
from career_buddy.radar import trends as radar

MIN_POSTINGS = 10
RISING_BOOST = 1.1
EXAMPLES = 3
ELIGIBLE = ("eligible_now", "eligible_later")
# Broad words that are not one thing a person can sit down and learn in a week.
NOT_LEARNABLE = frozenset({
    "agile", "artificial_intelligence", "business_intelligence", "cloud_computing", "data_analysis",
    "data_science", "generative_ai", "mobile_development",
})  # fmt: skip


@dataclass(frozen=True)
class Gap:
    skill: str
    name: str
    postings: int  # postings that ask for it
    total: int  # postings looked at
    distance: float
    rising: bool
    score: float
    examples: list[tuple[str, str, str]]  # (title, company, link)


def gap_postings(connection: duckdb.DuckDBPyConnection, profile: dict) -> list[dict[str, Any]]:
    """The postings every gap is counted from, newest first."""
    preferred = set(profile.get("preferred_roles") or [])
    jobs = [
        job
        for job in match.open_jobs(connection)
        if job.get("eligibility") in ELIGIBLE and job.get("role") in preferred and match.wanted_skills(job)
    ]
    jobs.sort(key=lambda job: (job.get("posted_at") or job["first_seen"], job["job_id"]), reverse=True)
    unique: dict[tuple, dict[str, Any]] = {}
    for job in jobs:
        unique.setdefault(match.opening_key(job), job)
    return list(unique.values())


def skill_gaps(
    connection: duckdb.DuckDBPyConnection, profile: dict, trends: Iterable[radar.Trend] | None = None
) -> list[Gap]:
    """Gaps, biggest first. Empty until there are `MIN_POSTINGS` postings to count from."""
    postings = gap_postings(connection, profile)
    if len(postings) < MIN_POSTINGS:
        return []
    distances = match.skill_distances(profile)
    rising = {t.entity for t in trends or [] if t.entity_type == "skill" and t.call == radar.RISING}
    asking: dict[str, list[dict]] = {}
    for job in postings:
        for skill in match.wanted_skills(job):
            asking.setdefault(skill, []).append(job)

    gaps = []
    for skill, jobs in asking.items():
        distance = distances.get(skill, 1.0)
        if distance == 0.0 or skill in NOT_LEARNABLE:
            continue
        boost = RISING_BOOST if skill in rising else 1.0
        gaps.append(
            Gap(
                skill=skill,
                name=match.skill_name(skill),
                postings=len(jobs),
                total=len(postings),
                distance=distance,
                rising=skill in rising,
                score=round(len(jobs) / len(postings) * distance * boost, 4),
                examples=[(j["title"], j["company_name"], j["url"]) for j in jobs[:EXAMPLES]],
            )
        )
    return sorted(gaps, key=lambda g: (-g.score, -g.postings, g.skill))
