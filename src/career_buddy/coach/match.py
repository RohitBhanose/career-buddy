"""Score how well an open job fits me, out of 100.

Eligibility is not a score part: it decides which jobs are scored at all. A post in which no skill
was recognised gets 0 of the 40 skill points and is ranked after every post whose skills could be
read, so a vague advert can never push a real match down the list.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

import duckdb

from career_buddy import config
from career_buddy.classify import skills as skill_dictionary
from career_buddy.companies import labels
from career_buddy.text import fold, normalise_title

SKILL_POINTS, ROLE_POINTS, LOCATION_POINTS, FRESHNESS_POINTS, COMPANY_POINTS = 40, 20, 15, 15, 10
REQUIRED_WEIGHT, OTHER_WEIGHT = 2, 1
# (posted no more than this many days ago, points)
FRESHNESS_BANDS = ((3, 15.0), (7, 12.0), (14, 9.0), (30, 6.0), (60, 3.0))
# Without a posting date we only know when we first saw it, so it can earn at most half.
FIRST_SEEN_ONLY_CAP = FRESHNESS_POINTS / 2
# Sources whose rows must never be published (PUBLIC_MODE).
PRIVATE_SOURCES = ("adzuna", "student_list", "himalayas", "email")

# classify.eligibility's `location_fit` -> (points out of 15, what to tell the student)
LOCATION_FIT = {
    "profile_city": (15.0, "in one of your cities"),
    "remote": (15.0, "remote"),
    "sponsored_abroad": (9.0, "abroad with visa sponsorship"),
    "remote_unclear": (8.0, "remote, countries not stated"),
    "india_city_unstated": (8.0, "in India, city not stated"),
    "unknown": (5.0, "place not clear"),
}
# City spellings removed from titles when grouping one company's city-by-city copies.
CITY_NAMES = (
    "bengaluru", "bangalore", "hyderabad", "pune", "chennai", "mumbai", "delhi ncr", "delhi", "ncr",
    "gurugram", "gurgaon", "noida", "kolkata", "ahmedabad", "kochi", "coimbatore",
)  # fmt: skip
_WORK_STYLE_WORDS = ("remote", "hybrid", "onsite", "on site", "india")


@dataclass(frozen=True)
class Score:
    total: float
    parts: dict[str, float]  # skills, role, location, freshness, company
    matched: list[str]  # skill ids the post asks for that I know or am learning
    missing: list[str]  # skill ids the post asks for that I do not have
    why: str


@dataclass(frozen=True)
class ScoredJob:
    job: dict[str, Any]
    score: Score
    label: str | None = None  # company label, None when the company is not on the watchlist

    @property
    def skills_read(self) -> bool:
        return bool(self.score.matched or self.score.missing)


def skill_distances(profile: dict) -> dict[str, float]:
    """How far I am from each skill in my profile: 0 = know it, 0.5 = learning it.

    Any skill not listed here counts as 1 (missing).
    """
    distances: dict[str, float] = {}
    for names, distance in ((profile.get("skills_learning"), 0.5), (profile.get("skills_known"), 0.0)):
        for name in names or []:
            distances[skill_dictionary.resolve(name) or fold(name)] = distance
    return distances


def wanted_skills(job: dict[str, Any]) -> dict[str, int]:
    """Skill ids the post asks for, each with its weight (required counts double)."""
    weights = dict.fromkeys(job.get("skills") or [], OTHER_WEIGHT)
    weights.update(dict.fromkeys(job.get("skills_nice") or [], OTHER_WEIGHT))
    weights.update(dict.fromkeys(job.get("skills_required") or [], REQUIRED_WEIGHT))
    return weights


def _skill_part(job: dict, distances: dict[str, float]) -> tuple[float, list[str], list[str]]:
    weights = wanted_skills(job)
    ordered = sorted(weights, key=lambda skill: (-weights[skill], skill))
    matched = [skill for skill in ordered if distances.get(skill, 1.0) < 1.0]
    missing = [skill for skill in ordered if skill not in matched]
    if not weights:
        return 0.0, matched, missing
    have = sum(weights[skill] * (1.0 - distances.get(skill, 1.0)) for skill in weights)
    return SKILL_POINTS * have / sum(weights.values()), matched, missing


def _role_part(job: dict, profile: dict) -> float:
    """First preference earns all 20 points, each later one an equal step less, others none."""
    preferred = profile.get("preferred_roles") or []
    if job.get("role") not in preferred:
        return 0.0
    return ROLE_POINTS * (len(preferred) - preferred.index(job["role"])) / len(preferred)


def _location_part(job: dict) -> tuple[float, str]:
    """Points and words for the classifier's `location_fit`."""
    return LOCATION_FIT.get(job.get("location_fit") or "unknown", (0.0, "outside where I can work"))


def age_in_days(job: dict, today: date) -> tuple[int, bool] | None:
    """(days since it appeared, whether that date is the company's posting date)."""
    posted, seen = job.get("posted_at"), job.get("first_seen")
    when = posted or seen
    if not when:
        return None
    return max((today - when.date()).days, 0), bool(posted)


def _freshness_part(job: dict, today: date) -> float:
    age = age_in_days(job, today)
    if age is None:
        return 0.0
    days, posted = age
    points = next((points for limit, points in FRESHNESS_BANDS if days <= limit), 0.0)
    return points if posted else min(points, FIRST_SEEN_ONLY_CAP)


