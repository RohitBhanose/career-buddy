"""The weekly report: every section, honest gaps, sources on every claim."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from test_match import TODAY, posting, seed

from career_buddy.reports import weekly
from career_buddy.storage import rebuild as rb

SECTIONS = [
    "## Rising and fading", "## Does the radar predict anything?",
    "## Can a trained model predict growth?", "## Company changes",
    "## Layoffs and hiring", "## Headcount at the large Indian IT companies", "## Skill gaps",
    "## This week's skill", "## Three jobs to apply to", "## Predictions that came due", "## Data limits",
]  # fmt: skip
# A "](javascript:" whose bracket is not escaped would be a clickable link.
LIVE_SCRIPT_LINK = re.compile(r"(?<!\\)\]\(javascript:")
PLACEHOLDERS = re.compile(
    r"(?i)\b(todo|tbd|lorem|fixme)\b|example\.(com|org)|\bNone\b(?! (resolved|recorded))"
)


def write(store):
    with rb.memory_db(store) as db:
        path = weekly.write_weekly(db, store, TODAY)
    return path, path.read_text(encoding="utf-8")


def test_empty_database_is_honest(store):
    path, text = write(store)
    assert path.name == "2026-W11.md"
    assert [
        line for line in text.splitlines() if line.startswith("## ") and line != "## In short"
    ] == SECTIONS
    assert text.count("Not enough data yet") >= 5
    assert "0 of 10 postings needed" in text
    assert not PLACEHOLDERS.search(text)


def filled(store):
    seed(store, [
        posting(n, title=f"Data Intern team {chr(65 + n)}", company_id=f"co{n}",
                skills_required=["python", "spark"])
        for n in range(11)
    ])  # fmt: skip
    link = "https://news.test/tcs"
    store.write("company_events", "2026-03", [{
        "event_id": "e1", "company_id": "tcs", "company_name": "TCS", "type": "layoff", "date": TODAY,
        "people": 500, "headline": "<b>big</b> | [news](javascript:1)", "source_url": link,
        "source_domain": "news.test", "source_urls": [link], "source_domains": ["news.test"],
        "confidence": "reported",
    }])  # fmt: skip
    store.write("headcount", "headcount", [{
        "company_id": "tcs", "period_end": TODAY - timedelta(days=70), "headcount": 1000, "net_change": -20,
        "freshers_hired": None, "source_url": "https://filings.test/tcs", "source_type": "filing",
    }])  # fmt: skip
    made = TODAY - timedelta(days=92)
    store.write("predictions", made, [{
        "id": "p1", "made_on": made, "entity_type": "skill", "entity": "spark", "source": "hackernews",
        "claim": "Rising: share will be above 2.00%.", "probability": 0.5, "horizon_days": 90,
        "resolves_on": TODAY - timedelta(days=2), "baseline_share": 0.02,
    }])  # fmt: skip
    store.write("prediction_outcomes", TODAY, [{
        "id": "p1", "resolved_on": TODAY, "outcome": "wrong", "observed_share": 0.01, "note": None,
    }])  # fmt: skip
    folder = store.root / "evaluations"
    folder.mkdir(parents=True)
    (folder / "backtest.json").write_text(json.dumps({
        "decisions": 40, "brier_rule": 0.27, "brier_no_change": 0.25, "brier_base_rate": 0.26,
        "hit_rate": 0.45, "distinct_entities": 12,
        "first_month": "2023-01", "last_month": "2025-12", "verdict": "describes the present, does not predict",
    }), encoding="utf-8")  # fmt: skip


def test_claims_carry_sources_and_samples(store):
    filled(store)
    _, text = write(store)
    assert "**Verdict: the radar describes the present, does not predict.**" in text
    assert "the rule 0.270; a coin flip for 'no change' 0.250; the base rate 0.260" in text
    assert "right 45.0% of the time" in text
    assert "[1,000](https://filings.test/tcs)" in text and "[-20](https://filings.test/tcs)" in text
    assert "[news.test](https://news.test/tcs)" in text
    assert "Company trends start after" in text
    assert "asked for by 11 of 11 postings" in text
    assert "https://spark.apache.org/" in text
    assert "**wrong**: spark" in text and "0 of 1 resolved predictions" in text
    assert text.count("Why: score") == 3
    assert "<b>" not in text and not LIVE_SCRIPT_LINK.search(text)
    assert not PLACEHOLDERS.search(text)


def test_disagreeing_headcount_sources_are_both_shown_never_averaged(store):
    base = {"company_id": "tcs", "period_end": TODAY - timedelta(days=70), "net_change": None,
            "freshers_hired": None}  # fmt: skip
    store.write("headcount", "headcount", [
        base | {"headcount": 1000, "source_url": "https://filings.test/tcs", "source_type": "filing"},
        base | {"headcount": 1200, "source_url": "https://news.test/tcs", "source_type": "news"},
    ])  # fmt: skip
    _, text = write(store)
    assert "[1,000](https://filings.test/tcs)" in text and "1,100" not in text
    assert "sources disagree. [filings.test](https://filings.test/tcs): headcount 1,000; " in text
    assert "[news.test](https://news.test/tcs): headcount 1,200." in text


def test_a_quiet_month_still_shows_the_latest_event_with_its_date(store):
    link = "https://news.test/old"
    store.write("company_events", "2025-11", [{
        "event_id": "e0", "company_id": "tcs", "company_name": "TCS", "type": "layoff",
        "date": TODAY - timedelta(days=120), "source_url": link, "source_domain": "news.test",
        "source_urls": [link], "source_domains": ["news.test"], "confidence": "confirmed",
    }])  # fmt: skip
    _, text = write(store)
    assert "### Last 7 days: 0 layoff, hiring and office events" in text
    assert "### Most recent on record" in text and "10 Nov 2025, confirmed" in text


def test_layoffs_are_listed_before_funding_rounds(store):
    base = {"company_id": "tcs", "company_name": "TCS", "date": TODAY, "source_url": "https://news.test/x",
            "source_domain": "news.test", "confidence": "reported"}  # fmt: skip
    store.write("company_events", "2026-03", [
        base | {"event_id": f"f{n}", "type": "funding", "company_name": f"Startup {n}", "company_id": None}
        for n in range(5)
    ] + [base | {"event_id": "z1", "type": "layoff"}])  # fmt: skip
    _, text = write(store)
    assert "### Last 7 days: 1 layoff, hiring and office events" in text
    assert "Funding rounds in the same window: 5, of which 3 shown." in text
    assert text.index("**TCS**: layoff") < text.index("**Startup 0**: funding")


def test_company_trend_days_to_go_counts_from_the_history(store):
    seed(store, [posting(1, company_id="razorpay")])
    _, text = write(store)
    assert re.search(r"Company trends start after 32 days of data\. 31 to go\.", text)


def test_public_mode_hides_what_comes_from_my_profile(store, monkeypatch):
    filled(store)
    started = datetime.combine(TODAY, datetime.min.time())
    store.write("application_log", "applications", [{
        "app_id": "a1", "updated_at": started, "company_name": "Hidden Co", "title": "Intern",
        "status": "applied", "status_date": TODAY, "follow_up_on": TODAY,
    }])  # fmt: skip
    monkeypatch.setenv("PUBLIC_MODE", "1")
    _, text = write(store)
    assert "Hidden in public mode" in text
    assert "Why: score" not in text and "Hidden Co" not in text and "your roles" not in text
