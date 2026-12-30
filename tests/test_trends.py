"""Trend calls on made-up monthly mentions and made-up job histories."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
import yaml

from career_buddy.radar.trends import (
    FADING,
    RISING,
    STEADY,
    TOO_LITTLE,
    add_months,
    board_trends,
    fresher_openness,
    hackernews_trends,
    last_complete_month,
    market_series_summary,
)
from career_buddy.storage.rebuild import memory_db

AS_OF = date(2026, 11, 1)


def rows(per_month: dict[str, tuple[int, int]], *, posts=1000, entity_type="skill", months=15):
    """`per_month[entity]` = (mentions a month a year ago and before, mentions in the last 3 months)."""
    out = []
    for offset in range(months):
        month = add_months(AS_OF, -offset)
        for entity, (old, new) in per_month.items():
            out.append({
                "month": month, "source": "hackernews", "entity_type": entity_type, "entity": entity,
                "posts_with_mention": new if offset < 3 else old, "total_posts": posts,
            })  # fmt: skip
    return out


def calls(data, as_of=AS_OF):
    return {t.entity: t for t in hackernews_trends(data, as_of, "skill")}


def test_month_helpers():
    assert add_months(date(2026, 1, 15), -1) == date(2025, 12, 1)
    assert add_months(date(2026, 11, 1), 3) == date(2027, 2, 1)
    assert last_complete_month(date(2026, 12, 27)) == date(2026, 11, 1)


def test_rising_fading_steady_and_too_little():
    result = calls(rows({"up": (50, 100), "down": (100, 50), "flat": (100, 101), "rare": (3, 4)}))
    assert {name: t.call for name, t in result.items()} == {
        "up": RISING, "down": FADING, "flat": STEADY, "rare": TOO_LITTLE,
    }  # fmt: skip
    up = result["up"]
    assert (up.mentions, up.posts, up.mentions_before, up.posts_before) == (300, 3000, 150, 3000)
    assert up.change == pytest.approx(1.0)
    assert up.p_value < up.p_corrected < 0.10
    assert (up.period, up.compared_with) == ("2026-09 to 2026-11", "2025-09 to 2025-11")
    assert result["rare"].p_value is None


def test_calls_use_shares_not_raw_counts():
    """Twice as many mentions out of twice as many posts is no change."""
    data = rows({"python": (100, 100)})
    for row in data:
        if row["month"] >= add_months(AS_OF, -2):
            row["posts_with_mention"], row["total_posts"] = 200, 2000
    assert calls(data)["python"].call == STEADY


@pytest.mark.parametrize(("new", "expected"), [(120, RISING), (119, STEADY), (80, FADING), (81, STEADY)])
def test_twenty_percent_boundary(new, expected):
    assert calls(rows({"x": (100, new)}, posts=400))["x"].call == expected


def test_a_big_change_that_could_be_noise_is_steady():
    result = calls(rows({"x": (10, 13)}))["x"]  # +30% on 69 mentions
    assert result.change == pytest.approx(0.3)
    assert result.p_corrected > 0.10 and result.call == STEADY


@pytest.mark.parametrize(("monthly_before", "expected"), [(10, FADING), (9, TOO_LITTLE)])
def test_thirty_mentions_counts_both_periods(monthly_before, expected):
    """A skill that vanishes: 30 mentions a year ago is enough to judge it, 27 is not."""
    result = calls(rows({"x": (monthly_before, 0)}))["x"]
    assert (result.mentions_before, result.mentions) == (3 * monthly_before, 0)
    assert result.call == expected


def test_correction_counts_every_tested_entity_of_the_type():
    alone = calls(rows({"x": (20, 27)}))["x"]
    noise = {f"n{i}": (100, 100) for i in range(40)}
    crowded = calls(rows({"x": (20, 27), **noise}))["x"]
    assert crowded.p_value == pytest.approx(alone.p_value)
    assert crowded.p_corrected > alone.p_corrected


def test_previous_three_months_are_extra_information():
    data = rows({"x": (50, 100)})
    for row in data:
        if add_months(AS_OF, -5) <= row["month"] <= add_months(AS_OF, -3):
            row["posts_with_mention"] = 80
    result = calls(data)["x"]
    assert (result.call, result.mentions_previous) == (RISING, 240)
    assert result.change_vs_previous == pytest.approx(0.25)


def test_missing_months_mean_too_little_data():
    result = calls(rows({"x": (50, 100)}, months=12))["x"]
    assert result.call == TOO_LITTLE
    assert "2025-09" in result.note


def test_months_after_as_of_are_ignored():
    data = rows({"x": (50, 100)})
    later = [dict(r, month=add_months(AS_OF, 1), posts_with_mention=999) for r in data[:1]]
    assert calls(data + later) == calls(data)


def test_reads_the_mentions_table_and_new_skills_can_rise(buddy_home, store):
    data = rows({"old": (100, 100)})
    data += [r for r in rows({"new": (0, 20)}) if r["posts_with_mention"]]  # no rows while unheard of
    store.write("mentions", "hackernews", data)
    with memory_db(store) as connection:
        result = {t.entity: t for t in hackernews_trends(connection, AS_OF, "skill")}
        assert hackernews_trends(connection, AS_OF, "role") == []
    assert result["new"].call == RISING
    assert result["new"].mentions_before == 0 and result["new"].change is None


# --- company boards -----------------------------------------------------------------------------


def watchlist(home):
    companies = [{"id": "acme", "name": "Acme", "type": "product", "coverage": "board"},
                 {"id": "patchy", "name": "Patchy", "type": "product", "coverage": "board"}]  # fmt: skip
    (home / "config" / "fields" / "computing" / "companies.yaml").write_text(
        yaml.safe_dump({"companies": companies}), "utf-8"
    )


def posting(job_id, company, seen, **label):
    job = {
        "job_id": job_id, "company_id": company, "feed_id": company, "source": "greenhouse",
        "title": job_id, "url": "https://example.com/j", "private_only": False, "content_hash": "h",
        "fetched_at": datetime.combine(seen, datetime.min.time()),
    }  # fmt: skip
    return job, {"job_id": job_id, "content_hash": "h", "eligibility": "unclear", "skills": [], **label}


def save(store, postings, days: dict[str, list[date]]):
    for job, label in postings:
        store.upsert("jobs", job["fetched_at"].date(), [job])
        store.upsert("job_labels", job["fetched_at"].date(), [label])
    for company, fetched in days.items():
        for day in fetched:
            ids = [j["job_id"] for j, _ in postings
                   if j["company_id"] == company and j["fetched_at"].date() <= day]  # fmt: skip
            store.upsert("job_snapshots", day, [{
                "date": day, "company_id": company, "source": "greenhouse", "fetch_ok": True,
                "open_job_ids": ids,
            }])  # fmt: skip


@pytest.mark.parametrize(("history", "missing"), [(0, 51), (2, 49), (50, 1)])
def test_boards_say_how_many_days_are_missing(buddy_home, store, history, missing):
    watchlist(buddy_home)
    today = date(2027, 2, 14)
    save(store, [], {"acme": [today - timedelta(days=n) for n in range(history)]})
    with memory_db(store) as connection:
        radar = board_trends(connection, today, "role")
    assert (radar.status, radar.days_missing, radar.trends) == ("Not enough data yet", missing, [])
    assert str(missing) in radar.message


def test_boards_compare_new_postings_of_well_fetched_companies(buddy_home, store):
    watchlist(buddy_home)
    today = date(2027, 3, 1)
    every_day = [today - timedelta(days=n) for n in range(60)]
    old_day, new_day = today - timedelta(days=40), today - timedelta(days=10)
    postings = [posting("opening-stock", "acme", every_day[-1], role="qa")]
    for n in range(100):
        postings.append(posting(f"old{n}", "acme", old_day, role="backend" if n < 60 else "data_engineer"))
        postings.append(posting(f"new{n}", "acme", new_day, role="backend" if n < 30 else "data_engineer"))
    postings.append(posting("sales", "acme", new_day, role="not_tech"))
    postings.append(posting("patchy", "patchy", new_day, role="security"))
    # `patchy` has too few successful days, so its postings must not count.
    save(store, postings, {"acme": every_day, "patchy": every_day[:30]})
    with memory_db(store) as connection:
        radar = board_trends(connection, today, "role")
    assert (radar.status, radar.companies) == ("ok", 1)
    result = {t.entity: t for t in radar.trends}
    assert {name: t.call for name, t in result.items()} == {"data_engineer": RISING, "backend": FADING}
    assert (result["backend"].mentions, result["backend"].posts) == (30, 100)


def test_fresher_openness_leaves_out_private_and_student_lists(buddy_home, store):
    watchlist(buddy_home)
    day = date(2027, 1, 5)
    eligibility = ["eligible_now", "eligible_later", "unclear", "not_eligible"]
    postings = [posting(f"j{n}", "acme", day, role="backend", eligibility=e)
                for n, e in enumerate(eligibility)]  # fmt: skip
    listed_job, listed_label = posting("list", "acme", day, role="backend", eligibility="eligible_now")
    listed_job.update(source="student_list", title="Intern from a list", feed_id="student_list_intern")
    save(store, [*postings, (listed_job, listed_label)], {"acme": [day]})
    with memory_db(store) as connection:
        [backend] = fresher_openness(connection)
    assert (backend.open_postings, backend.eligible_now, backend.eligible_later) == (4, 1, 1)
    assert (backend.share, backend.unclear) == (0.5, 1)


def test_market_series_keeps_panels_apart(buddy_home, store):
    def point(day, value, source="indeed_postings", country="US"):
        return {"date": day, "source": source, "country": country, "series": "software",
                "value": value, "unit": "index"}  # fmt: skip

    store.write("market_series", "indeed_postings", [
        point(date(2025, 12, 1), 80.0), point(date(2026, 12, 1), 60.0),
        point(date(2026, 12, 1), 55.0, country="GB"),
    ])  # fmt: skip
    with memory_db(store) as connection:
        gb, us = market_series_summary(connection)
    assert (us.latest, us.year_ago, us.change) == (60.0, 80.0, -20.0)
    assert (gb.year_ago, gb.change) == (None, None)
    assert "India is not included" in us.bias
