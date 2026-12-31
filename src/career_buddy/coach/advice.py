"""What to do about one job before applying, the most useful thing first.

Everything here is worked out from the post, my skills and my resume by fixed rules. Points are those of
`match.score_job`: what the match would gain if I knew the skill. It never tells me to claim something that is not true.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from career_buddy.coach import match, recommend
from career_buddy.coach.gaps import NOT_LEARNABLE
from career_buddy.me import tailor
from career_buddy.me.resume import Resume
from career_buddy.me.skillset import REAL_USE, Skill
from career_buddy.text import safe_url

CHECK, RESUME, LEARN = "check", "resume", "learn"
SOON_DAYS, MOST_TO_LEARN = 7, 5
_NUMBER = re.compile(r"\d")


@dataclass(frozen=True)
class Step:
    kind: str  # check, resume or learn
    title: str
    detail: str = ""
    points: float = 0.0  # what the match would gain
    link: str | None = None


def _worth(job: dict, distances: dict[str, float]) -> dict[str, float]:
    """Skill the post asks for -> points the match gains once I know it."""
    weights = match.wanted_skills(job)
    total = sum(weights.values())
    return {
        skill: round(match.SKILL_POINTS * weight * distances.get(skill, 1.0) / total, 1)
        for skill, weight in weights.items()
        if distances.get(skill, 1.0) > 0
    }


def _checks(job: dict, today: date) -> list[Step]:
    steps = []
    reasons = job.get("reasons") or []
    why = reasons[0].rstrip(".") + "." if reasons else ""  # the first reason is the one that decided it
    titles = {
        "not_eligible": "The post seems to rule you out",
        "eligible_later": "This is for people further along than you are",
        "unclear": "Make sure that you may apply",
    }
    if title := titles.get(job.get("eligibility")):
        steps.append(Step(CHECK, title, why))
    if closes := job.get("apply_by"):
        days = (closes - today).days
        if days < 0:
            steps.append(Step(CHECK, "The last date has passed", f"It was {closes:%d %b %Y}."))
        elif days <= SOON_DAYS:
            left = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
            steps.append(Step(CHECK, f"It closes {left}", "Apply first and learn afterwards."))
    return steps


def _on_paper(job: dict, resume: Resume, mine: list[Skill]) -> list[Step]:
    """What my resume leaves out or only names, about this post and in general."""
    by_id = {skill.id: skill for skill in mine}
    shown, unshown, _ = tailor.coverage(resume, job, mine)
    steps = []
    for skill in unshown:
        proof = next((p for p in by_id[skill].proofs if p.kind in REAL_USE), None)
        where = f"It shows in {proof.where}. " if proof else ""
        steps.append(
            Step(RESUME, f"Put {match.skill_name(skill)} on your resume",
                 f"The post asks for it and you have it, but your resume does not say so. {where}")
        )  # fmt: skip
    for skill in shown:
        known = by_id.get(skill)
        if known and not any(p.kind in REAL_USE for p in known.proofs):
            steps.append(
                Step(RESUME, f"Show where you used {known.name}",
                     "Your resume names it, but no job or project line does. If you have used it, say where.")
            )  # fmt: skip
    entries = [e for kind in ("experience", "projects") for s in resume.of_kind(kind) for e in s.entries]
    bullets = [bullet for entry in entries for bullet in entry.bullets]
    if not entries:
        steps.append(Step(RESUME, "Add a project", "Your resume shows no job and no project yet."))
    elif bullets and not any(_NUMBER.search(bullet) for bullet in bullets):
        steps.append(
            Step(RESUME, "Put a real number in one line", "How many users, rows, samples or hours? None of your lines says.")
        )  # fmt: skip
    if not resume.contacts:
        steps.append(Step(RESUME, "Add your email and phone number", "No contact details were found."))
    return steps


def _to_learn(job: dict, distances: dict[str, float]) -> list[Step]:
    required = set(job.get("skills_required") or [])
    plans = recommend.learning_plans()
    steps = []
    for skill, points in _worth(job, distances).items():
        if skill in NOT_LEARNABLE:
            continue
        started = distances.get(skill, 1.0) < 1.0
        plan = plans.get(skill) or {}
        need = "The post requires it." if skill in required else "The post mentions it."
        practice = f" Build this: {plan['build']}" if plan.get("build") else ""
        steps.append(
            Step(LEARN, f"{'Finish learning' if started else 'Learn'} {match.skill_name(skill)}", need + practice,
                 points, safe_url(plan.get("docs_url")) if plan.get("status") == 200 else None)
        )  # fmt: skip
    return sorted(steps, key=lambda step: (-step.points, step.title))[:MOST_TO_LEARN]


def steps(
    job: dict[str, Any],
    resume: Resume | None,
    mine: Iterable[Skill],
    distances: dict[str, float],
    today: date,
) -> list[Step]:
    """Everything worth doing before this application. Checks first, then the resume, then what to learn."""
    paper = _on_paper(job, resume, list(mine)) if resume else [
        Step(RESUME, "Add your resume", "Until then only the skills in your profile are compared.")
    ]  # fmt: skip
    return [*_checks(job, today), *paper, *_to_learn(job, distances)]


def reachable(score: float, found: Iterable[Step]) -> float:
    """The match after learning what `found` names."""
    return round(min(score + sum(step.points for step in found), 100), 1)
