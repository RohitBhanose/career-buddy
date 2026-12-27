"""Headcount rules: every row has a source, conflicts are shown, sums are checked but never changed."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from career_buddy.companies import headcount
from career_buddy.storage import rebuild as rb

NOW = datetime(2026, 12, 27)
REPO = Path(__file__).resolve().parents[1]


def entry(period="2026-09-30", kind="fact_sheet", url="https://example.com/sheet", **extra):
    """An invented row; the numbers are not real."""
    row = {
        "company_id": "tcs", "period_end": date.fromisoformat(period), "headcount": 1000, "net_change": None,
        "freshers_hired": None, "source_url": url, "source_type": kind, "quote": "Headcount 1,000",
        "checked_at": NOW, "note": None,
    }  # fmt: skip
    return row | extra


def news(url="https://example.com/news", **extra):
    return entry(kind="news", url=url, **extra)


def curated(store, *rows):
    path = store.root / "curated" / "headcount.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(list(rows)), encoding="utf-8")
    return path


def collect_and_read_latest(store, *rows):
    curated(store, *rows)
    headcount.collect(store, NOW)
    with rb.memory_db(store) as db:
        return headcount.latest(db)


@pytest.mark.parametrize(
    "change",
    [
        {"source_url": None},
        {"source_url": ""},
        {"source_url": "company website"},
        {"period_end": date(2026, 9, 29)},
        {"headcount": None},
        {"quote": "word " * 25},
    ],
)
def test_bad_rows_are_rejected(store, change):
    path = curated(store, entry(**change))
    with pytest.raises(ValidationError):
        headcount.load(path)


def test_the_same_source_twice_is_rejected(store):
    path = curated(store, entry(), entry(headcount=2000))
    with pytest.raises(ValueError, match="listed twice"):
        headcount.load(path)


def test_collect_twice_gives_the_same_table_and_logs_both_runs(store):
    curated(store, entry(), news(net_change=50))
    assert headcount.collect(store, NOW) == 2
    first = store.read("headcount")
    assert headcount.collect(store, NOW) == 2
    assert store.read("headcount") == first
    assert [(run["source"], run["status"], run["rows"]) for run in store.read("runs")] == [
        ("headcount", "ok", 2)
    ] * 2


def test_a_bad_file_is_logged_and_leaves_the_table_alone(store):
    curated(store, entry())
    headcount.collect(store, NOW)
    curated(store, entry(source_url=""))
    assert headcount.collect(store, NOW) == 0
    assert len(store.read("headcount")) == 1
    assert "failed" in [run["status"] for run in store.read("runs")]


def test_a_quarter_still_running_is_refused(store):
    curated(store, entry("2026-12-31"))
    assert headcount.collect(store, NOW) == 0
    assert store.read("headcount") == []


def test_company_document_wins_and_the_conflict_is_flagged(store):
    [tcs] = collect_and_read_latest(store, news(headcount=1010), entry(headcount=1000))
    assert (tcs["headcount"], tcs["source_url"], tcs["conflict"]) == (1000, "https://example.com/sheet", True)
    assert sorted(row["headcount"] for row in tcs["rows"]) == [1000, 1010]


def test_news_fills_a_missing_number_and_keeps_its_own_url(store):
    [tcs] = collect_and_read_latest(store, entry(), news(net_change=50))
    assert (tcs["net_change"], tcs["net_change_source_url"]) == (50, "https://example.com/news")
    assert tcs["source_url"] == "https://example.com/sheet"
    assert tcs["freshers_hired"] is None and tcs["freshers_hired_source_url"] is None
    assert tcs["conflict"] is False


def test_latest_shows_only_the_newest_quarter_of_each_company(store):
    rows = collect_and_read_latest(
        store,
        entry("2026-06-30", url="https://example.com/june"),
        entry(),
        entry("2026-06-30", url="https://example.com/wipro", company_id="wipro", headcount=500),
    )
    assert [(row["company_id"], row["period_end"]) for row in rows] == [
        ("tcs", date(2026, 9, 30)),
        ("wipro", date(2026, 6, 30)),
    ]


def stored_note(store, url="https://example.com/news"):
    [row] = [row for row in store.read("headcount") if row["source_url"] == url]
    return row


def test_wrong_net_change_is_noted_but_not_corrected(store):
    june = entry("2026-06-30", url="https://example.com/june", headcount=900)
    curated(store, june, entry(), news(headcount=None, net_change=70, note="Checked."))
    headcount.collect(store, NOW)
    row = stored_note(store)
    assert row["net_change"] == 70 and row["headcount"] is None
    assert row["note"] == (
        "Checked. Arithmetic check: headcount went from 900 to 1,000 (+100), but this source states +70."
    )


@pytest.mark.parametrize("rows", [
    [entry("2026-06-30", url="https://example.com/june", headcount=900), news(net_change=100)],
    [news(net_change=70)],  # no earlier quarter, so there is nothing to check against
])  # fmt: skip
def test_no_note_when_sums_agree_or_cannot_be_checked(store, rows):
    curated(store, *rows)
    headcount.collect(store, NOW)
    assert stored_note(store)["note"] is None


def test_previous_quarter_end_crosses_the_year():
    assert headcount.previous_quarter_end(date(2026, 3, 31)) == date(2025, 12, 31)
    assert headcount.previous_quarter_end(date(2026, 12, 31)) == date(2026, 9, 30)


def test_curated_file_has_four_quarters_from_company_documents():
    rows = headcount.load(REPO / "data" / "curated" / "headcount.yaml")
    own = {(row.company_id, row.period_end) for row in rows if row.source_type != "news" and row.headcount}
    assert len(own) == 5 * 4
