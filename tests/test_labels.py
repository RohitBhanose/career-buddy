"""Company labels, with made-up companies, job histories and events."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
import yaml

from career_buddy.companies.labels import (
    Label,
    all_labels,
    company_label,
    decide,
    label_points,
)
from career_buddy.companies.show import company_text
from career_buddy.storage.rebuild import memory_db

TODAY = date(2027, 3, 1)


@pytest.mark.parametrize(
    ("now", "before", "cuts", "expected"),
    [
        (23, 20, False, Label.GROWING),  # exactly +15% (floating point would say 14.999...%)
        (114.5, 100, False, Label.STEADY),
        (115, 100, False, Label.GROWING),
        (100, 100, False, Label.STEADY),
        (70.5, 100, False, Label.STEADY),
        (70, 100, False, Label.FREEZING),  # exactly -30%
        (7, 10, False, Label.FREEZING),
        (0, 40, False, Label.FREEZING),
        (130, 100, True, Label.SHIFTING),
        (100, 100, True, Label.SHIFTING),
        (90.5, 100, True, Label.SHIFTING),
        (90, 100, True, Label.SHRINKING),  # exactly -10%
        (18, 20, True, Label.SHRINKING),
        (0, 40, True, Label.SHRINKING),
    ],
)
def test_every_label_and_boundary(now, before, cuts, expected):
    assert decide(now, before, cuts, "board", 60) == expected


@pytest.mark.parametrize(
    ("now", "before", "cuts", "days", "expected"),
    [
        (50, 40, False, 27, Label.NOT_ENOUGH),
        (50, 40, True, 27, Label.CUTS_TREND_UNKNOWN),
        (50, 40, False, 28, Label.GROWING),
        (50, 9.5, False, 60, Label.NOT_ENOUGH),
        (50, 9.5, True, 60, Label.CUTS_TREND_UNKNOWN),
        (50, 10, False, 60, Label.GROWING),
        (None, 40, False, 60, Label.NOT_ENOUGH),
        (50, None, True, 60, Label.CUTS_TREND_UNKNOWN),
    ],
)
def test_too_little_data(now, before, cuts, days, expected):
    assert decide(now, before, cuts, "board", days) == expected


@pytest.mark.parametrize("cuts", [True, False])
def test_news_only_never_gets_a_label_from_openings(cuts):
    for now in (0, 100, 200):
        label = decide(now, 100, cuts, "news_only", 400)
        assert label == (Label.CUTS_TREND_UNKNOWN if cuts else Label.NOT_ENOUGH)


def test_label_points():
    expected = {"Growing": 10, "Steady": 6, "Shifting": 6, "Not enough data yet": 5,
                "Freezing": 2, "Shrinking": 0}  # fmt: skip
    for label, points in expected.items():
        assert label_points(label) == points
    assert label_points(Label.CUTS_TREND_UNKNOWN) == 5
    assert label_points(None) == label_points("Unknown") == 5


# --- database-backed cases ----------------------------------------------------------------------


def watchlist(home, *companies):
    rows = [{"id": cid, "name": cid.title(), "type": "product", "coverage": cov} for cid, cov in companies]
    (home / "config" / "fields" / "computing" / "companies.yaml").write_text(
        yaml.safe_dump({"companies": rows}), encoding="utf-8"
    )


def add_history(store, company_id, counts: dict[date, int | None], role="backend"):
    """`counts` maps a day to the number of open jobs, or None for a failed fetch."""
    ids = [f"greenhouse:{company_id}:{n}" for n in range(max(c or 0 for c in counts.values()))]
    first = min(counts)
    fetched = datetime.combine(first, datetime.min.time())
    store.upsert("jobs", first, [{
        "job_id": job_id, "company_id": company_id, "company_name": company_id, "source": "greenhouse",
        "feed_id": company_id, "source_job_id": job_id.rsplit(":", 1)[1], "title": "Engineer",
        "description": "", "url": "https://example.com/j", "private_only": False,
        "content_hash": "h", "fetched_at": fetched,
    } for job_id in ids])  # fmt: skip
    if role:
        store.upsert("job_labels", first, [
            {"job_id": job_id, "content_hash": "h", "role": role, "eligibility": "unclear"} for job_id in ids
        ])  # fmt: skip
    for day, count in counts.items():
        store.upsert("job_snapshots", day, [{
            "date": day, "company_id": company_id, "source": "greenhouse", "fetch_ok": count is not None,
            "open_job_ids": ids[: count or 0],
        }])  # fmt: skip


def daily(before: int, now: int, days: int = 40) -> dict[date, int]:
    """`days` days of fetches ending today: `before` jobs, then `now` jobs in the last two weeks."""
    all_days = [TODAY - timedelta(days=n) for n in range(days)]
    return {day: now if (TODAY - day).days < 14 else before for day in all_days}


def event(store, company_id, days_ago, *, type_="layoff", confidence="reported", team=None, number=0):
    day = TODAY - timedelta(days=days_ago)
    store.upsert("company_events", day.strftime("%Y-%m"), [{
        "event_id": f"{company_id}-{type_}-{number}-{days_ago}", "company_id": company_id, "type": type_,
        "date": day, "confidence": confidence, "team": team, "headline": "Made-up headline",
        "source_url": "https://example.com/news",
    }])  # fmt: skip


def add_headcount(store):
    """Two quarters; the newest has a company total and a news report with the net change."""

    def row(period_end, source_type, url, **numbers):
        return {"company_id": "acme", "period_end": period_end, "source_type": source_type,
                "source_url": url, **numbers}  # fmt: skip

    store.write("headcount", "headcount", [
        row(date(2026, 9, 30), "filing", "https://example.com/q2", headcount=90),
        row(date(2026, 12, 31), "news", "https://example.com/news", headcount=100, net_change=10),
        row(date(2026, 12, 31), "filing", "https://example.com/q3", headcount=100),
    ])  # fmt: skip


def label_of(store, company_id):
    with memory_db(store) as connection:
        return company_label(connection, company_id, TODAY)


def test_growing_company_with_evidence_and_headcount(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"))
    add_history(store, "acme", daily(20, 23))
    event(store, "acme", 3, type_="funding")
    add_headcount(store)
    result = label_of(store, "acme")
    assert result.label == Label.GROWING
    assert (result.openings_before, result.openings_now, result.open_roles_now) == (20, 23, 23)
    assert "+15.0%" in result.reason
    assert [e.type for e in result.evidence] == ["funding"]
    assert (result.headcount.headcount, result.headcount.period_end) == (100, date(2026, 12, 31))
    assert result.days_to_go == 0


@pytest.mark.parametrize(
    ("days_ago", "confidence", "expected"),
    [
        (90, "reported", Label.SHRINKING),
        (90, "confirmed", Label.SHRINKING),
        (91, "confirmed", Label.FREEZING),  # too old to count as cuts
        (5, "unconfirmed", Label.FREEZING),
    ],
)
def test_which_events_count_as_cuts(buddy_home, store, days_ago, confidence, expected):
    watchlist(buddy_home, ("acme", "board"))
    add_history(store, "acme", daily(40, 20))
    event(store, "acme", days_ago, confidence=confidence)
    assert label_of(store, "acme").label == expected


def test_shifting_shows_roles_opening_and_teams_cut(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"))
    add_history(store, "acme", daily(20, 24))
    new_id = "greenhouse:acme:new"
    opened = TODAY - timedelta(days=10)
    store.upsert("jobs", opened, [{
        "job_id": new_id, "company_id": "acme", "source": "greenhouse", "feed_id": "acme",
        "title": "ML Engineer", "url": "https://example.com/n", "private_only": False,
        "content_hash": "h", "fetched_at": datetime.combine(opened, datetime.min.time()),
    }])  # fmt: skip
    store.upsert("job_labels", opened, [{"job_id": new_id, "content_hash": "h", "role": "ml_engineer"}])
    event(store, "acme", 20, team="Sales")
    result = label_of(store, "acme")
    assert result.label == Label.SHIFTING
    assert result.teams_cut == ["Sales"]
    assert ("ml_engineer", 1) in result.roles_opening


def test_only_tech_roles_are_counted(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"))
    add_history(store, "acme", daily(30, 30), role="not_tech")
    result = label_of(store, "acme")
    assert result.label == Label.NOT_ENOUGH
    assert result.open_roles_now == 0


def test_unclassified_postings_are_not_counted_as_zero(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"))
    add_history(store, "acme", daily(30, 30), role=None)
    result = label_of(store, "acme")
    assert result.label == Label.NOT_ENOUGH
    assert result.open_roles_now is None
    assert "not classified" in result.reason


@pytest.mark.parametrize(("ok_days", "expected"), [(3, Label.NOT_ENOUGH), (4, Label.STEADY)])
def test_a_gap_in_the_data_is_not_a_fall(buddy_home, store, ok_days, expected):
    watchlist(buddy_home, ("acme", "board"))
    counts: dict = daily(20, 20)
    for n in range(7):  # the current week: only `ok_days` fetches succeed
        if n >= ok_days:
            counts[TODAY - timedelta(days=n)] = None
    add_history(store, "acme", counts)
    result = label_of(store, "acme")
    assert result.label == expected
    if expected == Label.NOT_ENOUGH:
        assert "gap" in result.reason


def test_first_days_show_facts_only(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"))
    add_history(store, "acme", daily(20, 20, days=2))
    event(store, "acme", 10)
    result = label_of(store, "acme")
    assert result.label == Label.CUTS_TREND_UNKNOWN
    assert (result.days_of_history, result.days_to_go, result.open_roles_now) == (2, 30, 20)
    assert "30 to go" in result.reason


def test_every_watchlist_company_gets_a_label_or_a_reason(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"), ("bigco", "news_only"), ("newco", "board"))
    add_history(store, "acme", daily(20, 30))
    with memory_db(store) as connection:
        results = all_labels(connection, TODAY)
    assert [r.company_id for r in results] == ["acme", "bigco", "newco"]
    assert all(r.reason for r in results)
    assert results[1].label == Label.NOT_ENOUGH and results[1].days_to_go is None
    assert results[2].open_roles_now is None and "No successful fetch" in results[2].reason


def test_headcount_is_one_merged_entry_with_a_source_per_number(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"), ("other", "board"))
    add_headcount(store)
    merged = label_of(store, "acme").headcount
    assert (merged.headcount, merged.net_change, merged.freshers_hired) == (100, 10, None)
    assert merged.source_url == "https://example.com/q3"
    assert merged.net_change_source_url == "https://example.com/news"
    assert not merged.conflict
    assert label_of(store, "other").headcount is None


def test_company_text_shows_each_number_with_its_source(buddy_home, store):
    watchlist(buddy_home, ("acme", "board"), ("bigco", "news_only"))
    add_headcount(store)
    event(store, "acme", 3, type_="funding")
    with memory_db(store) as connection:
        text = company_text(connection, "acme", TODAY)
        hidden = company_text(connection, "bigco", TODAY)
        assert company_text(connection, "nobody", TODAY) is None
    assert "100 people on 2026-12-31\n    https://example.com/q3" in text
    assert "Net change in the quarter: +10\n    https://example.com/news" in text
    assert "https://example.com/news" in text and "not known yet" in text
    assert "no public job board found" in hidden and "Not collected" in hidden
