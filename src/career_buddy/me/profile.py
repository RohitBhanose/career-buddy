"""Writing `config/profile.yaml`, so that nobody has to open it: the setup and the Preferences page.

The file stays readable and mine. Only the lines whose value changes are rewritten, so comments and
settings that no page knows about survive.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from career_buddy import config, geo, student
from career_buddy import fields as packs
from career_buddy.me import vault
from career_buddy.storage.store import replace_file

SETUP = "setup.json"  # which step of the setup is open; the file goes when the setup is finished
COPY = "profile_backup.yaml"
FIRST_STEP, STEPS = "studies", ("studies", "education", "skills", "wishes", "claude", "jobs")
_HEADING = (
    "# About you. The setup wrote this file, and the Preferences page changes it.\n"
    "# It stays on this computer: git ignores it in the public copy.\n"
)
# The parts of a new profile that the setup does not ask for.
_DEFAULTS = {
    "name": "Student",
    "city": None,
    "country": "IN",
    "needs_visa_sponsorship_abroad": True,
    "skills_known": [],
    "skills_learning": [],
    "study_hours_per_week": 8,
    "internship_months": [5, 6, 7],
    "must_watch_companies": [],
    "defaults_to_confirm": ["name", "internship_months"],
}


def path() -> Path:
    return config.home() / "config" / "profile.yaml"


# --- What can be chosen --------------------------------------------------------------------------


def degrees() -> dict[str, dict[str, Any]]:
    return {entry["name"]: entry for entry in config.load_yaml("degrees")["degrees"]}


def fields() -> list[str]:
    """Fields to choose from. One that belongs to a single degree comes with that degree."""
    fixed = {entry.get("field") for entry in degrees().values()}
    return [name for pack in packs.packs().values() for name in pack["fields"] if name not in fixed]


def specializations(field: str | None) -> list[str]:
    return list(packs.about(packs.pack_of(field))["specializations"])


def suggested_roles(field: str | None, specialization: str | None) -> list[str]:
    pack = packs.about(packs.pack_of(field))
    return list(pack["specializations"].get(specialization) or pack["fields"].get(field) or ())


# --- Checking and saving what was chosen ---------------------------------------------------------


def studies(
    course: str | None, field: str | None, specialization: str | None, years: int, graduation: int | None
) -> dict[str, Any]:
    """The profile lines for a degree. Raises ValueError with a message for the person filling it in."""
    known = degrees().get(course or "")
    if not known:
        raise ValueError("Choose your degree.")
    field = known.get("field") or field
    if not field:
        raise ValueError("Choose your field of study.")
    if not graduation:
        raise ValueError("Choose the year you finish, or finished.")
    if not 1 <= years <= len(student.ORDINALS):
        raise ValueError(f"The course must take between 1 and {len(student.ORDINALS)} years.")
    if specialization and specialization not in specializations(field):
        raise ValueError(f"{specialization} is not a specialization of {field}.")
    said = (
        specialization if specialization != known.get("specialization") else None
    )  # the course's name says it
    parts = [course if known.get("field") else f"{course} {field}", said]
    return {
        "degree": ", ".join(part for part in parts if part),
        "course": course,
        "field": field,
        "specialization": specialization or None,
        "degree_level": known["level"],
        "course_years": int(years),
        "graduation_year": int(graduation),
        "expected_graduation": f"June {graduation}",
    }


def wishes(
    roles: Iterable[str], cities: Iterable[str], remote: bool, abroad: Iterable[str], hours: int
) -> dict[str, Any]:
    """The profile lines for the jobs wanted. `abroad`: other countries I may already work in."""
    roles, cities, abroad = list(roles), list(cities), list(abroad)
    if not roles:
        raise ValueError("Choose at least one role.")
    if unknown := [role for role in roles if not any(role in packs.roles(pack) for pack in packs.packs())]:
        raise ValueError(f"Not a known role: {', '.join(unknown)}.")
    if not cities and not remote:
        raise ValueError("Choose at least one city, or switch remote work on.")
    return {
        "preferred_roles": roles,
        "onsite_cities": cities,
        "open_to_remote": bool(remote),
        "work_authorisation": ["IN", *(code for code in abroad if code != "IN")],
        "study_hours_per_week": int(hours),
    }


def stage_words(values: Mapping[str, Any], today: date) -> str:
    """What the dates mean, said back at once, so that a wrong year is noticed."""
    me = student.stage(values, today)
    if me.graduated:
        return (
            f"You have graduated, so jobs for graduates of {values['graduation_year']} count as open to you."
        )
    until = today.year + (today.month >= student.NEW_YEAR_MONTH)
    if me.is_final:
        return f"You are in your final year, and graduate by July {until}."
    return f"You are in year {me.year} of {me.years}. In July {until} this moves up by itself."


def _line(key: str, value: Any) -> str:
    """One line of YAML, with lists as [a, b]."""
    style = None if isinstance(value, list) else False  # None would put braces around a single value
    return yaml.safe_dump({key: value}, default_flow_style=style, width=100_000, allow_unicode=True).strip()


def _write(text: str) -> None:
    temporary = path().with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    replace_file(temporary, path())


def change(values: Mapping[str, Any]) -> bool:
    """Rewrite only the lines whose value is new. Returns whether the file changed."""
    before = path().read_text(encoding="utf-8")
    current = yaml.safe_load(before) or {}
    text = before
    for key, value in values.items():
        if key not in current:
            text = f"{text.rstrip()}\n{_line(key, value)}\n"
        elif current[key] != value:
            line = _line(key, value)
            text = re.sub(
                rf"(?m)^{key}:[^\n]*(?:\n[ \t]*-[^\n]*)*$", lambda _, line=line: line, text, count=1
            )
        if key in (current.get("defaults_to_confirm") or []):  # no longer a default to confirm
            text = re.sub(rf"(?m)^[ \t]*-[ \t]+{key}[ \t]*\n", "", text)
    if text == before:
        return False
    saved = yaml.safe_load(text)  # an unusual layout by hand must never end in a broken file
    if any(saved.get(key) != value for key, value in values.items()):
        raise ValueError("config/profile.yaml has a layout this page cannot change. Please edit it by hand.")
    _write(text)
    return True


def save(values: Mapping[str, Any]) -> bool:
    """Save what the setup or the Preferences page asked for, keeping the last version in `private/`."""
    if not path().exists():
        everything = _DEFAULTS | dict(values)
        for key, value in _first_wishes(everything).items():
            everything.setdefault(key, value)
        _write(_HEADING + "\n".join(_line(key, value) for key, value in everything.items()) + "\n")
        return True
    before = path().read_text(encoding="utf-8")
    changed = change(_fitting(values, yaml.safe_load(before) or {}))
    if changed:
        vault.write_text(COPY, before)
    return changed


def _fitting(values: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    """Another field has other roles: the ones it does not have make way for its suggestions."""
    after = {**current, **values}
    if "field" not in values:
        return dict(values)
    known = packs.roles(packs.pack_of(after["field"]))
    kept = [role for role in after.get("preferred_roles") or [] if role in known]
    return {
        **values,
        "preferred_roles": kept or suggested_roles(after["field"], after.get("specialization")),
    }


def _first_wishes(values: Mapping[str, Any]) -> dict[str, Any]:
    """Until the wishes are asked for, a new profile holds the suggestions."""
    roles = suggested_roles(values.get("field"), values.get("specialization"))
    return wishes(roles, geo.MAJOR_CITIES, True, [], _DEFAULTS["study_hours_per_week"])


# --- The setup -----------------------------------------------------------------------------------


def open_step() -> str | None:
    """The setup step to show, or None when it is finished. A profile written by hand needs no setup."""
    if config.is_public_mode():
        return None
    if not path().exists():
        return FIRST_STEP
    step = (vault.read_json(SETUP) or {}).get("step")
    return step if step in STEPS else None


def go_to(step: str | None) -> None:
    """Remember the step, so that closing the window loses nothing. None: the setup is finished."""
    if step is None:
        (vault.folder() / SETUP).unlink(missing_ok=True)
    elif step not in STEPS:
        raise ValueError(f"unknown setup step {step!r}")
    else:
        vault.write_json(SETUP, (vault.read_json(SETUP) or {}) | {"step": step})


def go_again(before: Mapping[str, str]) -> None:
    """Open the finished setup from its start. `before` is kept, to see at the end what my answers changed."""
    vault.write_json(SETUP, {"step": FIRST_STEP, "before": dict(before)})


def before() -> dict[str, str] | None:
    """What `go_again` kept, or None during the first visit."""
    return (vault.read_json(SETUP) or {}).get("before")
