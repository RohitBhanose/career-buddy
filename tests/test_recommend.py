"""The weekly skill and three jobs."""

from __future__ import annotations

from datetime import date

from test_match import posting, score

from career_buddy import config
from career_buddy.classify import skills
from career_buddy.coach import match, recommend
from career_buddy.coach.gaps import Gap


def gap(skill):
    return Gap(skill, skill, 5, 12, 1.0, False, 0.4, [])


def item(number, **changes):
    job = posting(number, **changes)
    return match.ScoredJob(job, score(job))


def test_learning_plans_cover_at_least_40_known_skills_with_checked_links(buddy_home):
    plans = recommend.learning_plans()
    assert len(plans) >= 40
    assert set(plans) <= set(skills.all_skills())
    for plan in plans.values():
        assert plan["docs_url"].startswith("https://")
        assert isinstance(plan["checked_at"], date)
        assert all(plan[field] for field in ("learn", "build", "done"))
    assert sum(plan["status"] == 200 for plan in plans.values()) >= 40


def test_weekly_skill_is_the_biggest_gap_sized_to_my_hours(buddy_home):
    plan = recommend.weekly_skill([gap("spark"), gap("airflow")], config.profile())
    assert plan.gap.skill == "spark"
    assert plan.hours == config.profile()["study_hours_per_week"]
    assert plan.reading_hours + plan.building_hours + plan.checking_hours == plan.hours


def test_a_skill_without_a_checked_link_is_never_recommended(buddy_home, monkeypatch):
    plans = recommend.learning_plans()
    broken = plans | {"spark": plans["spark"] | {"status": 404}}
    monkeypatch.setattr(recommend, "learning_plans", lambda: broken)
    assert recommend.weekly_skill([gap("spark"), gap("airflow")], config.profile()).gap.skill == "airflow"
    assert recommend.weekly_skill([gap("spark")], config.profile()) is None
    assert recommend.weekly_skill([], config.profile()) is None


def test_three_jobs_are_spread_across_companies(buddy_home):
    ranked = [item(n) for n in range(3)] + [item(3, company_id="beta"), item(4, company_id="gamma")]
    picks = recommend.three_jobs(ranked, [])
    assert [pick.job["company_id"] for pick, _ in picks] == ["acme", "beta", "gamma"]
    assert all("score" in reason and "Python" in reason for _, reason in picks)


def test_no_more_than_two_from_one_company_even_when_there_is_nothing_else(buddy_home):
    assert len(recommend.three_jobs([item(n) for n in range(5)], [])) == 2
    assert recommend.three_jobs([], []) == []


def test_jobs_already_applied_to_are_skipped_but_saved_ones_are_not(buddy_home):
    first, second = item(1), item(2, company_id="beta")
    row = {"job_id": first.job["job_id"], "url": None, "company_name": "Acme", "title": first.job["title"]}
    applied = recommend.three_jobs([first, second], [row | {"status": "applied"}])
    assert [pick.job["company_id"] for pick, _ in applied] == ["beta"]
    saved = recommend.three_jobs([first, second], [row | {"status": "saved"}])
    assert len(saved) == 2
