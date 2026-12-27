"""Decide which role family a job belongs to, using the rules in `config/roles.yaml`.

The title decides. The department and description are only used when the title says too little,
for example "Engineer" or "Business Analyst".
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import cache

from career_buddy import config
from career_buddy.models import ROLES


@cache
def _rules() -> dict:
    """Read once per process: this is called for every job."""
    raw = config.load_yaml("roles")

    def compiled(pattern: str) -> re.Pattern:
        return re.compile(pattern, re.IGNORECASE)

    rules = []
    for rule in raw["title"]:
        unless = compiled(rule["unless"]) if "unless" in rule else None
        rules.append((rule["role"], rule["why"], compiled(rule["match"]), unless))
    mentions = {role: compiled(pattern) for role, pattern in raw["mentions"].items()}
    headline = {role: compiled(pattern) for role, pattern in raw["headline_mentions"].items()}
    unknown = ({role for role, *_ in rules} | set(mentions) | set(headline)) - set(ROLES)
    if unknown:
        raise ValueError(f"roles.yaml uses unknown roles: {sorted(unknown)}")
    words = {key: compiled(value) for key, value in raw.items() if isinstance(value, str)}
    return {"rules": rules, "mentions": mentions, "headline": headline, "words": words, "raw": raw}


def rules_version() -> str:
    """Changes whenever roles.yaml changes, so stored counts can be redone."""
    return hashlib.sha256(json.dumps(_rules()["raw"], sort_keys=True).encode("utf-8")).hexdigest()[:12]


def classify_role(title: str, description: str = "", department: str | None = None) -> tuple[str, str]:
    """(role from `models.ROLES`, short reason)."""
    rules = _rules()
    words = rules["words"]
    title = " ".join((title or "").split())
    department, description = department or "", description or ""
    analyst = words["business_analyst"].search(title)
    for role, why, match, unless in rules["rules"]:
        found = match.search(title)
        if found and not (unless and unless.search(title)):
            return role, f"title says '{found.group().strip().lower()}': {why}"

    if analyst:
        hits = {hit.group().lower() for hit in words["data_analysis_words"].finditer(description)}
        if len(hits) >= 2:
            return "data_analyst", f"analyst title and the description asks for {', '.join(sorted(hits)[:3])}"
        return "not_tech", "analyst title with no data work in the description"
    if words["generic_engineer"].search(title):
        if words["non_software_words"].search(f"{title} {department} {description[:2000]}"):
            return "not_tech", "engineering title, but the post describes non-software work"
        if words["software_words"].search(description):
            return "software", "general engineering title and the description describes programming"
        if words["software_department"].search(department):
            return "software", f"general engineering title in the {department.lower()} department"
        return "other_tech", "engineering title with no sign of which kind"
    return "not_tech", "title names no technical role"


def find_roles(text: str) -> set[str]:
    """Roles named anywhere in free text, such as a Hacker News hiring post."""
    rules, text = _rules(), text or ""
    found = {role for role, pattern in rules["mentions"].items() if pattern.search(text)}
    first_line = text.split("\n", 1)[0]
    if "|" in first_line:
        found |= {role for role, pattern in rules["headline"].items() if pattern.search(first_line)}
    return found
