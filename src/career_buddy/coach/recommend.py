"""The weekly plan: one skill to work on and three jobs to apply to.

Study plans and documentation links live in the `learning.yaml` of each field. A skill is only recommended when
its link answered 200 on the date recorded there; nothing is invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from career_buddy import fields
from career_buddy.coach.gaps import Gap
from career_buddy.coach.match import ScoredJob, group_openings, opening_key
from career_buddy.text import fold, normalise_title

JOBS_PER_WEEK = 3
MAX_PER_COMPANY = 2  # "avoid three from the same company"


@dataclass(frozen=True)
class Recommendation:
    gap: Gap
    hours: int
    reading_hours: int
    building_hours: int
    checking_hours: int
    learn: str
    build: str
    done: str
    docs_url: str
    checked_at: date


def learning_plans() -> dict[str, dict[str, Any]]:
    """skill id -> study plan from the `learning.yaml` of my field."""
    return fields.load("learning")["skills"]


def weekly_skill(gaps: list[Gap], profile: dict) -> Recommendation | None:
    """The biggest gap that has a study plan with a checked documentation link."""
    plans = learning_plans()
    hours = int(profile.get("study_hours_per_week") or 8)
    reading = max(1, round(hours * 3 / 8))
    checking = max(1, round(hours / 8))
    for gap in gaps:
        plan = plans.get(gap.skill)
        if plan and plan.get("status") == 200 and plan.get("docs_url"):
            return Recommendation(
                gap=gap,
                hours=hours,
                reading_hours=reading,
                building_hours=max(hours - reading - checking, 0),
                checking_hours=checking,
                learn=plan["learn"],
                build=plan["build"],
                done=plan["done"],
                docs_url=plan["docs_url"],
                checked_at=plan["checked_at"],
            )
    return None


def _already_applied(item: ScoredJob, applications: list[dict]) -> bool:
    """Anything past `saved` counts, matched by id, link, or company and title."""
    job = item.job
    name = (fold(job["company_name"]), normalise_title(job["title"]))
    return any(
        row["status"] != "saved"
        and (
            (row.get("job_id") == job["job_id"])
            or (row.get("url") and row["url"] == job["url"])
            or (fold(row["company_name"]), normalise_title(row["title"])) == name
        )
        for row in applications
    )


def _reason(item: ScoredJob) -> str:
    job, score = item.job, item.score
    parts = [f"score {score.total:.0f}/100", score.why]
    asked = len(score.matched) + len(score.missing)
    if asked:
        parts.append(f"you have or are learning {len(score.matched)} of the {asked} skills it names")
    if job.get("apply_by"):
        parts.append(f"apply by {job['apply_by']:%d %b %Y}")
    return "; ".join(parts)


def three_jobs(ranked: list[ScoredJob], applications: list[dict]) -> list[tuple[ScoredJob, str]]:
    """Up to three jobs worth applying to now, spread across companies, each with its reason."""
    applied = {opening_key(item.job) for item in ranked if _already_applied(item, applications)}
    best = [group[0] for group in group_openings(ranked) if opening_key(group[0].job) not in applied]
    chosen: list[ScoredJob] = []
    for limit in (1, MAX_PER_COMPANY):  # first one per company, then fill from companies already used
        for item in best:
            used = sum(1 for other in chosen if other.job["company_id"] == item.job["company_id"])
            if len(chosen) < JOBS_PER_WEEK and item not in chosen and used < limit:
                chosen.append(item)
    return [(item, _reason(item)) for item in chosen]
