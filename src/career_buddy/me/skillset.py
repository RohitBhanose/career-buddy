"""What my resume and my code show about each skill, and where I stand for the roles I want.

The rule is short enough to argue with: I *have* a skill when a job, a project or my own code uses it
and at least one more place backs that up. When only one place says so, I am *learning* it. I can
overrule any answer, and my answer is then kept.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from career_buddy import config
from career_buddy.classify import skills as skill_dictionary
from career_buddy.coach import match
from career_buddy.me import vault
from career_buddy.me.resume import Resume
from career_buddy.storage.store import replace_file

HAVE, LEARNING, NOT_MINE = "have", "learning", "not mine"
LEVELS = (HAVE, LEARNING, NOT_MINE)
REAL_USE = ("job", "project", "code")
CHOICES = "skills.json"
ASKED_SHOWN, MIN_POSTINGS = 8, 5


@dataclass(frozen=True)
class Proof:
    kind: str  # job, project, code, described, listed, profile
    where: str
    link: str = ""


@dataclass(frozen=True)
class Skill:
    id: str
    level: str
    proofs: tuple[Proof, ...]
    chosen: bool = False  # I set the level myself

    @property
    def name(self) -> str:
        return match.skill_name(self.id)


@dataclass(frozen=True)
class Standing:
    """How my skills compare with what one role's postings ask for."""

    role: str
    postings: int
    asked: tuple[tuple[str, int, str | None], ...]  # (skill, postings asking, my level)

    @property
    def have(self) -> int:
        return sum(level == HAVE for _, _, level in self.asked)


def find_proofs(resume: Resume | None, github: dict[str, Any] | None) -> dict[str, list[Proof]]:
    """Skill id -> every place that shows it."""
    found: dict[str, list[Proof]] = defaultdict(list)
    for section in resume.sections if resume else ():
        kind = {"experience": "job", "projects": "project"}.get(section.kind)
        if kind:
            for entry in section.entries:
                for skill in skill_dictionary.find_skills(entry.text()):
                    found[skill].append(Proof(kind, entry.title, entry.link))
            loose = "\n".join(f"- {line}" for line in section.lines)
        else:
            loose = section.text()
        for skill in skill_dictionary.find_skills(loose):
            if not any(p.kind == "listed" and p.where == section.name for p in found[skill]):
                found[skill].append(Proof("listed", section.name))
    for repo in (github or {}).get("repos", []):
        for skill, how in repo["proof"].items():
            found[skill].append(Proof("code", f"{repo['name']}: {how}", repo["url"]))
        for skill in repo["mentioned"]:
            found[skill].append(Proof("described", f"the description of {repo['name']}", repo["url"]))
    return dict(found)


def judge(proofs: Iterable[Proof]) -> str:
    proofs = list(proofs)
    return HAVE if len(proofs) >= 2 and any(p.kind in REAL_USE for p in proofs) else LEARNING


def evaluate(
    resume: Resume | None, github: dict[str, Any] | None, profile: dict, chosen: dict[str, str] | None = None
) -> list[Skill]:
    """Every skill with its level: my own choice first, then the evidence, then my old profile."""
    chosen = chosen or {}
    proofs = find_proofs(resume, github)
    stated: dict[str, str] = {}
    for names, level in ((profile.get("skills_learning"), LEARNING), (profile.get("skills_known"), HAVE)):
        for name in names or []:
            if skill := skill_dictionary.resolve(name):
                stated[skill] = level
    skills = []
    for skill in {*proofs, *stated, *(s for s in chosen if s in skill_dictionary.all_skills())}:
        found = proofs.get(skill, [])
        if not found and skill in stated:
            found = [Proof("profile", "your profile, without other evidence")]
            level = stated[skill]
        else:
            level = judge(found)
        skills.append(Skill(skill, chosen.get(skill, level), tuple(found), skill in chosen))
    order = {HAVE: 0, LEARNING: 1, NOT_MINE: 2}
    real = lambda s: sum(p.kind in REAL_USE for p in s.proofs)  # noqa: E731
    return sorted(skills, key=lambda s: (order[s.level], -real(s), -len(s.proofs), s.name.lower()))


def standing(jobs: Iterable[dict], roles: Iterable[str], levels: dict[str, str]) -> list[Standing]:
    """For each role I want: the skills its open postings ask for most, and whether I have them."""
    wanted: dict[str, dict[tuple, set[str]]] = defaultdict(dict)
    for job in jobs:
        if job.get("eligibility") in ("eligible_now", "eligible_later"):
            skills = set(match.wanted_skills(job))
            if skills:  # one title per company counts once
                wanted[job["role"]].setdefault(match.opening_key(job), skills)
    found = []
    for role in roles:
        openings = list(wanted.get(role, {}).values())
        counts = Counter(skill for skills in openings for skill in skills)
        top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:ASKED_SHOWN]
        asked = tuple((skill, count, levels.get(skill)) for skill, count in top)
        found.append(Standing(role, len(openings), asked if len(openings) >= MIN_POSTINGS else ()))
    return found


# --- Saving --------------------------------------------------------------------------------------


def choices() -> dict[str, str]:
    return vault.read_json(CHOICES, {})


def choose(skill: str, level: str | None) -> None:
    """Keep my own answer for one skill, or go back to the evidence with None."""
    if level is not None and level not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}")
    kept = choices()
    if level is None:
        kept.pop(skill, None)
    else:
        kept[skill] = level
    vault.write_json(CHOICES, kept)


def save_to_profile(skills: Iterable[Skill]) -> bool:
    """Write the levels into `config/profile.yaml`, which scoring, the coach and the digest read.

    Only the two skill lines change, so comments and every other setting stay as I wrote them.
    Returns whether anything changed.
    """
    known = sorted(s.id for s in skills if s.level == HAVE)
    learning = sorted(s.id for s in skills if s.level == LEARNING)
    path = config.home() / "config" / "profile.yaml"
    before = path.read_text(encoding="utf-8")
    text = before
    for key, values in (("skills_known", known), ("skills_learning", learning)):
        text, count = re.subn(
            rf"(?m)^{key}:[^\n]*(?:\n[ \t]*-[^\n]*)*$", f"{key}: [{', '.join(values)}]", text, count=1
        )
        if not count:
            text += f"\n{key}: [{', '.join(values)}]\n"
        text = re.sub(rf"(?m)^[ \t]+-[ \t]+{key}[ \t]*\n", "", text)  # no longer a default to confirm
    if text == before:
        return False
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    replace_file(temporary, path)
    return True
