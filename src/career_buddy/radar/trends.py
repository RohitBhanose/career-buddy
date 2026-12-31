"""Which roles and skills are rising or fading, as shares of postings (never raw counts).

Each source gets its own panel; numbers from different sources are never merged.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Any

import duckdb

from career_buddy import config, fields
from career_buddy.radar.stats import benjamini_hochberg, two_proportion_p
from career_buddy.sources import hiring_lab

HACKERNEWS = "hackernews"
COMPANY_BOARDS = "company_boards"

RISING, FADING, STEADY, TOO_LITTLE = "Rising", "Fading", "Steady", "Too little data"

MIN_MENTIONS = 30  # in the two compared periods together
MAX_CORRECTED_P = 0.10
MIN_CHANGE = Fraction(20, 100)  # relative change in share
WINDOW_MONTHS = 3

BOARD_PERIOD_DAYS = 28
BOARD_GOOD_DAYS = 23  # 80% of 28 days, rounded up
BOARD_HISTORY_DAYS = BOARD_PERIOD_DAYS + BOARD_GOOD_DAYS

# Sources whose rows are private, or hand-picked for students, so they say nothing about the market.
NOT_MARKET_SOURCES = ("student_list", "himalayas", "adzuna", "email", "hackernews_jobs", "manual")


@dataclass(frozen=True)
class Trend:
    """One role or skill in one source, with the counts behind the call."""

    source: str
    entity_type: str
    entity: str
    call: str
    mentions: int  # latest period
    posts: int
    mentions_before: int  # the period that decides the call
    posts_before: int
    mentions_previous: int | None  # the three months just before; extra information only
    posts_previous: int | None
    p_value: float | None
    p_corrected: float | None
    period: str
    compared_with: str
    note: str = ""

    @property
    def share(self) -> float | None:
        return _share(self.mentions, self.posts)

    @property
    def share_before(self) -> float | None:
        return _share(self.mentions_before, self.posts_before)

    @property
    def share_previous(self) -> float | None:
        return _share(self.mentions_previous, self.posts_previous)

    @property
    def change(self) -> float | None:
        """Relative change of the share; None when it was zero before."""
        return _relative(self.share, self.share_before)

    @property
    def change_vs_previous(self) -> float | None:
        return _relative(self.share, self.share_previous)


@dataclass(frozen=True)
class BoardRadar:
    status: str  # "ok" or "Not enough data yet"
    message: str
    days_missing: int
    companies: int
    trends: list[Trend]


@dataclass(frozen=True)
class Openness:
    """How many current open postings of one role a fresher could apply to."""

    role: str
    open_postings: int
    eligible_now: int
    eligible_later: int
    unclear: int
    not_eligible: int

    @property
    def share(self) -> float:
        return (self.eligible_now + self.eligible_later) / self.open_postings

    @property
    def unclear_share(self) -> float:
        return self.unclear / self.open_postings


@dataclass(frozen=True)
class SeriesSummary:
    source: str
    country: str
    series: str
    unit: str | None
    latest_date: date
    latest: float
    year_ago_date: date | None
    year_ago: float | None
    bias: str

    @property
    def change(self) -> float | None:
        """Difference in the series' own unit."""
        return None if self.year_ago is None else self.latest - self.year_ago


def add_months(month: date, count: int) -> date:
    """First day of the month `count` months after `month`."""
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def last_complete_month(today: date) -> date:
    return add_months(today, -1)


def months_ending(month: date) -> list[date]:
    """The three months that end with `month`."""
    return [add_months(month, offset) for offset in range(1 - WINDOW_MONTHS, 1)]


def mention_rows(connection_or_rows: Any, source: str, entity_type: str) -> list[dict[str, Any]]:
    """Rows of the `mentions` table for one source and entity type."""
    if isinstance(connection_or_rows, duckdb.DuckDBPyConnection):
        cursor = connection_or_rows.execute(
            "SELECT month, source, entity_type, entity, posts_with_mention, total_posts FROM mentions "
            "WHERE source = ? AND entity_type = ? ORDER BY month, entity",
            [source, entity_type],
        )
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    return [r for r in connection_or_rows if r["source"] == source and r["entity_type"] == entity_type]


class Monthly:
    """Mention counts by month. An entity with no row in a month we have was mentioned 0 times."""

    def __init__(self, rows: Iterable[dict[str, Any]]):
        self.totals: dict[date, int] = {}
        self.mentions: dict[tuple[str, date], int] = {}
        for row in rows:
            month = row["month"].replace(day=1)
            self.totals[month] = max(row["total_posts"], self.totals.get(month, 0))
            self.mentions[row["entity"], month] = row["posts_with_mention"]

    def has(self, months: list[date]) -> bool:
        return all(self.totals.get(month) for month in months)

    def count(self, entity: str, months: list[date]) -> int:
        return sum(self.mentions.get((entity, month), 0) for month in months)

    def posts(self, months: list[date]) -> int:
        return sum(self.totals.get(month, 0) for month in months)

    def entities(self, months: list[date]) -> list[str]:
        wanted = set(months)
        return sorted({entity for entity, month in self.mentions if month in wanted})


