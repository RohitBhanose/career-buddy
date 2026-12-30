"""Fit my resume to one posting by choosing and ordering what is already true.

It never writes a claim. It moves the most relevant projects, bullets and skills up, adds a skill or a
project only when my own code proves it, and leaves out what matters least until it fits one page.
Every change is listed, and so is what the post asks for that I do not have.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from rapidfuzz import fuzz

from career_buddy import clock, student
from career_buddy.classify import skills as skill_dictionary
from career_buddy.coach import match
from career_buddy.me.resume import Entry, Resume, Section
from career_buddy.me.skillset import HAVE, Skill
from career_buddy.text import fold

# Lines that fit on one A4 page in `pdf.py`'s layout. The PDF is measured afterwards, so this is
# only the first guess, and smaller budgets are tried when it does not fit.
PAGE_LINES = 56
LINE_CHARS = 108
BUDGETS = (PAGE_LINES, 51, 46, 41, 36)
SKILL_WEIGHT, WORD_POINTS_MAX = 10, 5
MAX_ADDED_PROJECTS, MIN_PROJECTS = 2, 2
_WORD = re.compile(r"[a-z][a-z+#]{4,}")
_POINTS_BACK = re.compile(r"(?i)^\W*(?:\w+\W+){0,3}(?:them|it|its|this|these|those|then|also|same|which)\b")
_COMMON = frozenset(
    [
        "about",
        "their",
        "there",
        "which",
        "would",
        "these",
        "those",
        "other",
        "using",
        "through",
        "across",
        "within",
        "where",
        "while",
        "being",
        "strong",
        "ability",
        "experience",
        "working",
        "knowledge",
        "skills",
        "candidate",
        "looking",
        "build",
        "building",
        "including",
        "years",
        "company",
        "teams",
        "great",
        "every",
        "should",
        "hands",
        "please",
        "apply",
        "intern",
        "internship",
        "engineer",
        "student",
    ]
)


@dataclass(frozen=True)
class Tailored:
    resume: Resume
    changes: tuple[str, ...]
    shown: tuple[str, ...]  # skills the post asks for that this resume shows
    unshown: tuple[str, ...]  # asked for, and mine, but nothing on the resume shows them
    missing: tuple[str, ...]  # asked for, and not mine


@dataclass(frozen=True)
class _Post:
    weights: dict[str, int]
    words: frozenset[str]

    def score(self, text: str) -> int:
        """How much a piece of my resume has to do with the post."""
        skills = sum(self.weights.get(skill, 0) for skill in skill_dictionary.find_skills(text))
        shared = len(self.words & _content_words(text))
        return SKILL_WEIGHT * skills + min(shared, WORD_POINTS_MAX)


def _content_words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(fold(text))) - _COMMON


def _names(ids: Iterable[str]) -> str:
    names = [match.skill_name(skill) for skill in ids]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _lines_of(text: str) -> int:
    return 1 + len(text) // LINE_CHARS


def estimated_lines(resume: Resume) -> int:
    """Roughly how many printed lines the resume takes."""
    total = 4
    for section in resume.sections:
        total += 2 + sum(_lines_of(line) for line in section.lines)
        for entry in section.entries:
            total += 1 + sum(_lines_of(bullet) for bullet in entry.bullets)
    return total


# --- Skills --------------------------------------------------------------------------------------


def _split_list(line: str) -> tuple[str, list[str]]:
    label, colon, rest = line.partition(":")
    if not colon or len(label) > 40:
        label, rest = "", line
    # Commas inside brackets belong to one item: "AWS (S3, Lambda)".
    return label.strip(), [item.strip() for item in re.split(r"[,;](?![^(]*\))", rest) if item.strip()]


def _order_skills(section: Section, post: _Post) -> Section:
    """Asked-for skills first within each line, and the lines with most of them first."""
    lines = []
    for line in section.lines:
        label, items = _split_list(line)
        if len(items) < 2:
            lines.append((post.score(line), line))
            continue
        value = lambda item: sum(post.weights.get(s, 0) for s in skill_dictionary.find_skills(f"- {item}"))  # noqa: E731
        ordered = ", ".join(sorted(items, key=value, reverse=True))
        lines.append((sum(map(value, items)), f"{label}: {ordered}" if label else ordered))
    lines.sort(key=lambda pair: -pair[0])
    return replace(section, lines=tuple(line for _, line in lines))


def _skills_section(resume: Resume, post: _Post, mine: list[Skill], changes: list[str]) -> Resume:
    listed = resume.of_kind("skills")
    proven = [s for s in mine if s.level == HAVE and s.id in post.weights]
    if not listed:
        have = sorted(
            (s for s in mine if s.level == HAVE and s.proofs and s.proofs[0].kind != "profile"),
            key=lambda s: -post.weights.get(s.id, 0),
        )
        if not have:
            return resume
        made = Section("Skills", "skills", (", ".join(s.name for s in have[:14]),))
        changes.append("Added a Skills section from what your projects and code show.")
        at = 1 if resume.sections and resume.sections[0].kind == "summary" else 0
        return replace(resume, sections=(*resume.sections[:at], made, *resume.sections[at:]))
    old = listed[0]
    new = _order_skills(old, post)
    on_paper = set(skill_dictionary.find_skills("\n".join(s.text() for s in listed)))
    extra = [s for s in proven if s.id not in on_paper]
    if extra:
        new = replace(
            new, lines=(*new.lines, "Also used in my projects: " + ", ".join(s.name for s in extra))
        )
        for skill in extra:
            real = next((p for p in skill.proofs if p.kind in ("code", "project", "job")), None)
            changes.append(
                f"Added {skill.name} to your skills" + (f", shown by {real.where}." if real else ".")
            )
    if new.lines[: len(old.lines)] != old.lines:
        first = [s for s in post.weights if s in on_paper]
        changes.append(f"Moved the skills this post asks for to the front: {_names(first[:5])}.")
    return resume.with_section(old, new)


# --- Projects and bullets ------------------------------------------------------------------------


def _pretty(repo_name: str) -> str:
    words = re.sub(r"[-_]+", " ", repo_name).strip()
    return words[:1].upper() + words[1:]


def _from_github(resume: Resume, repos: list[dict[str, Any]], post: _Post) -> list[Entry]:
    """My repositories that fit this post and are not on the resume yet. Needs a description of mine."""
    text = resume_text(resume).lower()
    titles = [entry.title for section in resume.of_kind("projects") for entry in section.entries]
    found = []
    for repo in repos:
        name = _pretty(repo["name"])
        on_it = repo["url"].lower() in text or any(
            fuzz.token_set_ratio(fold(name), fold(t)) >= 80 for t in titles
        )
        used = sorted(repo["proof"], key=lambda s: (-post.weights.get(s, 0), s))
        points = SKILL_WEIGHT * sum(post.weights.get(skill, 0) for skill in used)
        if on_it or not points or len(repo["description"]) < 15:
            continue
        detail = ", ".join(match.skill_name(skill) for skill in used[:5])
        found.append((points, Entry(name, detail, "", repo["url"], (repo["description"],))))
    found.sort(key=lambda pair: -pair[0])
    return [entry for _, entry in found[:MAX_ADDED_PROJECTS]]


def _order_bullets(entry: Entry, post: _Post) -> Entry:
    """Most relevant line first, unless a line points back at the one before it ("stored them in ...")."""
    if any(_POINTS_BACK.search(bullet) for bullet in entry.bullets[1:]):
        return entry
    return replace(entry, bullets=tuple(sorted(entry.bullets, key=post.score, reverse=True)))


def _order_projects(resume: Resume, post: _Post, repos: list[dict], changes: list[str]) -> Resume:
    added = _from_github(resume, repos, post)
    sections = resume.of_kind("projects")
    if not sections:
        if not added:
            return resume
        sections = [Section("Projects", "projects")]
        at = next(
            (i for i, s in enumerate(resume.sections) if s.kind in ("education", "achievements")),
            len(resume.sections),
        )
        resume = replace(resume, sections=(*resume.sections[:at], sections[0], *resume.sections[at:]))
    old = sections[0]
    entries = [_order_bullets(entry, post) for entry in (*old.entries, *added)]
    entries.sort(key=lambda entry: -post.score(entry.text()))
    for entry in added:
        changes.append(f"Added your GitHub project {entry.title}, which uses {entry.detail}.")
    if old.entries and entries[0].title != old.entries[0].title:
        why = [s for s in skill_dictionary.find_skills(entries[0].text()) if s in post.weights]
        reason = f"it shows {_names(why[:3])}" if why else "it is closest to this post"
        changes.append(f"Put {entries[0].title} first, because {reason}.")
    return resume.with_section(old, replace(old, entries=tuple(entries)))


def _summary(resume: Resume, post: _Post, mine: list[Skill], profile: dict, changes: list[str]) -> Resume:
    """Two plain facts when the resume has no summary. An existing summary is mine and stays."""
    if resume.of_kind("summary"):
        return resume
    used = [s for s in mine if s.level == HAVE and s.id in post.weights and s.proofs[0].kind != "profile"]
    if not used or not profile.get("degree"):
        return resume
    used.sort(key=lambda s: -post.weights[s.id])
    year = profile["graduation_year"]
    finished = student.stage(profile, clock.today_local()).graduated
    studies = f"graduate of {year}" if finished else f"student, graduating in {year}"
    line = f"{profile['degree']} {studies}. I have used {_names(s.id for s in used[:4])} in my own projects."
    changes.append("Added a two-sentence summary from your degree and the skills this post asks for.")
    return replace(resume, sections=(Section("Summary", "summary", (line,)), *resume.sections))


# --- Length --------------------------------------------------------------------------------------


def _shorten(resume: Resume, post: _Post, budget: int, changes: list[str]) -> Resume:
    """Leave out the least relevant lines until it should fit. Jobs and education always stay."""
    while estimated_lines(resume) > budget:
        candidates: list[tuple[int, int, str, Resume]] = []
        for section in resume.sections:
            if section.kind in ("projects", "experience"):
                for entry in section.entries:
                    if len(entry.bullets) > 2:
                        last = min(entry.bullets, key=post.score)
                        kept = tuple(b for b in entry.bullets if b is not last)
                        smaller = replace(
                            section,
                            entries=tuple(
                                replace(e, bullets=kept) if e is entry else e for e in section.entries
                            ),
                        )
                        candidates.append(
                            (
                                post.score(last),
                                1,
                                f"a line of {entry.title}",
                                resume.with_section(section, smaller),
                            )
                        )
            if section.kind == "projects" and len(section.entries) > MIN_PROJECTS:
                last_entry = min(section.entries, key=lambda e: post.score(e.text()))
                smaller = replace(section, entries=tuple(e for e in section.entries if e is not last_entry))
                candidates.append(
                    (
                        post.score(last_entry.text()),
                        0,
                        last_entry.title,
                        resume.with_section(section, smaller),
                    )
                )
            if section.kind in ("achievements", "certifications", "other") and len(section.lines) > 1:
                last_line = min(section.lines, key=post.score)
                smaller = replace(section, lines=tuple(x for x in section.lines if x is not last_line))
                candidates.append(
                    (post.score(last_line), 2, f"“{last_line[:60]}”", resume.with_section(section, smaller))
                )
        if not candidates:
            break
        _, _, what, resume = min(candidates, key=lambda c: c[:2])
        changes.append(f"Left out {what}, to keep it to one page.")
    return resume


# --- Everything together -------------------------------------------------------------------------


def resume_text(resume: Resume) -> str:
    return "\n".join([" | ".join(resume.contacts), *(section.text() for section in resume.sections)])


def coverage(resume: Resume, job: dict, mine: list[Skill]) -> tuple[tuple, tuple, tuple]:
    """(asked for and shown, asked for and mine but not shown, asked for and not mine)."""
    weights = match.wanted_skills(job)
    asked = sorted(weights, key=lambda skill: (-weights[skill], skill))
    on_paper = set(skill_dictionary.find_skills(resume_text(resume)))
    have = {s.id for s in mine if s.level == HAVE}
    shown = tuple(s for s in asked if s in on_paper)
    unshown = tuple(s for s in asked if s not in on_paper and s in have)
    return shown, unshown, tuple(s for s in asked if s not in shown and s not in unshown)


def tailor(
    master: Resume,
    job: dict,
    description: str,
    mine: list[Skill],
    repos: list[dict[str, Any]],
    profile: dict,
    budget: int = PAGE_LINES,
) -> Tailored:
    """My resume, fitted to one posting. The posting is only compared with, never copied from."""
    post = _Post(match.wanted_skills(job), _content_words(f"{job['title']}\n{description}"))
    changes: list[str] = []
    fitted = _summary(master, post, mine, profile, changes)
    fitted = _skills_section(fitted, post, mine, changes)
    for section in fitted.of_kind("experience"):
        ordered = replace(section, entries=tuple(_order_bullets(entry, post) for entry in section.entries))
        if ordered != section:
            changes.append("Put the most relevant line first under each job.")
        fitted = fitted.with_section(section, ordered)
    fitted = _order_projects(fitted, post, repos, changes)
    fitted = _shorten(fitted, post, budget, changes)
    if not changes:
        changes.append("Nothing needed to change: your resume already leads with what this post asks for.")
    return Tailored(fitted, tuple(dict.fromkeys(changes)), *coverage(fitted, job, mine))
