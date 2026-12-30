"""Optional: ask Claude for tighter wording of my own bullets, and refuse anything it makes up.

This runs only when I press the button for one job. Claude gets the posting and my summary and
bullets, never my name, contact details or files, and it gets no tools. Each answer is checked against
the bullet it rewrites: a new number, skill, name or boast means the suggestion is thrown away.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, replace
from typing import Any

from career_buddy import config
from career_buddy.classify import skills as skill_dictionary
from career_buddy.llm import LLM
from career_buddy.me.resume import Resume
from career_buddy.text import fold

MAX_POST_CHARS = 5000
INSTRUCTIONS = (
    "You edit bullet points on a student's resume for one job posting. You get JSON with `lines` (each has "
    "an id, the text, and the project it belongs to) and `posting`. Rewrite a line only when you can make "
    "it clearer or put the part that matters for this posting first. Keep every fact exactly as it is. "
    "Never add a number, tool, skill, result, employer, title or claim that the line does not already "
    "contain, even if the posting asks for it. Start with a plain past-tense verb, stay under 30 words, "
    "and do not use words such as expert, extensive, spearheaded or passionate. Leave out lines that are "
    "already good."
)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["lines"],
    "additionalProperties": False,
}
# Words that claim more than the original line did.
_BOASTS = frozenset(
    [
        "led",
        "lead",
        "leading",
        "managed",
        "managing",
        "headed",
        "directed",
        "owned",
        "architected",
        "spearheaded",
        "pioneered",
        "mentored",
        "supervised",
        "expert",
        "expertise",
        "extensive",
        "advanced",
        "proficient",
        "passionate",
        "significantly",
        "dramatically",
        "successfully",
        "seamless",
        "seamlessly",
        "robust",
        "scalable",
        "production",
        "enterprise",
        "award",
        "winning",
        "improved",
        "increased",
        "reduced",
        "saved",
        "boosted",
        "optimized",
        "optimised",
        "accelerated",
        "doubled",
        "tripled",
    ]
)
_NUMBER = re.compile(r"\d[\d,.]*")
_NAME = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][\w+#.-]*")


@dataclass(frozen=True)
class Suggestion:
    before: str
    after: str


@dataclass(frozen=True)
class Result:
    resume: Resume
    used: tuple[Suggestion, ...]
    refused: int  # suggestions thrown away by the checks


def helper() -> LLM | None:
    """The AI to ask: the one in settings.yaml, or the Claude program on this computer.

    Pressing the button is the permission, so this works even when the setting is `none`. The setting
    itself stays as it is. These calls count towards the same daily cap as the pipeline's.
    """
    options = dict(config.settings()["llm"])
    if options["provider"] == "none":
        if not shutil.which("claude"):
            return None
        options["provider"] = "claude_cli"
    return LLM(options)


def _numbers(text: str) -> set[str]:
    return {found.strip(".,") for found in _NUMBER.findall(text)}


def is_faithful(before: str, after: str, around: str = "") -> bool:
    """True when `after` says nothing that `before` (or the heading it sits under) does not say."""
    source = f"{around}\n{before}"
    if not 15 <= len(after) <= 1.4 * len(before) + 40 or "\n" in after or "http" in after.lower():
        return False
    if not _numbers(after) <= _numbers(before):
        return False
    if not set(skill_dictionary.find_skills(f"- {after}")) <= set(
        skill_dictionary.find_skills(f"- {source}")
    ):
        return False
    known, new = set(re.findall(r"[a-z]+", fold(source))), set(re.findall(r"[a-z]+", fold(after)))
    if (new - known) & _BOASTS:
        return False
    return all(fold(name).strip(".") in fold(source) for name in _NAME.findall(after))


def improve(resume: Resume, title: str, posting: str, llm: LLM) -> Result | None:
    """The resume with accepted suggestions in place, or None when no answer came back."""
    lines, places = [], {}
    for s, section in enumerate(resume.sections):
        if section.kind == "summary":
            for n, line in enumerate(section.lines):
                places[f"s{s}.{n}"] = (s, None, n, line, "")
        if section.kind in ("experience", "projects"):
            for e, entry in enumerate(section.entries):
                for n, bullet in enumerate(entry.bullets):
                    places[f"s{s}.{e}.{n}"] = (s, e, n, bullet, f"{entry.title}, {entry.detail}")
    for key, (_, _, _, text, around) in places.items():
        lines.append({"id": key, "text": text, "project": around})
    if not lines:
        return Result(resume, (), 0)
    question = json.dumps(
        {"lines": lines, "posting": f"{title}\n{posting[:MAX_POST_CHARS]}"}, ensure_ascii=False
    )
    answer = llm.ask(INSTRUCTIONS, question, SCHEMA)
    if answer is None:
        return None
    used, refused = [], 0
    sections = list(resume.sections)
    for item in answer["lines"]:
        place = places.get(item.get("id"))
        after = " ".join(str(item.get("text", "")).split())
        if not place or after == place[3]:
            continue
        s, e, n, before, around = place
        if not is_faithful(before, after, around):
            refused += 1
            continue
        section = sections[s]
        if e is None:
            sections[s] = replace(section, lines=(*section.lines[:n], after, *section.lines[n + 1 :]))
        else:
            entry = section.entries[e]
            entry = replace(entry, bullets=(*entry.bullets[:n], after, *entry.bullets[n + 1 :]))
            sections[s] = replace(section, entries=(*section.entries[:e], entry, *section.entries[e + 1 :]))
        used.append(Suggestion(before, after))
    return Result(replace(resume, sections=tuple(sections)), tuple(used), refused)
