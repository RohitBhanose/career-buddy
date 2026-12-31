"""The dashboard loads every page, on an empty project and on made-up data."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from career_buddy import clock, config
from career_buddy.coach import match
from career_buddy.radar import trends as radar
from career_buddy.storage.schema import TABLES
from dashboard import check, data, shell, ui

PAGE = {title: path for path, title, _, _ in ui.PAGES}


@pytest.fixture(autouse=True)
def fresh_caches():
    st.cache_data.clear()
    st.cache_resource.clear()


def shrink_watchlist() -> None:
    """Three companies are enough, and every extra one costs a few queries on each page."""
    path = config.home() / "config" / "fields" / "computing" / "companies.yaml"
    found = yaml.safe_load(path.read_text(encoding="utf-8"))
    found["companies"] = [c for c in found["companies"] if c["id"] in ("razorpay", "stripe", "tcs")]
    path.write_text(yaml.safe_dump(found), encoding="utf-8")


@pytest.fixture
def empty(buddy_home):
    shrink_watchlist()
    return buddy_home


def row(table: str, **values) -> dict:
    return dict.fromkeys(TABLES[table].schema.names) | values


def job(job_id: str, source: str, feed: str, company_id: str, company: str, title: str, **over) -> dict:
    now = clock.utcnow()
    return row(
        "jobs",
        **{
            "job_id": job_id,
            "company_id": company_id,
            "company_name": company,
            "source": source,
            "feed_id": feed,
            "source_job_id": job_id,
            "title": title,
            "location": "Bengaluru, India",
            "country": "IN",
            "remote": False,
            "description": "Build pipelines.",
            "url": f"https://example.com/{job_id}",
            "posted_at": now - timedelta(days=2),
            "private_only": False,
            "content_hash": job_id,
            "fetched_at": now,
        }
        | over,
    )


def label(posting: dict, **over) -> dict:
    return row(
        "job_labels",
        **{
            "job_id": posting["job_id"],
            "content_hash": posting["content_hash"],
            "role": "data_engineer",
            "skills": ["python", "sql", "airflow"],
            "skills_required": ["python", "airflow"],
            "skills_nice": ["sql"],
            "eligibility": "eligible_now",
            "location_fit": "profile_city",
            "reasons": ["open to students"],
            "method": "rules",
        }
        | over,
    )


def made_up_jobs() -> tuple[list[dict], list[dict]]:
    """Public board postings in every eligibility class, including a hostile title."""
    jobs = [
        job(f"g{i}", "greenhouse", "razorpay", "razorpay", "Razorpay", f"Data Engineer Intern {i}")
        for i in range(12)
    ]
    labels = [label(posting) for posting in jobs]
    hostile = job(
        "g-hostile",
        "greenhouse",
        "stripe",
        "stripe",
        "Stripe",
        "<img src=x onerror=alert(1)> [click](javascript:alert(1)) $5 and $6",
        deadline=clock.today_local() + timedelta(days=3),
    )
    unclear = job("g-unclear", "greenhouse", "stripe", "stripe", "Stripe", "Platform Trainee")
    senior = job("g-senior", "greenhouse", "stripe", "stripe", "Stripe", "Staff Engineer", remote=True)
    jobs += [hostile, unclear, senior]
    labels += [
        label(hostile),
        label(unclear, role="backend", eligibility="unclear"),
        label(senior, role="backend", eligibility="not_eligible", min_years=8),
    ]
    return jobs, labels


def made_up_mentions() -> list[dict]:
    """Three years of monthly counts: rust rises, php fades."""
    last = radar.last_complete_month(clock.today_utc())
    rows = []
    for back in range(36):
        month = radar.add_months(last, -back)
        for entity_type, entity, count in (
            ("skill", "rust", 60 if back < 12 else 20),
            ("skill", "php", 10 if back < 12 else 50),
            ("skill", "python", 150),
            ("role", "data_engineer", 40),
        ):
            rows.append(
                row(
                    "mentions",
                    month=month,
                    source="hackernews",
                    entity_type=entity_type,
                    entity=entity,
                    posts_with_mention=count,
                    total_posts=300,
                )
            )
    return rows


def seed(store, jobs: list[dict], labels: list[dict]) -> None:
    """Write made-up rows into every table the pages read."""
    today, now = clock.today_local(), clock.utcnow()
    stored_day = clock.today_utc()
    store.write("jobs", stored_day, jobs)
    store.write("job_labels", stored_day, labels)
    feeds: dict[str, list[dict]] = {}
    for posting in jobs:
        feeds.setdefault(posting["feed_id"], []).append(posting)
    store.write(
        "job_snapshots",
        stored_day,
        [
            row(
                "job_snapshots",
                date=stored_day,
                company_id=feed,
                source=found[0]["source"],
                fetch_ok=True,
                open_job_ids=[posting["job_id"] for posting in found],
                fetched_at=now,
            )
            for feed, found in feeds.items()
        ],
    )
    store.write("mentions", "hackernews", made_up_mentions())
    store.write(
        "company_events",
        "made-up",
        [
            row(
                "company_events",
                event_id="e1",
                company_id="razorpay",
                company_name="Razorpay",
                type="layoff",
                date=today - timedelta(days=1),
                people=40,
                people_low=30,
                people_high=40,
                country="IN",
                headline="Razorpay trims <b>one</b> team",
                source_url="https://news.example.com/a",
                source_domain="news.example.com",
                confidence="reported",
                stated_reason="costs",
                team="support",
            )
        ],
    )
    store.write(
        "headcount",
        "headcount",
        [
            row(
                "headcount",
                company_id="tcs",
                period_end=today - timedelta(days=90),
                headcount=600000,
                net_change=-500,
                source_url="https://example.com/tcs",
                source_type="filing",
            )
        ],
    )
    store.write(
        "market_series",
        "indeed_postings",
        [
            row(
                "market_series",
                date=today - timedelta(weeks=week),
                source="indeed_postings",
                country="US",
                series="Software Development, total postings",
                value=70.0 + week,
                unit="index, 1 Feb 2020 = 100",
            )
            for week in range(60)
        ],
    )
    store.write(
        "predictions",
        today,
        [
            row(
                "predictions",
                id="p1",
                made_on=today,
                entity_type="skill",
                entity="rust",
                source="hackernews",
                claim="Rising: share will be above 10%.",
                probability=0.4,
                horizon_days=90,
                resolves_on=today + timedelta(days=90),
                baseline_share=0.1,
            )
        ],
    )
    store.write(
        "runs",
        stored_day,
        [
            row(
                "runs",
                run_id="r1",
                source="board:razorpay",
                started_at=now,
                finished_at=now,
                status="ok",
                rows=12,
            )
        ],
    )


@pytest.fixture
def made_up(store):
    shrink_watchlist()
    seed(store, *made_up_jobs())
    return store


@pytest.mark.parametrize("public", [False, True])
def test_every_page_loads_on_an_empty_project(empty, public):
    assert check.load_every_page(public) == dict.fromkeys(PAGE)


@pytest.mark.parametrize("public", [False, True])
def test_every_page_loads_on_made_up_data(made_up, public):
    assert check.load_every_page(public) == dict.fromkeys(PAGE)


def test_empty_pages_say_what_is_missing(empty):
    with check.public_mode(False):
        assert "no job postings are stored yet" in check.rendered_text(check.open_page(PAGE["Jobs"]))
        companies = check.rendered_text(check.open_page(PAGE["Companies"]))
    assert "company trends start after 32 days of data. 32 to go." in companies


def test_history_counts_down_from_real_snapshots(made_up):
    with check.public_mode(False):
        companies = check.rendered_text(check.open_page(PAGE["Companies"]))
    days = (clock.today_local() - clock.today_utc()).days + 1  # the snapshot is dated in UTC
    assert f"company trends start after 32 days of data. {32 - days} to go." in companies


def test_hostile_text_is_escaped(made_up):
    with check.public_mode(False):
        app = check.open_page(PAGE["Jobs"])
    bodies = [element.value for element in app.markdown]
    title = next(body for body in bodies if "onerror" in body)
    assert "<img" not in title
    assert "](javascript:" not in title.replace("\\]", "")
    assert "\\$5" in title
    assert not any(element.proto.allow_html for element in app.markdown)


def test_the_only_html_on_a_page_is_our_own_stylesheet(made_up):
    css = Path(ui.__file__).with_name("style.css").read_text(encoding="utf-8")
    with check.public_mode(False):
        for title in ("Today", "Jobs", "Layoffs and hiring"):
            bodies = [element.proto.body for element in check.open_page(PAGE[title]).get("html")]
            assert [body.replace("<style>", "").replace("</style>", "").strip() for body in bodies] == [
                css.strip()
            ]


def test_the_stylesheet_asks_no_other_site_for_anything():
    css = Path(ui.__file__).with_name("style.css").read_text(encoding="utf-8").lower()
    assert "http" not in css and "@import" not in css and "url(" not in css


def test_a_row_shows_which_skills_i_have_am_learning_or_miss():
    missing = ["aws", "docker", "git", "java", "kafka", "linux", "react"]
    score = match.Score(50.0, {}, ["sql", "python"], missing, "")
    item = match.ScoredJob({"job_id": "x"}, score)
    lines = ui.skill_line(item, {"python": 0.0, "sql": 0.5}).splitlines()
    assert lines[:2] == [f"- **{ui.HAVE}** Python", f"- **{ui.LEARNING}** SQL"] and len(lines) == 3
    named, _, more = lines[2].removeprefix(f"- **{ui.MISSING}** ").partition(" and ")
    assert named.split(", ")[0] == "AWS" and len(named.split(", ")) == ui.MISSING_SHOWN
    assert more == "2 more"
    # On my own resume page nothing is cut short.
    everything = ui.skill_items([("python", "have"), *((skill, None) for skill in missing)])
    assert "more" not in everything and len(everything.splitlines()[1].split(", ")) == len(missing)


def test_one_line_about_a_job_reads_as_a_sentence():
    today = date(2026, 12, 31)
    job = {"eligibility": "eligible_later", "posted_at": datetime(2026, 12, 29)}
    assert ui.state_line(job, today) == ":green[You can apply later], posted 2 days ago"
    assert ui.state_line(job | {"eligibility": "eligible_now"}, today) == (
        ":yellow-background[You can apply now] posted 2 days ago"
    )
    assert ui.state_line(job | {"apply_by": date(2027, 1, 5)}, today).endswith(", **apply by 5 Jan 2027**")
    assert "apply" not in ui.state(job, today, say_who=False)


def test_a_row_says_so_when_no_skill_could_be_read():
    item = match.ScoredJob({"job_id": "x"}, match.Score(10.0, {}, [], [], ""))
    assert ui.skill_line(item, {}) == "No skills could be read from this post."


def test_months_are_written_as_words():
    assert ui.months("2026-09 to 2026-11") == "Sep 2026 to Nov 2026"
    assert ui.months("due 2026-09-30") == "due 2026-09-30"


def test_a_job_can_be_tracked_from_its_row(made_up):
    with check.public_mode(False):
        app = check.open_page(PAGE["Jobs"])
        button = next(b for b in app.button if b.label == "Track this job")
        job_id = button.key.removeprefix("track_clear_jobs_")
        button.click().run()
        assert not app.exception
        saved = made_up.read("application_log")
        assert [(r["job_id"], r["status"]) for r in saved] == [(job_id, "saved")]
        assert "on your applications page: saved" in check.rendered_text(app)
        assert button.key not in [b.key for b in app.button]


def headings(app) -> list[str]:
    return [element.value for element in app.header] + [element.value for element in app.subheader]


def test_choosing_a_job_in_the_list_shows_it_beside_the_list(made_up):
    app = check.open_page(PAGE["Jobs"])
    app = check.open_job(app, "g3")
    assert any("Data Engineer Intern 3" in text for text in headings(app))
    app.button(key="next_clear_jobs").click().run()
    assert not any("Data Engineer Intern 3" in text for text in headings(app))


def test_a_new_search_opens_its_own_first_result(made_up):
    app = check.open_job(check.open_page(PAGE["Jobs"]), "g3")
    app.text_input[0].set_value("Intern 7").run()
    assert any("Data Engineer Intern 7" in text for text in headings(app))
    assert not any("Data Engineer Intern 3" in text for text in headings(app))


def test_the_details_of_a_hostile_post_are_escaped(made_up):
    text = check.open_job(check.open_page(PAGE["Jobs"]), "g-hostile")
    shown = "\n".join([element.value for element in text.markdown] + headings(text))
    assert "alert(1)" in shown
    assert "<img" not in shown
    assert "](javascript:" not in shown.replace("\\]", "")  # an escaped bracket makes no link


def test_the_menu_counts_what_i_can_apply_for_but_not_in_public(made_up):
    data.ensure_current()
    counted = shell.counts(data.stamp())
    assert counted["jobs"] and str(len(match.group_openings(data.ranked(data.stamp())))) in counted["jobs"]
    with check.public_mode(True):
        data.ensure_current()
        assert shell.counts(data.stamp()) == {}


def test_dollar_signs_in_link_addresses_are_left_alone():
    assert ui.md("$1 [a](https://x.example/$y)") == "\\$1 [a](https://x.example/$y)"


def test_unclear_postings_are_listed_apart(made_up):
    with check.public_mode(False):
        app = check.open_page(PAGE["Jobs"])
    assert [tab.label for tab in app.tabs] == ["Matching (13)", "Post does not say (1)"]


def test_filters_narrow_the_list():
    found = [posting | made | {"role": made["role"]} for posting, made in zip(*made_up_jobs(), strict=True)]

    def titles(**wanted) -> list[str]:
        return [j["title"] for j in data.filter_jobs(found, data.JobFilter(**wanted))]

    assert titles(roles=("backend",)) == ["Platform Trainee", "Staff Engineer"]
    assert titles(place="Remote") == ["Staff Engineer"]
    assert len(titles(place="Bengaluru")) == len(found)
    assert titles(place="Pune") == []
    assert titles(companies=("Stripe",), text="trainee") == ["Platform Trainee"]
    assert titles(skills=("cobol",)) == []


def test_search_reads_descriptions_in_the_private_view(made_up):
    with check.public_mode(False):
        app = check.open_page(PAGE["Jobs"])
        app.text_input[0].set_value("build pipelines").run()
    assert app.tabs[0].label == "Matching (13)"


def test_an_application_can_be_added_from_the_page(made_up):
    with check.public_mode(False):
        app = check.open_page(PAGE["Applications"])
        app.text_input[0].set_value("Acme")
        app.text_input[1].set_value("Data intern")
        app.button[0].click().run()
        assert not app.exception
        saved = made_up.read("application_log")
        assert [(r["company_name"], r["status"]) for r in saved] == [("Acme", "saved")]
        assert "acme" in check.rendered_text(app)


def test_a_refused_application_shows_why(made_up):
    with check.public_mode(False):
        app = check.open_page(PAGE["Applications"])
        app.button[0].click().run()
    assert "company and title are needed" in app.error[0].value
    assert made_up.read("application_log") == []


def test_public_mode_cannot_write_applications(made_up, monkeypatch):
    monkeypatch.setenv("PUBLIC_MODE", "1")
    with pytest.raises(PermissionError):
        data.add_application(
            job_id=None, company="A", title="B", url=None, status="saved", notes=None, follow_up_on=None
        )


def test_radar_names_rising_and_fading_in_words(made_up):
    with check.public_mode(False):
        text = check.rendered_text(check.open_page(PAGE["Radar"]))
    assert "▲ rising" in text and "▼ fading" in text


def test_the_backtest_verdict_is_shown(made_up):
    path = config.data_dir() / "evaluations" / "backtest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "verdict": "describes the present, does not predict",
        "decisions": 10,
        "brier_rule": 0.29,
        "brier_baseline": 0.25,
        "hit_rate": 0.4,
        "distinct_entities": 4,
        "first_month": "2024-01",
        "last_month": "2026-11",
        "method": "Walk forward.",
    }
    path.write_text(json.dumps(result), encoding="utf-8")
    with check.public_mode(True):
        text = check.rendered_text(check.open_page(PAGE["Radar"]))
    assert "the radar describes the present, does not predict" in text
    assert "0.290 against 0.250" in text


def test_the_database_is_rebuilt_when_the_files_change(made_up):
    with check.public_mode(False):
        data.ensure_current()
        first = data.stamp()
        jobs, _ = made_up_jobs()
        made_up.write("jobs", clock.today_utc(), jobs[:1])
        data.ensure_current()
        assert data.stamp() != first


def test_config_files_the_pages_need_are_present(buddy_home):
    assert yaml.safe_load((buddy_home / "config" / "profile.yaml").read_text(encoding="utf-8"))["name"]


def test_a_failed_growth_model_shows_its_score_but_no_forecast(made_up):
    path = config.data_dir() / "evaluations" / "forecast.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    panel = {
        "passes": False, "verdict": "does not reliably beat the simple baselines, so its forecasts are not shown",
        "brier_model": 0.147, "brier_steady": 0.141, "best_baseline": "steady", "forecasts": 90,
        "first_test_month": "2025-01", "last_test_month": "2026-01",
        "latest": [{"entity_type": "skill", "entity": "zzunproven", "probability": 0.9, "usual": 0.2,
                    "outcome_by": "2026-05"}],
    }  # fmt: skip
    path.write_text(json.dumps({"panels": {"hackernews": panel}, "method": "Replay."}), encoding="utf-8")
    with check.public_mode(True):
        text = check.rendered_text(check.open_page(PAGE["Radar"]))
    assert "0.147 against 0.141" in text and "does not reliably beat the simple baselines" in text
    assert "zzunproven" not in text
