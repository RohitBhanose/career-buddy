"""Jobs I add myself, and the list of things to improve before applying. All posts here are made up."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st
from made_up_me import GITHUB, RESUME

from career_buddy import config, manual
from career_buddy.coach import advice, match
from career_buddy.ingest import Ingest
from career_buddy.me import resume, skillset
from career_buddy.models import FetchResult
from career_buddy.storage import rebuild

TODAY = date(2026, 12, 31)
POST = """We are looking for a Data Analyst Intern for six months.
Requirements:
- Strong Python and SQL
- Docker and Tableau
Nice to have:
- Airflow
Open to students of any year. Apply by 15 January 2027."""


def add(store, **over) -> str:
    fields = {"title": "Data Analyst Intern", "company": "Made-up Foods", "text": POST, "place": "Pune, India",
              "kind": "Internship", "today": TODAY}  # fmt: skip
    return manual.add(store, **fields | over)


def stored(sql: str = "SELECT * FROM open_jobs WHERE source = 'manual'") -> list[dict]:
    rebuild.ensure_current()
    with rebuild.connect() as connection:
        cursor = connection.execute(sql)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, values, strict=True)) for values in cursor.fetchall()]


def test_a_pasted_post_is_judged_like_any_other_and_is_private(store):
    add(store, link="https://www.linkedin.com/jobs/view/1")
    [job] = stored()
    assert {"python", "sql", "docker"} <= set(job["skills_required"])
    assert job["internship"] and job["country"] == "IN" and job["apply_by"] == date(2027, 1, 15)
    assert job["private_only"] and job["source"] in match.PRIVATE_SOURCES


def test_the_same_job_again_replaces_the_text_and_another_place_is_another_job(store):
    first = add(store)
    assert add(store, text=POST + "\nKubernetes is required.") == first
    assert [("kubernetes" in job["skills"]) for job in stored()] == [True]
    assert add(store, place="Remote") != first
    assert len(stored()) == 2


@pytest.mark.parametrize(
    ("over", "says"),
    [
        ({"title": " "}, "job title"),
        ({"company": ""}, "company"),
        ({"text": "Python intern wanted"}, "whole post"),
        ({"text": "x" * 50_000}, "too long"),
        ({"link": "javascript:alert(1)"}, "http"),
    ],
)
def test_what_cannot_be_compared_is_refused_and_nothing_is_stored(store, over, says):
    with pytest.raises(ValueError, match=says):
        add(store, **over)
    assert store.partitions("jobs") == []


def test_a_daily_run_that_began_earlier_does_not_lose_it(store):
    with Ingest(store) as running:
        job_id = add(store)
        running.save("razorpay", "greenhouse", FetchResult(ok=True, jobs=[]))
    assert [job["job_id"] for job in stored()] == [job_id]


def test_removing_leaves_the_others(store):
    gone, kept = add(store), add(store, company="Another Made-up Company")
    manual.remove(store, gone)
    assert [job["job_id"] for job in stored()] == [kept]


# --- What to improve -----------------------------------------------------------------------------


def my_advice(text: str = RESUME, **over) -> list[advice.Step]:
    job = {
        "skills": ["python", "docker", "tableau", "excel"], "skills_required": ["python", "docker"],
        "skills_nice": ["tableau", "excel"], "eligibility": "eligible_now", "reasons": ["Open to students"],
        "apply_by": None,
    } | over  # fmt: skip
    read = resume.from_markdown(text) if text else None
    mine = skillset.evaluate(read, GITHUB, {})
    distances = {s.id: 0.0 if s.level == skillset.HAVE else 0.5 for s in mine}
    return advice.steps(job, read, mine, distances, TODAY)


def test_what_is_required_and_missing_comes_first_with_its_gain(buddy_home):
    learn = [
        step for step in my_advice(skills_required=["python", "kubernetes"]) if step.kind == advice.LEARN
    ]
    assert learn[0].title == "Learn Kubernetes" and "requires" in learn[0].detail
    assert learn[0].points > learn[-1].points > 0


def test_the_promised_gain_is_what_the_score_really_does(buddy_home):
    job = {"skills_required": ["python", "docker"], "skills_nice": ["tableau"], "role": "data_analyst"}
    before = match.score_job(job, config.profile(), 5, TODAY, {"python": 0.0})
    found = [s for s in advice.steps(job, None, [], {"python": 0.0}, TODAY) if s.kind == advice.LEARN]
    after = match.score_job(job, config.profile(), 5, TODAY, {"python": 0.0, "docker": 0.0, "tableau": 0.0})
    assert advice.reachable(before.total, found) == pytest.approx(after.total, abs=0.15)


def test_a_skill_that_only_my_code_shows_goes_on_the_resume(buddy_home):
    chosen = {"docker": skillset.HAVE}
    read = resume.from_markdown(RESUME)
    mine = skillset.evaluate(read, GITHUB, {}, chosen)
    job = {"skills_required": ["docker", "excel"], "eligibility": "eligible_now"}
    titles = {s.title: s.detail for s in advice.steps(job, read, mine, {"docker": 0.0, "excel": 0.5}, TODAY)}
    assert "weather-pipeline" in titles["Put Docker on your resume"]
    assert "Learn Docker" not in titles


def test_who_may_apply_and_the_last_date_are_checked_first(buddy_home):
    found = my_advice(
        eligibility="not_eligible",
        reasons=["Needs 5 years of experience"],
        apply_by=TODAY + timedelta(days=1),
    )
    assert [step.kind for step in found[:2]] == [advice.CHECK] * 2
    assert "5 years" in found[0].detail and "tomorrow" in found[1].title


def test_a_thin_resume_gets_plain_advice(buddy_home):
    titles = [step.title for step in my_advice("# Asha Testperson\n\n## Skills\n- Python\n")]
    assert "Add a project" in titles and "Add your email and phone number" in titles
    assert "Add your resume" in [step.title for step in my_advice("")]


# --- The page ------------------------------------------------------------------------------------


@pytest.fixture
def page(buddy_home):
    st.cache_data.clear()
    st.cache_resource.clear()
    from dashboard import check, data

    data.save_resume(RESUME)
    data.ensure_current()
    return check


def test_paste_check_and_remove_on_the_page(page):
    app = page.open_page("views/check_job.py")
    app.text_input[0].set_value("Data Analyst Intern <b>")
    app.text_input[1].set_value("Made-up Foods")
    app.text_area[0].set_value(POST + " [x](javascript:alert(1)) costs $5 and $6")
    next(b for b in app.button if b.label == "Check this job").click().run()
    assert not app.exception
    text = page.rendered_text(app)
    assert "before you apply" in text and "match of 100" in text and "learn docker" in text
    assert all("<b>" not in block.value for block in app.markdown)
    next(b for b in app.button if b.label == "Remove this job").click().run()
    assert not app.exception and "match of 100" not in page.rendered_text(app)


def test_a_mistake_keeps_what_i_typed_and_says_what_is_missing(page):
    app = page.open_page("views/check_job.py")
    app.text_input[0].set_value("Data Analyst Intern")
    next(b for b in app.button if b.label == "Check this job").click().run()
    assert "Fill in the job title and the company" in app.error[0].value
    assert app.text_input[0].value == "Data Analyst Intern"


def test_a_job_outside_my_field_can_still_be_opened_and_fitted(page, store):
    job_id = add(store, title="Shop Assistant", text="Help customers in the shop. " * 10)
    st.cache_resource.clear()
    from dashboard import data

    data.ensure_current()
    key = data.stamp()
    assert data.job(key, job_id) and data.draft(key, job_id, data.me()).printed.pdf
    app = page.open_page("views/jobs.py")
    assert not app.exception


def test_public_mode_shows_nothing_of_it(page, store):
    add(store, company="Secret Made-up Company")
    from dashboard import data

    data.ensure_current()
    assert "secret made-up company" not in page.public_database_text()
    with page.public_mode(True):
        assert "secret made-up" not in page.rendered_text(page.open_page("views/check_job.py"))