def hackernews_trends(connection_or_rows: Any, as_of_month: date, entity_type: str) -> list[Trend]:
    """Compare the 3 months ending `as_of_month` (the last complete month to use) with a year earlier.

    The year-earlier comparison decides the call; the 3 months just before are shown as well.
    Months after `as_of_month` are ignored.
    """
    data = Monthly(mention_rows(connection_or_rows, HACKERNEWS, entity_type))
    end = as_of_month.replace(day=1)
    recent = months_ending(end)
    year_ago = months_ending(add_months(end, -12))
    previous = months_ending(add_months(end, -3))
    missing = [month.strftime("%Y-%m") for month in recent + year_ago if not data.totals.get(month)]

    counts = {
        entity: (
            data.count(entity, recent),
            data.count(entity, year_ago),
            data.count(entity, previous) if data.has(previous) else None,
        )
        for entity in data.entities(recent + year_ago)
    }
    return _judge(
        HACKERNEWS,
        entity_type,
        counts,
        (data.posts(recent), data.posts(year_ago), data.posts(previous) if data.has(previous) else None),
        (_span(recent), _span(year_ago)),
        note=f"No data for {', '.join(missing)}." if missing else "",
    )


def board_trends(connection: duckdb.DuckDBPyConnection, today: date, entity_type: str) -> BoardRadar:
    """The same rules on new postings from company boards, over two 28-day periods."""
    first = connection.execute(
        "SELECT min(date) FROM job_snapshots WHERE fetch_ok AND date <= ?", [today]
    ).fetchone()[0]
    history = (today - first).days + 1 if first else 0
    missing = max(0, BOARD_HISTORY_DAYS - history)
    if missing:
        message = (
            f"Not enough data yet: two 28-day periods need {BOARD_HISTORY_DAYS} days of daily history; "
            f"there are {history}, so at least {missing} more are needed."
        )
        return BoardRadar("Not enough data yet", message, missing, 0, [])

    latest = (today - timedelta(days=BOARD_PERIOD_DAYS - 1), today)
    before = (latest[0] - timedelta(days=BOARD_PERIOD_DAYS), latest[0] - timedelta(days=1))
    companies = good_companies(connection, [latest, before])
    now_counts, now_total = board_counts(connection, companies, latest, entity_type)
    old_counts, old_total = board_counts(connection, companies, before, entity_type)
    if not now_total or not old_total:
        message = (
            f"Not enough data yet: no new {fields.word()} postings in one period from companies fetched successfully "
            "on at least 80% of days in both."
        )
        return BoardRadar("Not enough data yet", message, 0, len(companies), [])

    counts = {
        entity: (now_counts.get(entity, 0), old_counts.get(entity, 0), None)
        for entity in sorted(now_counts.keys() | old_counts.keys())
    }
    periods = (f"{latest[0]} to {latest[1]}", f"{before[0]} to {before[1]}")
    trends = _judge(COMPANY_BOARDS, entity_type, counts, (now_total, old_total, None), periods)
    message = (
        f"New {fields.word()} postings from {len(companies)} companies: {periods[0]} against {periods[1]}."
    )
    return BoardRadar("ok", message, 0, len(companies), trends)


def good_companies(connection: duckdb.DuckDBPyConnection, periods: list[tuple[date, date]]) -> list[str]:
    """Board companies fetched successfully on at least 80% of days in every period."""
    good: set[str] | None = None
    for start, end in periods:
        rows = connection.execute(
            "SELECT s.company_id FROM job_snapshots s JOIN companies c ON c.id = s.company_id "
            "WHERE s.fetch_ok AND c.coverage = 'board' AND s.date BETWEEN ? AND ? "
            "GROUP BY s.company_id HAVING count(DISTINCT s.date) >= ?",
            [start, end, BOARD_GOOD_DAYS],
        ).fetchall()
        found = {company for (company,) in rows}
        good = found if good is None else good & found
    return sorted(good or [])


def board_counts(
    connection: duckdb.DuckDBPyConnection, companies: list[str], period: tuple[date, date], entity_type: str
) -> tuple[dict[str, int], int]:
    """(postings per role or skill, all tech postings) first seen in the period.

    Counting new postings keeps the two periods separate. Postings already open at a company's first
    fetch are left out, because nobody knows when they appeared.
    """
    if entity_type not in ("role", "skill"):
        raise ValueError(f"unknown entity type {entity_type!r}")
    rows = connection.execute(
        """
        WITH tracked_from AS (
            SELECT company_id, min(date) AS first_day FROM job_snapshots WHERE fetch_ok GROUP BY company_id
        )
        SELECT l.role, l.skills
        FROM jobs j
        JOIN job_labels l ON l.job_id = j.job_id AND l.content_hash = j.content_hash
        JOIN tracked_from t ON t.company_id = j.feed_id
        WHERE list_contains(?, j.feed_id) AND j.first_seen::DATE BETWEEN ? AND ?
          AND j.first_seen::DATE > t.first_day AND l.role <> 'not_tech'
          AND j.job_id NOT IN (SELECT job_id FROM job_duplicates)
        """,
        [companies, period[0], period[1]],
    ).fetchall()
    counts: dict[str, int] = {}
    for role, skills in rows:
        for entity in [role] if entity_type == "role" else set(skills or []):
            counts[entity] = counts.get(entity, 0) + 1
    return counts, len(rows)


