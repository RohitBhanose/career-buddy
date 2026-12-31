"""Internship programmes that students apply to directly, from the hand-kept `config/internships.yaml`."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from career_buddy import config, fields

OLD_AFTER = timedelta(days=180)  # fees and dates change from year to year


def programmes(today: date, pack: str | None = None) -> list[dict[str, Any]]:
    """Those for students of my field that still take applications, the next last date first."""
    found = [
        entry
        for entry in _listed("programmes", pack)
        if not entry.get("last_date") or entry["last_date"] >= today
    ]
    return sorted(found, key=lambda entry: entry.get("last_date") or date.max)


def portals(pack: str | None = None) -> list[dict[str, Any]]:
    """Official sites to search by hand."""
    return _listed("portals", pack)


def is_old(entry: dict[str, Any], today: date) -> bool:
    """Read so long ago that the page may say something else by now."""
    return today - entry["checked_at"] > OLD_AFTER


def _listed(part: str, pack: str | None) -> list[dict[str, Any]]:
    pack = pack or fields.active()
    return [entry for entry in config.load_yaml("internships")[part] if pack in entry["fields"]]
