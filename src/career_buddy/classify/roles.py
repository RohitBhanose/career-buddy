"""Decide which role family a job belongs to, using the `roles.yaml` of my field.

The title decides. The department and description are only used when the title says too little,
for example "Engineer" or "Business Analyst".
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from functools import cache
from pathlib import Path

from career_buddy import fields

NAMED_IN_DESCRIPTION = 3  # different words of one role that a description must have
SHORTEST_TEXT = 200  # characters; less than this is only the headings of a form


def _rules() -> dict:
    return _compiled(fields.path("roles"))


@cache
def _compiled(path: Path) -> dict:
    """Read once per process: this is called for every job."""
    pack = path.parent.name
    raw = fields.load("roles", pack)

    def compiled(pattern: str) -> re.Pattern:
        return re.compile(pattern, re.IGNORECASE)

    rules = []
    for rule in raw["title"]:
        unless = compiled(rule["unless"]) if "unless" in rule else None
        rules.append((rule["role"], rule["why"], compiled(rule["match"]), unless, rule.get("general", False)))
    mentions = {role: compiled(pattern) for role, pattern in raw.get("mentions", {}).items()}
    headline = {role: compiled(pattern) for role, pattern in raw.get("headline_mentions", {}).items()}
    unknown = ({role for role, *_ in rules} | set(mentions) | set(headline) | {raw.get("no_role", fields.OUTSIDE)}) - {
        *fields.roles(pack), fields.OUTSIDE
    }  # fmt: skip
    if unknown:
        raise ValueError(f"{path} uses unknown roles: {sorted(unknown)}")
    words = {
        key: compiled(value) for key, value in raw.items() if isinstance(value, str) and key != "no_role"
    }
    described = {role: compiled(p) for role, p in raw.get("described", {}).items()}
    if odd := set(described) - set(fields.roles(pack)):
        raise ValueError(f"{path} describes unknown roles: {sorted(odd)}")
    return {
        "rules": rules, "mentions": mentions, "headline": headline, "words": words, "described": described,
        "raw": raw,
    }  # fmt: skip


def rules_version() -> str:
    """Changes whenever roles.yaml changes, so stored counts can be redone."""
    text = json.dumps(_rules()["raw"], sort_keys=True)
    if own := fields.own_companies():  # they change what a general title means
        text += json.dumps(sorted(own))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def classify_role(
    title: str, description: str = "", department: str | None = None, company_id: str | None = None
) -> tuple[str, str]:
    """(role of my field or `fields.OUTSIDE`, short reason)."""
    rules = _rules()
    words = rules["words"]
    title = " ".join((title or "").split())
    department, description = department or "", description or ""
    own = company_id in fields.own_companies()  # everything such a company posts belongs to my field
    for role, why, match, unless, general in rules["rules"]:
        found = match.search(title)
        if found and not (unless and unless.search(title)):
            if general and not (own or _speaks_of_field(words["field_words"], title, description)):
                return fields.OUTSIDE, "a general title, and the description does not speak of this field"
            return role, f"title says '{found.group().strip().lower()}': {why}"

    if "generic_engineer" not in words:
        if words["vague"].search(title):
            role, why = _by_description(rules["described"], description)
            # "EXECUTIVE" above an empty form, which one employer posts by the hundred, helps nobody.
            says_something = len(description) >= SHORTEST_TEXT
            if role == fields.OUTSIDE and own and says_something and "no_role" in rules["raw"]:
                return rules["raw"]["no_role"], "neither the title nor the post says which work it is"
            return role, why
        return fields.OUTSIDE, "title names no role of this field"
    # Computing has two kinds of titles that say nothing on their own, each with its own words.
    if words["business_analyst"].search(title):
        hits = {hit.group().lower() for hit in words["data_analysis_words"].finditer(description)}
        if len(hits) >= 2:
            return "data_analyst", f"analyst title and the description asks for {', '.join(sorted(hits)[:3])}"
        return fields.OUTSIDE, "analyst title with no data work in the description"
    if words["generic_engineer"].search(title):
        if words["non_software_words"].search(f"{title} {department} {description[:2000]}"):
            return fields.OUTSIDE, "engineering title, but the post describes non-software work"
        if words["software_words"].search(description):
            return "software", "general engineering title and the description describes programming"
        if words["software_department"].search(department):
            return "software", f"general engineering title in the {department.lower()} department"
        return "other_tech", "engineering title with no sign of which kind"
    return fields.OUTSIDE, "title names no technical role"


def _speaks_of_field(pattern: re.Pattern[str], title: str, description: str) -> bool:
    """Whether a post with a title such as "Marketing Intern" belongs to my field at all."""
    return len({hit.group().lower() for hit in pattern.finditer(f"{title}\n{description}")}) >= 2


def _by_description(described: Mapping[str, re.Pattern[str]], description: str) -> tuple[str, str]:
    """The role whose words turn up most. One or two can come from a paragraph about the company."""
    hits = {role: {hit.group().lower() for hit in p.finditer(description)} for role, p in described.items()}
    role = max(hits, key=lambda name: len(hits[name]))  # the first of equals, which is the order in the file
    if len(hits[role]) < NAMED_IN_DESCRIPTION:
        return fields.OUTSIDE, "the title is vague and the description names no role of this field"
    return role, f"vague title, and the description speaks of {', '.join(sorted(hits[role])[:3])}"


def find_roles(text: str) -> set[str]:
    """Roles named anywhere in free text, such as a Hacker News hiring post."""
    rules, text = _rules(), text or ""
    found = {role for role, pattern in rules["mentions"].items() if pattern.search(text)}
    first_line = text.split("\n", 1)[0]
    if "|" in first_line:
        found |= {role for role, pattern in rules["headline"].items() if pattern.search(first_line)}
    return found
