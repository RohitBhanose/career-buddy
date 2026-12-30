"""The year of study, and what it changes: the same post read for different students."""

from __future__ import annotations

from datetime import date

import pytest

from career_buddy import config, student
from career_buddy.classify import assist
from career_buddy.classify.eligibility import decide
from career_buddy.classify.pipeline import method_version
from career_buddy.classify.requirements import extract

TODAY = date(2026, 12, 30)


@pytest.mark.parametrize(
    ("level", "years", "graduation", "today", "expected"),
    [
        ("bachelors", 4, 2029, TODAY, (2, False)),
        ("bachelors", 4, 2029, date(2027, 6, 30), (2, False)),
        ("bachelors", 4, 2029, date(2027, 7, 1), (3, False)),  # moves on by itself
        ("bachelors", 4, 2027, TODAY, (4, False)),
        ("bachelors", 3, 2027, TODAY, (3, False)),
        ("bachelors", 4, 2026, TODAY, (4, True)),
        ("masters", None, 2028, TODAY, (1, False)),
        ("bachelors", None, 2033, TODAY, (1, False)),  # not started yet counts as the first year
    ],
)
def test_the_year_comes_from_the_graduation_year(level, years, graduation, today, expected):
    me = student.stage({"degree_level": level, "course_years": years, "graduation_year": graduation}, today)
    assert (me.year, me.graduated) == expected


def test_an_unknown_level_is_refused():
    with pytest.raises(ValueError, match="degree_level"):
        student.stage({"degree_level": "wizard", "graduation_year": 2029}, TODAY)


@pytest.fixture
def judge(buddy_home):
    def run(description, title="Software Intern", **mine):
        job = {
            "title": title,
            "description": description,
            "location": "Bengaluru",
            "country": None,
            "remote": None,
        }
        return decide(job, extract(title, description, today=TODAY), config.profile() | mine, TODAY)

    return run


FIRST, SECOND, FINAL, GRADUATE = (
    {"graduation_year": year} for year in (2030, 2029, 2027, 2026)
)  # fmt: skip


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Open to students of any year of study.", ("eligible_now", "eligible_now", "eligible_now", "not_eligible")),
        ("For final year engineering students.", ("eligible_later", "eligible_later", "eligible_now", "not_eligible")),
        ("For 2nd year B.Tech students.", ("eligible_later", "eligible_now", "not_eligible", "not_eligible")),
        ("Open to 3rd year students and above in engineering.", ("eligible_later", "eligible_later", "eligible_now", "not_eligible")),
        ("Final year students are not eligible. Open to second year students.", ("eligible_later", "eligible_now", "not_eligible", "not_eligible")),
        ("For the batch of 2027.", ("eligible_later", "eligible_later", "eligible_now", "not_eligible")),
        ("For recent graduates.", ("eligible_later", "eligible_later", "eligible_later", "eligible_now")),
        ("Allowed: B.Tech 3rd year, final years and pass out students.", ("eligible_later", "eligible_later", "eligible_now", "unclear")),
        ("You will build tools.", ("unclear", "unclear", "unclear", "unclear")),
    ],
)  # fmt: skip
def test_an_internship_is_read_for_each_student(judge, description, expected):
    found = tuple(judge(description, **mine).eligibility for mine in (FIRST, SECOND, FINAL, GRADUATE))
    assert found == expected


def test_jobs_open_when_the_degree_is_done(judge):
    entry = "0-1 years of experience."
    assert judge(entry, "Software Engineer", **FINAL).eligibility == "eligible_later"
    assert judge(entry, "Software Engineer", **GRADUATE).eligibility == "eligible_now"
    batch = "We are hiring the 2027 batch."
    assert judge(batch, "Software Engineer", **FINAL).eligibility == "eligible_now"
    assert judge(batch, "Software Engineer", **SECOND).eligibility == "eligible_later"
    assert judge(batch, "Software Engineer", **GRADUATE).eligibility == "not_eligible"


def test_a_masters_student_may_take_what_asks_for_a_masters(judge):
    mine = {"degree_level": "masters", "course_years": 2, "graduation_year": 2027}
    text = "Currently pursuing a Master's degree in Computer Science."
    assert judge(text, **mine).eligibility == "eligible_now"
    assert judge(text).eligibility == "not_eligible"
    assert judge("Needs a PhD in Computer Science.", **mine).eligibility == "not_eligible"
    assert judge("For 2nd year B.Tech students.", **mine | {"graduation_year": 2028}).eligibility == "unclear"


def test_labels_are_redone_when_a_new_year_of_study_starts(buddy_home):
    assert method_version(today=date(2027, 6, 30)) == method_version(today=TODAY)
    assert method_version(today=date(2027, 7, 1)) != method_version(today=TODAY)


def test_the_question_to_claude_describes_the_student_and_nothing_personal(buddy_home):
    mine = config.profile() | {"name": "Zzname", "city": "Zzcity"}
    text = assist.instructions(mine, TODAY)
    assert text.startswith(
        "Decide whether a second-year B.Tech Computer Science student in India, graduating in 2029, can apply "
        "for this job. They can only work in India or remotely. eligible_now: an internship open to them today. "
        "eligible_later: for final-year students or graduates. not_eligible: needs a Master's or PhD"
    )
    assert "Zz" not in text
    graduate = assist.instructions(mine | GRADUATE, TODAY)
    assert "graduated in 2026" in graduate and "only for people still studying" in graduate
    masters = assist.instructions(mine | {"degree_level": "masters", "course": "MCA"}, TODAY)
    assert "needs a PhD" in masters and "Master's or" not in masters
