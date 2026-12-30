"""Find skills in job text using the dictionary in the `skills.yaml` of my field.

Every spelling goes into one compiled pattern, so a description is scanned once. Ambiguous names
(R, C, Go, Spark, Excel, ...) then have to pass the context rules written next to them in the YAML.

Names that are also employers (Snowflake, Databricks, MongoDB, Elastic, ...) need care: when a text
talks about the company itself ("At Snowflake", "Databricks is ..."), the bare name only counts where
it is clearly asked for as a skill ("experience with Snowflake", or inside a list).

A bare "AI" is deliberately not a skill: nearly every company now calls itself an AI company.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from career_buddy import fields

# Words that make a neighbouring short name read as a programming language.
_LIST_BEFORE = re.compile(
    r"(?:[,/(:|•+&]|\b(?i:and|or|in|with|using|of|like|e\.g\.|languages?|stack)\b:?|(?:^|\n)\s*[-*•])[ \t]*$"
)
_LIST_AFTER = re.compile(
    r"^[ \t]*(?:[,/)|+&]|(?i:and|or|programming|language|developer|engineer|code|development|backend|"
    r"services|microservices|experience|is a plus|preferred)\b)"
)
_EMPLOYER_ASKS = re.compile(
    r"(?:[,/(]|\b(?i:experience (?:with|in|on|using)|knowledge of|proficien\w+ (?:with|in)|"
    r"familiar\w* with|using|such as|e\.g\.|like|and|or)\b)[ \t]*$"
)
# "Acquired by Datadog" or "ex-Snowflake" names a company, not a skill.
_EMPLOYER_HISTORY = re.compile(
    r"(?i)\b(?:acquired by|backed by|founded by|formerly(?: at)?|ex-|companies like)[ \t]*$"
)
# Each alternative starts with fixed text, which keeps the search quick.
_LINK = re.compile(r"(?:https?://|www\.)\S+|@[\w-]+\.[\w.-]+")
_NEAR = 200  # how far a `near` word may be
_BEFORE = 40  # enough for the longest reject_before phrase, and short enough to search quickly

_NICE_WORDS = (
    r"nice[- ]to[- ]haves?|good[- ]to[- ]haves?|great[- ]to[- ]haves?|preferred(?: but not required)?|"
    r"bonus(?: points| skills| qualifications)?|pluses|a plus|desired|desirable|brownie points|extra credit"
)
_NICE_HEADING = re.compile(
    rf"(?i)^\W*(?:(?:{_NICE_WORDS})(?: qualifications| skills| experience| requirements)?(?: if[^:]*)?|"
    r"(?:it'?s |it is )?(?:a )?(?:big )?(?:plus|bonus) if[^:]*|what would (?:be (?:great|nice)|set you apart)[^:]*|"
    r"even better if[^:]*|you(?:'ll| will)? (?:get|have) bonus points[^:]*)\s*(?P<colon>:)?\s*(?P<rest>.*)$"
)
_OTHER_HEADING = re.compile(
    r"(?i)^\W*(?:requirements?|required|minimum|basic|must[- ]haves?|qualifications|responsibilities|"
    r"what (?:you|we)|who (?:you|we)|about|benefits|perks|why |our |compensation|salary|location|"
    r"how to|interview|you (?:have|will|are)|your |skills|the role|role|equal|we offer|tech stack)"
)
_NICE_INLINE = re.compile(
    r"(?i)\b(?:is|are|as|would be|will be|considered)? ?(?:a |an )?(?:big |huge |strong |definite )?plus\b(?! \d)|"
    r"nice[- ]to[- ]have|good[- ]to[- ]have|\bpreferred\b(?! (?:stack|language|locations?|method))|"
    r"\bbonus\b(?! (?:scheme|plan|structure|and|&))|\bdesirable\b|\badvantageous\b|an advantage\b|"
    r"\bnot (?:strictly )?required\b"
)
# A line without any of these cannot be optional-skill text, so the slower patterns are skipped.
_NICE_HINTS = (
    "plus", "bonus", "nice", "good", "great", "prefer", "desir", "advantag", "required", "brownie",
    "credit", "better", "apart",
)  # fmt: skip
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+|\n")


@dataclass(frozen=True)
class _Rule:
    """Extra conditions one spelling must meet."""

    cased: frozenset[str] = field(default_factory=frozenset)
    reject_before: re.Pattern | None = None
    reject_after: re.Pattern | None = None
    near: re.Pattern | None = None
    reject_near: re.Pattern | None = None
    list_only: bool = False
    employer: re.Pattern | None = None


@dataclass(frozen=True)
class _Dictionary:
    pattern: re.Pattern
    ids: dict[str, str]  # lower-case spelling -> skill id
    rules: dict[str, _Rule]  # lower-case spelling -> rule, only for ambiguous ones
    names: dict[str, str]  # lower-case id, name or alias -> id
    skills: dict[str, dict]


def _trie_pattern(words: list[str]) -> str:
    """One regex shaped like a prefix tree, much faster than a long list of alternatives."""
    tree: dict = {}
    for word in words:
        node = tree
        for char in word:
            node = node.setdefault(char, {})
        node[""] = {}

    def build(node: dict) -> str:
        branches = [
            (r"\s+" if char == " " else re.escape(char)) + build(child)
            for char, child in sorted(node.items())
            if char
        ]
        if not branches:
            return ""
        body = branches[0] if len(branches) == 1 else "(?:" + "|".join(branches) + ")"
        # A word may end here; the greedy "?" still prefers the longer spelling.
        return f"(?:{body})?" if "" in node else body

    return build(tree)


def _compile(value: str | None) -> re.Pattern | None:
    return re.compile(value) if value else None


def _make_rule(name: str, context: dict) -> _Rule:
    employer = None
    if context.get("employer"):
        escaped = re.escape(name)
        employer = re.compile(
            rf"(?i)\b(?:at|join|joining|about|why) {escaped}\b|\b{escaped}(?:['’]s)? "
            rf"(?:is (?:the|a|an|on|building|hiring)|mission|culture|platform|team|values)\b"
        )
    return _Rule(
        cased=frozenset(context.get("cased", ())),
        reject_before=_compile(context.get("reject_before")),
        reject_after=_compile(context.get("reject_after")),
        near=_compile(context.get("near")),
        reject_near=_compile(context.get("reject_near")),
        list_only=bool(context.get("list_only")),
        employer=employer,
    )


def _dictionary() -> _Dictionary:
    return _compiled(fields.path("skills"))


@cache
def _compiled(path: Path) -> _Dictionary:
    """Read once per process: this is called for every description."""
    skills = {entry["id"]: entry for entry in fields.load("skills", path.parent.name)["skills"]}
    ids: dict[str, str] = {}
    rules: dict[str, _Rule] = {}
    names: dict[str, str] = {}
    for skill_id, entry in skills.items():
        spellings = [entry["name"], *entry.get("aliases", [])]
        context = entry.get("context") or {}
        guarded = {word.lower() for word in context.get("words", [entry["name"]])}
        for spelling in spellings:
            word = " ".join(spelling.lower().split())
            if ids.get(word, skill_id) != skill_id:
                raise ValueError(f"skills.yaml: {word!r} is listed for both {ids[word]} and {skill_id}")
            ids[word] = names[word] = skill_id
            if context and word in guarded:
                rules[word] = _make_rule(entry["name"], context)
        names[skill_id] = skill_id
    pattern = re.compile(rf"(?<![a-z0-9_]){_trie_pattern(list(ids))}(?![a-z0-9_#]|\+\+)")
    return _Dictionary(pattern, ids, rules, names, skills)


def dictionary_version() -> str:
    """Changes whenever the dictionary or these matching rules change, so counts can be redone."""
    digest = hashlib.sha256()
    digest.update(json.dumps(_dictionary().skills, sort_keys=True).encode("utf-8"))
    for pattern in (_LIST_BEFORE, _LIST_AFTER, _EMPLOYER_ASKS, _EMPLOYER_HISTORY, _LINK):
        digest.update(pattern.pattern.encode("utf-8"))
    return digest.hexdigest()[:12]


def all_skills() -> dict[str, dict]:
    """Skill id -> its entry (name, category, aliases)."""
    return _dictionary().skills


def resolve(name_or_alias: str) -> str | None:
    """Skill id for an id, name or alias ("machine learning" -> "machine_learning"), else None."""
    return _dictionary().names.get(" ".join(name_or_alias.lower().split()))


def _allowed(rule: _Rule, text: str, start: int, end: int) -> bool:
    before, after = text[max(0, start - _BEFORE) : start], text[end : end + 60]
    if rule.cased and text[start:end] not in rule.cased:
        return False
    if rule.reject_before and rule.reject_before.search(before):
        return False
    if rule.reject_after and rule.reject_after.search(after):
        return False
    if rule.list_only and not (_LIST_BEFORE.search(before) or _LIST_AFTER.search(after)):
        return False
    if rule.near or rule.reject_near:
        around = text[max(0, start - _NEAR) : start] + " " + text[end : end + _NEAR]
        if rule.near and not rule.near.search(around):
            return False
        if rule.reject_near and rule.reject_near.search(around):
            return False
    if not rule.employer:
        return True
    if _EMPLOYER_HISTORY.search(before):
        return False
    if _EMPLOYER_ASKS.search(before):
        return True
    return not rule.employer.search(text)


def _blank_links(text: str) -> str:
    """Overwrite URLs and e-mail domains with spaces so that positions stay the same."""
    if not any(map(text.__contains__, ("http", "www.", "@"))):
        return text
    return _LINK.sub(lambda match: " " * len(match.group()), text)


def _matches(text: str) -> list[tuple[int, str]]:
    """(position, skill id) for every accepted mention."""
    words = _dictionary()
    text = _blank_links(text.replace("İ", "I"))  # "İ" is the one letter that grows when lower-cased
    found = []
    for match in words.pattern.finditer(text.lower()):
        spelling = match.group()
        skill_id = words.ids.get(spelling)
        if skill_id is None:  # the spelling was split over a line break or extra spaces
            spelling = " ".join(spelling.split())
            skill_id = words.ids[spelling]
        rule = words.rules.get(spelling)
        if rule is None or _allowed(rule, text, match.start(), match.end()):
            found.append((match.start(), skill_id))
    return found


def find_skills(text: str) -> list[str]:
    """Sorted unique skill ids mentioned in the text."""
    return sorted({skill_id for _, skill_id in _matches(text or "")})


def _nice_spans(text: str) -> list[tuple[int, int]]:
    """Character ranges of the text that describe optional skills."""
    spans: list[tuple[int, int]] = []
    lowered_text = text.lower()
    if not any(hint in lowered_text for hint in _NICE_HINTS):
        return spans  # most descriptions have no optional skills at all
    in_section = saw_bullet = False
    position = 0
    lines = text.split("\n")
    for number, line in enumerate(lines):
        start, end = position, position + len(line)
        position = end + 1
        stripped = line.strip()
        if not stripped:
            continue
        lowered = stripped.lower()
        hinted = any(hint in lowered for hint in _NICE_HINTS)
        bullet = stripped.startswith(("-", "*", "•"))
        heading = _NICE_HEADING.match(stripped) if hinted and len(stripped) <= 160 else None
        if heading and not bullet and (heading["colon"] or not heading["rest"] or len(stripped) <= 60):
            if heading["colon"] and heading["rest"]:  # "Nice to have: Kafka, Redis"
                spans.append((start, end))
                in_section = False
            else:
                in_section, saw_bullet = True, False
                spans.append((start, end))
            continue
        if in_section and not bullet:
            ends_section = stripped.endswith(":") or (len(stripped) <= 80 and _OTHER_HEADING.match(stripped))
            # A list item that lost its bullet sits between two bullets; it does not end the list.
            following = next((later.strip() for later in lines[number + 1 :] if later.strip()), "")
            if ends_section or (saw_bullet and not following.startswith(("-", "*", "•"))):
                in_section = False
        if in_section:
            saw_bullet = saw_bullet or bullet
            spans.append((start, end))
            continue
        if not hinted:
            continue
        offset = start
        for sentence in _SENTENCE_END.split(line):
            offset = text.find(sentence, offset)
            low = sentence.lower()
            if any(map(low.__contains__, _NICE_HINTS)) and _NICE_INLINE.search(sentence):
                spans.append((offset, offset + len(sentence)))
            offset += len(sentence)
    return spans


def split_required(description: str) -> tuple[list[str], list[str]]:
    """(required, nice to have). A skill mentioned in both places counts as required."""
    text = description or ""
    spans = _nice_spans(text)
    required, nice = set(), set()
    for position, skill_id in _matches(text):
        optional = any(start <= position < end for start, end in spans)
        (nice if optional else required).add(skill_id)
    return sorted(required), sorted(nice - required)