def _why(
    job: dict, profile: dict, distances: dict[str, float], matched: list[str], place: str, today: date
) -> str:
    known = [skill_name(skill) for skill in matched if distances.get(skill) == 0.0]
    learning = [skill_name(skill) for skill in matched if distances.get(skill) == 0.5]
    reasons = []
    if known:
        reasons.append("you know " + ", ".join(known))
    if learning:
        reasons.append("you are learning " + ", ".join(learning))
    preferred = profile.get("preferred_roles") or []
    if job.get("role") in preferred:
        rank_no = preferred.index(job["role"]) + 1
        reasons.append(f"{role_name(job['role'])} is your role choice {rank_no} of {len(preferred)}")
    reasons.append(place)
    age = age_in_days(job, today)
    if age:
        days, posted = age
        when = "today" if days == 0 else "1 day ago" if days == 1 else f"{days} days ago"
        reasons.append(f"{'posted' if posted else 'first seen'} {when}")
    return "; ".join(reasons)


def score_job(
    job: dict, profile: dict, label_points: int, today: date, distances: dict[str, float] | None = None
) -> Score:
    """Score one job. `label_points` is the company label's share (0 to 10).

    `distances` is `skill_distances(profile)`. Pass it when scoring many jobs: working it out for each
    of 7,000 postings took longer than the scoring.
    """
    distances = skill_distances(profile) if distances is None else distances
    skills, matched, missing = _skill_part(job, distances)
    location, place = _location_part(job)
    parts = {
        "skills": round(skills, 1),
        "role": round(_role_part(job, profile), 1),
        "location": location,
        "freshness": _freshness_part(job, today),
        "company": float(label_points),
    }
    why = _why(job, profile, distances, matched, place, today)
    return Score(round(sum(parts.values()), 1), parts, matched, missing, why)


def skill_name(skill_id: str) -> str:
    """Display name of a skill id, for people."""
    entry = skill_dictionary.all_skills().get(skill_id)
    return entry["name"] if entry else skill_id.replace("_", " ")


ROLE_NAMES = {
    "ai_llm_engineer": "AI/LLM engineer",
    "ml_engineer": "ML engineer",
    "mlops": "MLOps",
    "devops_sre_platform": "DevOps/SRE/platform",
    "qa": "QA",
    "full_stack": "full stack",
}


def role_name(role: str | None) -> str:
    return ROLE_NAMES.get(role or "", (role or "unknown").replace("_", " "))


def open_jobs(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Open tech postings as dictionaries, without the long description text.

    In public mode private sources are left out.
    """
    cursor = connection.execute(
        "SELECT * EXCLUDE (description) FROM open_jobs "
        "WHERE role IS NOT NULL AND role <> 'not_tech' ORDER BY job_id"
    )
    names = [column[0] for column in cursor.description]
    jobs = [dict(zip(names, values, strict=True)) for values in cursor.fetchall()]
    if config.is_public_mode():
        jobs = [j for j in jobs if j["source"] not in PRIVATE_SOURCES and not j["private_only"]]
    return jobs


def score_jobs(
    jobs: Iterable[dict], connection: duckdb.DuckDBPyConnection, today: date, profile: dict | None = None
) -> list[ScoredJob]:
    """Score the given postings and return them best first."""
    profile = profile or config.profile()
    jobs = list(jobs)
    watched = {row[0] for row in connection.execute("SELECT id FROM companies").fetchall()}
    known = labels.labels_for(connection, sorted({job["company_id"] for job in jobs} & watched), today)
    distances = skill_distances(profile)
    scored = []
    for job in jobs:
        company = known.get(job.get("company_id"))
        label = company.label if company else None
        score = score_job(job, profile, labels.label_points(label), today, distances)
        scored.append(ScoredJob(job, score, label))
    return sorted(scored, key=lambda s: (not s.skills_read, -s.score.total, s.job["job_id"]))


def deadline_passed(job: dict, today: date) -> bool:
    return bool(job.get("apply_by")) and job["apply_by"] < today


def rank(
    connection: duckdb.DuckDBPyConnection,
    today: date,
    profile: dict | None = None,
    eligibility: tuple[str, ...] = ("eligible_now",),
) -> list[ScoredJob]:
    """Open tech jobs I could apply for, best first. Jobs whose deadline has passed are left out."""
    jobs = [
        job
        for job in open_jobs(connection)
        if job.get("eligibility") in eligibility and not deadline_passed(job, today)
    ]
    return score_jobs(jobs, connection, today, profile)


def opening_key(job: dict) -> tuple[str, str, str]:
    """Company and title with place names removed, so city-by-city copies fall together."""
    title = f" {normalise_title(job['title'])} "
    places = [normalise_title(part) for part in re.split(r"[,;/|()]| - ", job.get("location") or "")]
    places += CITY_NAMES
    for place in sorted({*places, *_WORK_STYLE_WORDS}, key=len, reverse=True):
        if place:
            title = title.replace(f" {place} ", " ")
    return job["company_id"], " ".join(title.split()), job.get("role") or ""


def group_openings(ranked: list[ScoredJob]) -> list[list[ScoredJob]]:
    """Put near-identical openings of one company together, keeping the ranking order."""
    groups: dict[tuple, list[ScoredJob]] = {}
    for item in ranked:
        groups.setdefault(opening_key(item.job), []).append(item)
    return list(groups.values())
