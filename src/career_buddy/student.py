"""Where the student is in their studies, and whether the years a post names include them.

The year is worked out from the graduation year and the length of the course, so it moves on by
itself every July and nobody has to remember to change it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

LEVELS = ("bachelors", "masters", "phd")
USUAL_YEARS = {"bachelors": 4, "masters": 2, "phd": 5}
NEW_YEAR_MONTH = 7  # Indian courses end by June, and the next year of study starts in July
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")
# Words for a year that depend on the length of the course. Numbers stand for themselves.
FINAL, PRE_FINAL = "final", "pre-final"


@dataclass(frozen=True)
class Stage:
    level: str  # bachelors, masters or phd: the degree being studied, or finished
    year: int  # year of study, counted from 1
    years: int  # length of the course
    graduated: bool = False

    @property
    def is_final(self) -> bool:
        return not self.graduated and self.year == self.years

    @property
    def name(self) -> str:
        if self.graduated:
            return "graduated"
        return "final-year" if self.is_final else f"{ORDINALS[self.year - 1]}-year"


@dataclass(frozen=True)
class YearsNamed:
    """Years of study in a post: those it is open to, and those it turns away."""

    open: frozenset[int | str] = frozenset()  # 1, 2, 3 ..., "pre-final", "final" or "any"
    closed: frozenset[int | str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.open or self.closed)


def stage(profile: Mapping[str, Any], today: date) -> Stage:
    level = profile.get("degree_level") or "bachelors"
    if level not in LEVELS:
        raise ValueError(f"degree_level must be one of {', '.join(LEVELS)}, not {level!r}")
    years = int(profile.get("course_years") or USUAL_YEARS[level])
    this_year_ends = today.year + (today.month >= NEW_YEAR_MONTH)
    left = int(profile["graduation_year"]) - this_year_ends
    if left < 0:
        return Stage(level, years, years, graduated=True)
    return Stage(level, max(1, years - left), years)


def _position(year: int | str, years: int) -> int:
    return {FINAL: years, PRE_FINAL: years - 1}.get(year, year)


def compare(named: YearsNamed, me: Stage) -> str | None:
    """`open` to me, for a `later` or an `earlier` year than mine, or None when the post does not say."""
    closed = {_position(year, me.years) for year in named.closed}
    listed = {_position(year, me.years) for year in named.open if year != "any"}
    if me.year in closed:
        only_before = bool(listed) and max(listed) < me.year
        return "earlier" if only_before or me.is_final else "later"
    if "any" in named.open or me.year in listed:
        return "open"
    if not listed:
        return None
    return "later" if max(listed) > me.year else "earlier"