def fresher_openness(connection: duckdb.DuckDBPyConnection) -> list[Openness]:
    """Per tech role, the share of open company-board postings a fresher can apply to, now or later.

    Says nothing about how many people apply: no source publishes that.
    """
    rows = connection.execute(
        """
        SELECT role, count(*),
               count(*) FILTER (eligibility = 'eligible_now'),
               count(*) FILTER (eligibility = 'eligible_later'),
               count(*) FILTER (eligibility = 'unclear'),
               count(*) FILTER (eligibility = 'not_eligible')
        FROM open_jobs
        WHERE role IS NOT NULL AND role <> 'not_tech' AND NOT list_contains(?, source)
          AND NOT (? AND coalesce(private_only, false))
        GROUP BY role
        """,
        [list(NOT_MARKET_SOURCES), config.is_public_mode()],
    ).fetchall()
    return sorted((Openness(*row) for row in rows), key=lambda o: (-o.share, -o.open_postings, o.role))


def market_series_summary(connection: duckdb.DuckDBPyConnection) -> list[SeriesSummary]:
    """Latest value of every published series and the value a year earlier (within a month of it)."""
    rows = connection.execute(
        """
        WITH latest AS (
            SELECT source, country, series, max(date) AS day, arg_max(value, date) AS value,
                   arg_max(unit, date) AS unit
            FROM market_series GROUP BY source, country, series
        )
        SELECT l.source, l.country, l.series, l.unit, l.day, l.value, max(m.date), arg_max(m.value, m.date)
        FROM latest l
        LEFT JOIN market_series m
          ON  m.source = l.source AND m.country = l.country AND m.series = l.series
          AND m.date <= l.day - INTERVAL 1 YEAR
          AND m.date >= l.day - INTERVAL 1 YEAR - INTERVAL 31 DAY
        GROUP BY ALL
        ORDER BY l.source, l.country, l.series
        """
    ).fetchall()
    return [SeriesSummary(*row, bias=_bias(row[0])) for row in rows]


def _bias(source: str) -> str:
    return hiring_lab.BIAS_NOTE if source.startswith("indeed") else "Bias of this source is not documented."


def _share(mentions: int | None, posts: int | None) -> float | None:
    return mentions / posts if posts and mentions is not None else None


def _relative(now: float | None, before: float | None) -> float | None:
    return now / before - 1 if now is not None and before else None


def _span(months: list[date]) -> str:
    return f"{months[0]:%Y-%m} to {months[-1]:%Y-%m}"


def _judge(
    source: str,
    entity_type: str,
    counts: dict[str, tuple[int, int, int | None]],
    totals: tuple[int, int, int | None],
    periods: tuple[str, str],
    note: str = "",
) -> list[Trend]:
    """Test every entity with enough mentions, correct for the number of tests, then make the calls.

    The 30-mention filter uses both periods together: it must not depend on which way the share
    moved, or the correction for many tests would be biased towards finding changes.
    A `note` means data is missing, so nothing is tested.
    """
    posts, posts_before, posts_previous = totals
    tested = [
        entity
        for entity, (now, before, _) in counts.items()
        if posts and posts_before and not note and now + before >= MIN_MENTIONS
    ]
    raw = [two_proportion_p(counts[e][0], posts, counts[e][1], posts_before) for e in tested]
    p_values = dict(zip(tested, zip(raw, benjamini_hochberg(raw), strict=True), strict=True))

    trends = []
    for entity, (now, before, previous) in counts.items():
        p_value, p_corrected = p_values.get(entity, (None, None))
        call = TOO_LITTLE
        if p_corrected is not None:
            call = _call(now, posts, before, posts_before, p_corrected)
        trends.append(
            Trend(
                source,
                entity_type,
                entity,
                call,
                now,
                posts,
                before,
                posts_before,
                previous,
                posts_previous,
                p_value,
                p_corrected,
                periods[0],
                periods[1],
                note,
            )
        )
    return sorted(trends, key=_rank)


def _call(now: int, posts: int, before: int, posts_before: int, p_corrected: float) -> str:
    if p_corrected >= MAX_CORRECTED_P:
        return STEADY
    if before == 0:
        return RISING
    change = Fraction(now, posts) / Fraction(before, posts_before) - 1
    if change >= MIN_CHANGE:
        return RISING
    return FADING if change <= -MIN_CHANGE else STEADY


def _rank(trend: Trend) -> tuple:
    """Rising (biggest rise first), Fading (biggest fall), Steady (biggest share), then the rest."""
    order = [RISING, FADING, STEADY, TOO_LITTLE].index(trend.call)
    if trend.call == RISING:
        size = trend.change if trend.change is not None else float("inf")
    elif trend.call == FADING:
        size = -trend.change
    elif trend.call == STEADY:
        size = trend.share
    else:
        size = trend.mentions + trend.mentions_before
    return (order, -size, trend.entity)
