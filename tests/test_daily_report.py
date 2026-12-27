"""The daily digest: honest when empty, no padding, no repeats, hostile text stays text."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from test_match import TODAY, posting, seed

from career_buddy.reports import daily
from career_buddy.storage import rebuild as rb

# A "](javascript:" whose bracket is not escaped would be a clickable link.
LIVE_SCRIPT_LINK = re.compile(r"(?<!\\)\]\(javascript:")
HEADINGS = [
    "## 1. Top jobs you can apply for", "## 2. Deadlines in the next 7 days",
    "## 3. Company news from the last day", "## 4. Nearly eligible: one thing missing", "## 5. Data problems",
]  # fmt: skip


def write(store, day=TODAY):
    with rb.memory_db(store) as db:
        return daily.write_daily(db, store, day).read_text(encoding="utf-8")


def numbered(text):
    return re.findall(r"^### \d+\. \[(.+?)\]\(", text, flags=re.MULTILINE)


def jobs(count, **changes):
    return [posting(n, title=f"Data Intern team {chr(65 + n)}", **changes) for n in range(count)]


def test_empty_database_gives_an_honest_report(store):
    text = write(store)
    assert [line for line in text.splitlines() if line.startswith("## ")] == HEADINGS
    assert "Not enough data yet" in text
    assert "No collection run is recorded for today" in text
    assert numbered(text) == []
    assert store.read("digest_log") == []


def test_fewer_than_ten_are_not_padded(store):
    seed(store, [*jobs(3), posting(9, eligibility="not_eligible", title="Staff Engineer")])
    text = write(store)
    assert len(numbered(text)) == 3
    assert "Only 3 new jobs qualify" in text
    assert "Staff Engineer" not in text


def test_a_job_is_never_new_twice_and_a_rerun_is_identical(store):
    seed(store, jobs(12))
    first = write(store)
    log = store.read("digest_log")
    assert len(numbered(first)) == 10 and len(log) == 10
    assert write(store) == first
    assert store.read("digest_log") == log

    second = write(store, TODAY + timedelta(days=1))
    assert len(numbered(second)) == 2
    assert not set(numbered(second)) & set(numbered(first))
    assert "Still open from earlier digests: 10" in second

    third = write(store, TODAY + timedelta(days=2))
    assert numbered(third) == [] and "Nothing new since the last digest" in third


def test_one_company_cannot_fill_the_list(store):
    big = [posting(n, title=f"Data Intern team {chr(65 + n)}", company_id="big") for n in range(10)]
    small = [posting(20 + n, title="Backend Intern", company_id=f"small{n}") for n in range(8)]
    seed(store, big + small)
    text = write(store)
    assert len(numbered(text)) == 10
    assert sum("Data Intern team" in title for title in numbered(text)) == 2


def test_city_copies_share_one_entry_and_a_later_copy_is_not_new(store):
    seed(store, [posting(1, title="Data Intern"), posting(2, title="Data Intern", location="Pune")])
    first = write(store)
    assert len(numbered(first)) == 1 and "Also open: [Pune](" in first
    day_two = TODAY + timedelta(days=1)
    seed(store, [posting(3, title="Data Intern", location="Chennai")], day=day_two)
    assert numbered(write(store, day_two)) == []


def test_hostile_text_is_escaped(store):
    seed(store, [
        posting(1, title="<script>alert(1)</script> Intern", company_name="A | B"),
        posting(2, title="x](javascript:alert(1))", company_id="beta", location="<img src=x>"),
    ])  # fmt: skip
    text = write(store)
    assert "<script>" not in text and "<img" not in text
    assert not LIVE_SCRIPT_LINK.search(text)
    assert "&lt;script&gt;" in text and "A \\| B" in text


def test_source_credits_and_possibly_inactive(store):
    seed(store, [
        posting(1, source="adzuna", title="Analyst Intern"),
        posting(2, source="student_list", company_id="beta"),
        posting(3, company_id="gamma", posted_at=datetime(2025, 11, 1)),
    ])  # fmt: skip
    text = write(store)
    assert "via [Adzuna](https://www.adzuna.in)" in text
    assert "[speedyapply student list](https://github.com/speedyapply/2027-AI-College-Jobs)" in text
    assert "possibly inactive" in text and "fake" not in text


def test_public_mode_leaves_out_private_rows_and_my_profile(store, monkeypatch):
    seed(store, [
        posting(1, source="adzuna", title="Secret Adzuna Intern"),
        posting(2, source="student_list", company_id="beta", title="Listed Intern"),
        posting(3, company_id="gamma", title="Board Intern"),
    ])  # fmt: skip
    monkeypatch.setenv("PUBLIC_MODE", "1")
    text = write(store)
    assert numbered(text) == ["Board Intern"]
    assert "Secret" not in text and "Listed" not in text
    assert "- Why:" not in text and "- Missing:" not in text


def test_deadlines_unclear_and_nearly_eligible_are_shown_separately(store):
    seed(store, [
        posting(1, title="Closing Intern", deadline=TODAY + timedelta(days=3)),
        posting(2, title="Vague Intern", company_id="beta", eligibility="unclear",
                reasons=["Internship, but the post does not say who can apply"]),
        posting(3, title="Later Intern", company_id="gamma", eligibility="eligible_later",
                missing_one="being in a later year of study"),
        posting(4, title="Doctorate Intern", company_id="delta", eligibility="not_eligible",
                missing_one="a PhD"),
    ])  # fmt: skip
    text = write(store)
    top, rest = text.split("## 2.")
    assert numbered(top) == ["Closing Intern"]
    assert "does not say whether you can apply" in top and "Vague Intern" in top
    assert "**13 Mar 2026**: [Closing Intern]" in rest
    nearly = rest.split("## 4.")[1]
    assert "Later Intern" in nearly and "Missing: being in a later year of study" in nearly
    assert "Doctorate" not in text


def test_another_city_is_nearly_eligible_only_for_an_internship(store):
    base = {"eligibility": "not_eligible", "location": "Lucknow", "location_fit": "other_india_city",
            "missing_one": "Lucknow"}  # fmt: skip
    seed(store, [
        posting(1, title="Lucknow Intern", **base),
        posting(2, title="Lucknow Executive", company_id="beta", internship=False, **base),
    ])  # fmt: skip
    text = write(store)
    assert "a city you can work in (on-site in Lucknow)" in text
    assert "Lucknow Intern" in text and "Lucknow Executive" not in text


def test_news_of_the_last_day_has_sources_and_confidence(store):
    seen = datetime.combine(TODAY, datetime.min.time()) + timedelta(hours=3)
    link = "https://news.test/acme-cuts"
    store.write("articles", "2026-03", [{
        "article_id": "a1", "url": link, "title": "Acme cuts", "domain": "news.test", "seen_at": seen,
    }])  # fmt: skip
    event = {
        "event_id": "e1", "company_id": "acme", "company_name": "Acme", "type": "layoff",
        "date": TODAY - timedelta(days=2), "people_low": 100, "people_high": 150, "source_url": link,
        "source_domain": "news.test", "source_urls": [link], "source_domains": ["news.test"],
        "confidence": "unconfirmed",
    }  # fmt: skip
    old = event | {"event_id": "e2", "company_name": "Oldco", "source_url": "https://news.test/old",
                   "source_urls": [], "date": TODAY - timedelta(days=20)}  # fmt: skip
    store.write("company_events", "2026-03", [event, old])
    text = write(store)
    assert "**Acme**: layoff (100 to 150 people), 8 Mar 2026, unconfirmed." in text
    assert f"[news.test]({link})" in text
    assert "Oldco" not in text


def test_a_failed_source_is_reported(store):
    started = datetime.combine(TODAY, datetime.min.time()) + timedelta(hours=1)
    store.write("runs", TODAY, [{
        "run_id": "r1", "source": "gdelt", "started_at": started, "finished_at": started,
        "status": "failed", "rows": 0, "error": "FetchError: api.test status=429",
    }, {
        "run_id": "r2", "source": "adzuna_calls", "started_at": started, "finished_at": started,
        "status": "partial", "rows": 3, "error": None,
    }])  # fmt: skip
    text = write(store)
    assert "gdelt failed at 10 Mar 2026, 06:30 IST: FetchError: api.test status=429" in text
    assert "adzuna" not in text
