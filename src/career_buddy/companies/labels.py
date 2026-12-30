"""Company labels: what a company's openings and layoffs say, with the evidence.

`decide` holds the whole rule table and needs no database. `company_label` gathers the facts.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, fields
from datetime import date, timedelta
from enum import StrEnum
from fractions import Fraction
from statistics import median

import duckdb

from career_buddy import fields as packs
from career_buddy.companies import headcount


class Label(StrEnum):
    GROWING = "Growing"
    STEADY = "Steady"
    FREEZING = "Freezing"
    SHIFTING = "Shifting"
    SHRINKING = "Shrinking"
    NOT_ENOUGH = "Not enough data yet"
    CUTS_TREND_UNKNOWN = "Cuts reported, hiring trend not known yet"


LABEL_POINTS = {
    Label.GROWING: 10,
    Label.STEADY: 6,
    Label.SHIFTING: 6,
    Label.NOT_ENOUGH: 5,
    Label.CUTS_TREND_UNKNOWN: 5,  # the trend is unknown, which the spec scores as 5
    Label.FREEZING: 2,
    Label.SHRINKING: 0,
}

MIN_HISTORY_DAYS = 28
MIN_OPENINGS_BEFORE = 10
GROWING_AT = Fraction(15, 100)
FREEZING_AT = Fraction(-30, 100)
SHRINKING_AT = Fraction(-10, 100)  # only used when there are cuts

WINDOW_DAYS = 7
MIN_FETCHES = 4  # successful fetches needed in each window, so a gap is never read as a fall
COMPARE_GAP_DAYS = 28
CUTS_WITHIN_DAYS = 90
# Days of daily fetching before both windows can hold enough fetches.
HISTORY_NEEDED_DAYS = COMPARE_GAP_DAYS + MIN_FETCHES


@dataclass(frozen=True)
class Evidence:
    """One news event about a company. The headline is untrusted text: escape before showing."""

    type: str
    date: date
    confidence: str
    headline: str | None
    source_url: str


@dataclass(frozen=True)
class Headcount:
    """The newest quarter, merged from every source. Each number keeps the page that states it."""

    period_end: date
    headcount: int | None
    net_change: int | None
    freshers_hired: int | None
    source_url: str  # the page behind `headcount`
    net_change_source_url: str | None
    freshers_hired_source_url: str | None
    conflict: bool  # two sources give different values


@dataclass(frozen=True)
class CompanyLabel:
    company_id: str
    name: str
    coverage: str
    label: Label
    reason: str
    days_of_history: int
    days_to_go: int | None  # None when no amount of waiting helps (no public job board)
    open_roles_now: int | None  # open tech roles at the latest successful fetch
    open_roles_date: date | None
    openings_now: float | None  # 7-day medians
    openings_before: float | None
    evidence: list[Evidence] = field(default_factory=list)
    headcount: Headcount | None = None
    roles_opening: list[tuple[str, int]] = field(default_factory=list)  # filled for Shifting
    teams_cut: list[str] = field(default_factory=list)  # filled for Shifting


def decide(
    openings_now: float | None,
    openings_before: float | None,
    has_cuts: bool,
    coverage: str,
    days_of_history: int,
) -> Label:
    """The label table. `openings_now` and `openings_before` are None when they cannot be measured."""
    unknown = Label.CUTS_TREND_UNKNOWN if has_cuts else Label.NOT_ENOUGH
    if coverage != "board" or days_of_history < MIN_HISTORY_DAYS:
        return unknown
    if openings_now is None or openings_before is None or openings_before < MIN_OPENINGS_BEFORE:
        return unknown
    # Fractions, because 23/20 - 1 in floating point is just under 0.15.
    change = Fraction(openings_now) / Fraction(openings_before) - 1
    if has_cuts:
        return Label.SHIFTING if change > SHRINKING_AT else Label.SHRINKING
    if change >= GROWING_AT:
        return Label.GROWING
    return Label.FREEZING if change <= FREEZING_AT else Label.STEADY


def label_points(label: Label | str | None) -> int:
    """Points for the job match score (out of 10). An unknown company scores 5."""
    return LABEL_POINTS.get(label, LABEL_POINTS[Label.NOT_ENOUGH])


@dataclass(frozen=True)
class _Facts:
    """What the slow queries return, for every company at once. Asking them per company took seconds."""

    companies: dict[str, tuple[str, str]]  # name and coverage
    openings: dict[str, dict[date, tuple[int, int]]]
    events: dict[str, list[Evidence]]
    headcounts: dict[str, Headcount]
    classified: set[str]  # boards with at least one posting sorted into a role


def _facts(connection: duckdb.DuckDBPyConnection, today: date) -> _Facts:
    companies = connection.execute("SELECT id, name, coverage FROM companies").fetchall()
    return _Facts(
        companies={company_id: (name, coverage) for company_id, name, coverage in companies},
        openings=_openings_history(connection, today),
        events=_recent_events(connection, today),
        headcounts=_headcounts(connection),
        classified=_classified(connection),
    )


def company_label(connection: duckdb.DuckDBPyConnection, company_id: str, today: date) -> CompanyLabel:
    """The label of one company. Raises KeyError when it is not on the watchlist."""
    return _label(connection, company_id, today, _facts(connection, today))


def labels_for(
    connection: duckdb.DuckDBPyConnection, company_ids: Iterable[str], today: date
) -> dict[str, CompanyLabel]:
    """Company id -> its label, reading the shared facts only once."""
    facts = _facts(connection, today)
    return {company_id: _label(connection, company_id, today, facts) for company_id in company_ids}


def _label(
    connection: duckdb.DuckDBPyConnection, company_id: str, today: date, facts: _Facts
) -> CompanyLabel:
    """Gather openings, events and headcount for one company and apply `decide`."""
    if company_id not in facts.companies:
        raise KeyError(f"unknown company {company_id}")
    name, coverage = facts.companies[company_id]

    history = facts.openings.get(company_id, {})
    days = (today - min(history)).days + 1 if history else 0
    before_end = today - timedelta(days=COMPARE_GAP_DAYS)
    now = _window_median(history, today)
    before = _window_median(history, before_end)
    evidence = facts.events.get(company_id, [])
    cuts = [e for e in evidence if e.type == "layoff" and e.confidence in ("confirmed", "reported")]
    label = decide(now, before, bool(cuts), coverage, days)

    unclassified = coverage == "board" and _not_classified(company_id, history, facts.classified)
    if unclassified:
        now = before = None
        label = decide(None, None, bool(cuts), coverage, days)

    latest = max(history) if history else None
    shifting = label == Label.SHIFTING
    return CompanyLabel(
        company_id=company_id,
        name=name,
        coverage=coverage,
        label=label,
        reason=_reason(label, coverage, days, history, now, before, cuts, today, unclassified),
        days_of_history=days,
        days_to_go=max(0, HISTORY_NEEDED_DAYS - days) if coverage == "board" else None,
        open_roles_now=None if latest is None or unclassified else history[latest][1],
        open_roles_date=latest,
        openings_now=now,
        openings_before=before,
        evidence=evidence,
        headcount=facts.headcounts.get(company_id),
        roles_opening=_roles_opening(connection, company_id, today) if shifting else [],
        teams_cut=_teams_cut(connection, company_id, today) if shifting else [],
    )


def all_labels(connection: duckdb.DuckDBPyConnection, today: date) -> list[CompanyLabel]:
    """A label, or a clear reason for not having one, for every active watchlist company."""
    ids = connection.execute("SELECT id FROM companies WHERE active ORDER BY lower(name), id").fetchall()
    return list(labels_for(connection, [company_id for (company_id,) in ids], today).values())


def _openings_history(
    connection: duckdb.DuckDBPyConnection, today: date
) -> dict[str, dict[date, tuple[int, int]]]:
    """Company id -> (all open roles, open tech roles) for each successful fetch up to today."""
    rows = connection.execute(
        "SELECT company_id, date, open_total, open_tech FROM daily_openings WHERE date <= ?", [today]
    ).fetchall()
    found: dict[str, dict[date, tuple[int, int]]] = {}
    for company_id, day, total, tech in rows:
        found.setdefault(company_id, {})[day] = (total, tech)
    return found


def _window_median(history: dict[date, tuple[int, int]], end: date) -> float | None:
    """Median open tech roles over the 7 days ending on `end`, or None if too few fetches."""
    first = end - timedelta(days=WINDOW_DAYS - 1)
    values = [tech for day, (_, tech) in history.items() if first <= day <= end]
    return float(median(values)) if len(values) >= MIN_FETCHES else None


def _classified(connection: duckdb.DuckDBPyConnection) -> set[str]:
    rows = connection.execute("SELECT DISTINCT j.feed_id FROM job_labels l JOIN jobs j USING (job_id)")
    return {feed_id for (feed_id,) in rows.fetchall()}


def _not_classified(company_id: str, history: dict[date, tuple[int, int]], classified: set[str]) -> bool:
    """True when the board lists jobs but none has a role yet, so "0 tech roles" would be false."""
    return any(total for total, _ in history.values()) and company_id not in classified


def _recent_events(connection: duckdb.DuckDBPyConnection, today: date) -> dict[str, list[Evidence]]:
    """Company id -> its events of the last 90 days, newest first."""
    rows = connection.execute(
        "SELECT company_id, type, date, confidence, headline, source_url FROM company_events "
        "WHERE company_id IS NOT NULL AND date BETWEEN ? AND ? ORDER BY date DESC, event_id",
        [today - timedelta(days=CUTS_WITHIN_DAYS), today],
    ).fetchall()
    found: dict[str, list[Evidence]] = {}
    for company_id, *event in rows:
        found.setdefault(company_id, []).append(Evidence(*event))
    return found


def _headcounts(connection: duckdb.DuckDBPyConnection) -> dict[str, Headcount]:
    return {
        row["company_id"]: Headcount(**{item.name: row[item.name] for item in fields(Headcount)})
        for row in headcount.latest(connection)
    }


def _roles_opening(
    connection: duckdb.DuckDBPyConnection, company_id: str, today: date
) -> list[tuple[str, int]]:
    """Tech roles of postings that appeared in the last 28 days and are still open."""
    return connection.execute(
        "SELECT role, count(*) AS n FROM open_jobs WHERE feed_id = ? AND first_seen::DATE > ? "
        "AND role IS NOT NULL AND role <> 'not_tech' GROUP BY role ORDER BY n DESC, role",
        [company_id, today - timedelta(days=COMPARE_GAP_DAYS)],
    ).fetchall()


def _teams_cut(connection: duckdb.DuckDBPyConnection, company_id: str, today: date) -> list[str]:
    rows = connection.execute(
        "SELECT DISTINCT team FROM company_events WHERE company_id = ? AND type = 'layoff' "
        "AND confidence IN ('confirmed', 'reported') AND date BETWEEN ? AND ? "
        "AND team IS NOT NULL AND team <> '' ORDER BY team",
        [company_id, today - timedelta(days=CUTS_WITHIN_DAYS), today],
    ).fetchall()
    return [team for (team,) in rows]


def _reason(
    label: Label,
    coverage: str,
    days: int,
    history: dict[date, tuple[int, int]],
    now: float | None,
    before: float | None,
    cuts: list[Evidence],
    today: date,
    unclassified: bool,
) -> str:
    """Plain English, built only from numbers and dates (no untrusted text)."""
    if cuts:
        news = (
            f"Confirmed or reported layoff dated {cuts[0].date.isoformat()} (last {CUTS_WITHIN_DAYS} days)."
        )
    else:
        news = f"No confirmed or reported layoff found in the last {CUTS_WITHIN_DAYS} days."
    if coverage != "board":
        return f"No public job board found, so openings cannot be counted. {news}"
    if unclassified:
        return f"Postings are stored but not classified into roles yet. {news}"
    if not history:
        return f"No successful fetch of the job board yet. {news}"
    if days < MIN_HISTORY_DAYS or before is None or now is None:
        return f"{_missing(days, history, now, today)} {news}"
    if before < MIN_OPENINGS_BEFORE:
        return (
            f"Only {before:g} {packs.word()} roles were open at the start; "
            f"at least {MIN_OPENINGS_BEFORE} are needed for a trend. {news}"
        )
    change = 100 * (now - before) / before
    return (
        f"{label}: median open {packs.word()} roles went from {before:g} to {now:g} ({change:+.1f}%) "
        f"between the week ending {today - timedelta(days=COMPARE_GAP_DAYS)} and the week ending {today}. {news}"
    )


def _missing(days: int, history: dict[date, tuple[int, int]], now: float | None, today: date) -> str:
    """Say which part of the history is missing."""
    if days < HISTORY_NEEDED_DAYS:
        return (
            f"{days} days of history; the comparison needs {HISTORY_NEEDED_DAYS} "
            f"({HISTORY_NEEDED_DAYS - days} to go). Latest successful fetch: {max(history)}."
        )
    which = (
        "the last 7 days" if now is None else f"the week ending {today - timedelta(days=COMPARE_GAP_DAYS)}"
    )
    return f"Fewer than {MIN_FETCHES} successful fetches in {which}, so there is a gap, not a fall."
