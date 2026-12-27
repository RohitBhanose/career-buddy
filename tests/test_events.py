"""Merging, confidence, corrections and rebuilding. All data here is made up."""

from datetime import date, datetime

from career_buddy.companies.events import apply_corrections, build_events, confidence, merge
from career_buddy.companies.extract import Candidate


def cand(day, domain, people=None, *, headline=None, source="rss", local=False, kind="layoff"):
    return Candidate(
        company_id="amazon", company_name="Amazon", type=kind, date=date(2026, 3, day),
        headline=headline or f"Amazon layoff story from {domain}", url=f"https://{domain}/{day}-{people}",
        domain=domain, people_low=people, people_high=people, source=source, local=local,
    )  # fmt: skip


def test_close_dates_and_similar_numbers_merge_and_keep_the_range():
    rows = merge(
        [
            cand(1, "a.com", 12000),
            cand(3, "b.com", 14000),
            cand(4, "c.com", 14000, headline="Other words here"),
        ]
    )
    assert len(rows) == 1
    row = rows[0]
    assert (row["people_low"], row["people_high"], row["people"]) == (12000, 14000, 14000)


def test_tie_between_sources_gives_no_single_number():
    (row,) = merge([cand(1, "a.com", 12000), cand(2, "b.com", 14000, headline="Quite different headline")])
    assert row["people"] is None
    assert (row["people_low"], row["people_high"]) == (12000, 14000)


def test_different_numbers_or_far_dates_stay_apart():
    assert len(merge([cand(1, "a.com", 14000), cand(2, "b.com", 600)])) == 2
    assert len(merge([cand(1, "a.com", 600), cand(20, "b.com", 600)])) == 2


def test_one_states_share_does_not_split_or_change_the_total():
    (row,) = merge([cand(1, "a.com", 14000), cand(2, "b.com", 95, local=True)])
    assert (row["people"], row["people_low"], row["people_high"]) == (14000, 14000, 14000)


def test_confidence_levels():
    one = [cand(1, "a.com")]
    assert confidence(one) == "unconfirmed"
    assert confidence([*one, cand(2, "b.com", headline="Entirely separate reporting on cuts")]) == "reported"
    assert confidence([*one, cand(2, "amazon.com")], {"amazon": ["amazon.com"]}) == "confirmed"
    assert confidence([cand(1, "a.com", source="newsroom:amazon")]) == "confirmed"


def test_copies_of_one_story_count_once():
    same = "Amazon lays off 500 employees in Seattle"
    assert confidence([cand(1, "a.com", headline=same), cand(1, "b.com", headline=same)]) == "unconfirmed"
    wires = [
        cand(1, "a.com", headline="Amazon cuts jobs: Reuters"),
        cand(1, "b.com", headline="Reuters - layoffs at Amazon today"),
    ]
    assert confidence(wires) == "unconfirmed"


def test_corrections_drop_fix_and_add():
    rows = merge([cand(1, "a.com", 500), cand(1, "a.com", kind="funding")])
    entries = [
        {"action": "drop", "company_id": "amazon", "type": "funding", "date": date(2026, 3, 1),
         "source_url": "https://x.com/1"},
        {"action": "add", "company_id": "amazon", "company_name": "Amazon", "type": "layoff",
         "date": date(2026, 3, 2), "people": 520, "official": True, "source_url": "https://amazon.com/memo"},
    ]  # fmt: skip
    (row,) = apply_corrections(rows, entries)
    assert (row["people"], row["confidence"], row["method"]) == (520, "confirmed", "curated")
    assert row["source_urls"][0] == "https://amazon.com/memo" and len(row["source_urls"]) == 2
    fix = {
        "action": "fix",
        "event_id": row["event_id"],
        "set": {"people": 530},
        "source_url": "https://x.com/2",
    }
    assert apply_corrections([row], [fix])[0]["people"] == 530


def article(number, title, day):
    return {
        "article_id": f"a{number}", "url": f"https://news{number}.com/x", "title": title,
        "domain": f"news{number}.com", "seen_at": datetime(2026, 3, day, 8), "country": None,
        "language": "English", "query": "techcrunch", "source": "rss",
    }  # fmt: skip


def test_build_is_idempotent_and_removes_stale_events(store):
    store.write("articles", "2026-03", [article(1, "Amazon to lay off 500 employees", 2)])
    today = date(2026, 4, 1)
    assert build_events(store, today) == 1
    first = store.read("company_events")
    assert build_events(store, today) == 1
    assert store.read("company_events") == first

    store.write("articles", "2026-03", [article(1, "Amazon denies plan to lay off 500 employees", 2)])
    assert build_events(store, today) == 0
    assert store.read("company_events") == []
