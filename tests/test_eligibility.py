"""Whether the student can apply: a 2nd-year B.Tech graduating in 2029, in India or remote."""

from datetime import date

import pytest

from career_buddy import config
from career_buddy.classify.eligibility import decide
from career_buddy.classify.requirements import extract

TODAY = date(2026, 12, 27)
UG = "Requirements:\n- Currently pursuing a Bachelor's degree in Computer Science."


@pytest.fixture
def judge(buddy_home):
    def run(title, description="", location="Bengaluru", **extra):
        job = {"title": title, "description": description, "location": location, "country": None,
               "remote": None} | extra  # fmt: skip
        needs = extract(title, description, today=TODAY)
        return decide(job, needs, config.profile(), TODAY)

    return run


@pytest.mark.parametrize(
    ("title", "description", "expected"),
    [
        ("Software Engineering Intern", UG, "eligible_now"),
        ("Software Intern", "Open to students of any year of study.", "eligible_now"),
        ("Data Intern", "For 2nd and 3rd year students.", "eligible_now"),
        ("SDE Intern", "For the batch of 2029.", "eligible_now"),
        ("ML Intern", "Pursuing a BS/MS/PhD in CS.", "eligible_now"),
        ("Software Intern", "You are in your final year of college.", "eligible_later"),
        ("SDE Intern - 2027 Batch", UG, "eligible_later"),
        ("Software Intern", "Expected graduation between December 2026 and June 2028.", "eligible_later"),
        ("Software Intern", "For recent graduates.", "eligible_later"),
        ("New Grad Software Engineer", "", "eligible_later"),
        ("Software Engineer", "0-1 years of experience.", "eligible_later"),
        ("Engineer II", "0-1 years of experience.", "not_eligible"),
        ("React Intern", UG + "\nExperience : 3Months - 1year", "eligible_now"),
        ("Design Intern", "Design students and freshers can apply.", "eligible_now"),
        ("Quant Intern", "Students or recent graduates are welcome.", "eligible_now"),
        ("Data Intern", "Eligibility:\n- Graduate / Post Graduate (IT)", "eligible_later"),
        ("ML Trainee", "Education: B. Tech, MCA - must have", "eligible_later"),
        (
            "India Intern",
            "Candidates currently pursuing a Bachelor's degree are not eligible.",
            "eligible_later",
        ),
        ("Talent Intern", "Current college students are not eligible.", "eligible_later"),
        ("Platform Specialist", "This role is ideal for experienced engineers.", "not_eligible"),
        ("Graduate Engineer Trainee", UG, "eligible_later"),
        ("Software Engineer", "- 2+ years of experience", "not_eligible"),
        ("Senior Software Engineer", "", "not_eligible"),
        ("Software Engineer II", "", "not_eligible"),
        ("Product Manager", "", "not_eligible"),
        ("Senior Sales Manager", "0-2 years of experience.", "not_eligible"),
        ("Director of Data", "1 year of experience.", "not_eligible"),
        ("Sales Manager", "0-2 years of experience.", "not_eligible"),
        ("Sales Manager", "Freshers can apply. 0-2 years of experience.", "not_eligible"),
        ("Associate Manager, Analytics", "1 year of experience.", "not_eligible"),
        ("BITS Pilani - Software Engineering Intern", UG, "not_eligible"),
        ("Software Intern", UG + "\nOnly students of IIT Delhi.", "not_eligible"),
        ("Software Intern", UG + "\nIIT or NIT students preferred.", "eligible_now"),
        ("Team Lead / Assistant Manager", "1-2 years of experience.", "not_eligible"),
        ("Campus Ambassador (Student Program)", "For students of any year of study.", "eligible_now"),
        ("Research Intern", "Currently pursuing a PhD in AI.", "not_eligible"),
        ("Research Intern", "Must be enrolled in a Master's programme.", "not_eligible"),
        ("Software Intern", "- 3+ years of industry experience", "not_eligible"),
        ("Software Intern", "", "unclear"),
        ("Software Intern", "We build payments software. Join us.", "unclear"),
        ("Software Engineer", "", "unclear"),
        ("Software Engineer", "We value curiosity.", "unclear"),
        ("Software Intern", "Bachelor's degree in CS.", "unclear"),
    ],
)
def test_stage_and_blocks(judge, title, description, expected):
    assert judge(title, description).eligibility == expected


@pytest.mark.parametrize(
    ("location", "extra", "eligibility", "fit"),
    [
        ("Bangalore, India", {}, "eligible_now", "profile_city"),
        ("Gurugram", {}, "eligible_now", "profile_city"),
        ("Kolkata; Pune", {}, "eligible_now", "profile_city"),
        ("San Francisco, CA | Hyderabad", {}, "eligible_now", "profile_city"),
        ("Jaipur, India", {}, "not_eligible", "other_india_city"),
        ("Remote - India", {}, "eligible_now", "remote"),
        ("Remote (APAC)", {}, "eligible_now", "remote"),
        ("Remote - Worldwide", {}, "eligible_now", "remote"),
        ("Remote", {"country": "IN"}, "eligible_now", "remote"),
        ("Remote - US", {}, "not_eligible", "remote_elsewhere"),
        ("Remote - EMEA", {}, "not_eligible", "remote_elsewhere"),
        ("Remote", {}, "unclear", "remote_unclear"),
        ("India", {}, "unclear", "india_city_unstated"),
        ("", {}, "unclear", "unknown"),
        ("London, UK", {}, "not_eligible", "abroad"),
        ("Europe", {}, "not_eligible", "abroad"),
        ("Hybrid - New York, NY", {"remote": True}, "not_eligible", "abroad"),
        ("Remote - India; Japan, Nepal and 3 more", {}, "eligible_now", "remote"),
        ("Sanand, GJ, India", {}, "not_eligible", "other_india_city"),
        ("Andhra Pradesh, India", {}, "not_eligible", "other_india_city"),
        ("Aligarh, Uttar Pradesh", {"country": "IN"}, "not_eligible", "other_india_city"),
        ("Karnataka, India", {}, "unclear", "india_city_unstated"),
        ("Home Based - EMEA", {}, "not_eligible", "remote_elsewhere"),
        ("Home based - Worldwide", {}, "eligible_now", "remote"),
    ],
)
def test_location(judge, location, extra, eligibility, fit):
    decision = judge("Software Intern", UG, location=location, **extra)
    assert (decision.eligibility, decision.location_fit) == (eligibility, fit)


def test_remote_with_no_region_needs_the_words_anywhere(judge):
    decision = judge("Software Intern", UG + "\nWork from anywhere.", location="Remote")
    assert decision.eligibility == "eligible_now"


def test_city_named_only_in_the_description(judge):
    decision = judge("Software Intern", UG + "\nLocation: Chennai", location="India")
    assert decision.location_fit == "profile_city"


def test_sponsorship_opens_a_job_abroad(judge):
    decision = judge("Software Intern", UG + "\nVisa sponsorship is available.", location="Berlin, Germany")
    assert (decision.eligibility, decision.location_fit) == ("eligible_now", "sponsored_abroad")


def test_right_to_work_elsewhere_blocks_a_remote_job(judge):
    text = UG + "\nYou must be authorized to work in the United States."
    decision = judge("Software Intern", text, location="Remote")
    assert decision.eligibility == "not_eligible"
    assert decision.missing_one == "permission to work in US"


def test_full_time_trainee_is_a_job_not_an_internship(judge):
    decision = judge("FE Trainee", "Basic React experience.", employment_type="Full Time / Entry-level")
    assert decision.eligibility == "eligible_later"


@pytest.mark.parametrize(
    ("title", "description", "location", "missing"),
    [
        ("Software Intern", UG, "Jaipur", "Jaipur"),
        ("Software Engineer", "- 3+ years of experience", "Pune", "3+ years of experience"),
        ("Senior Engineer", "- 5+ years of experience", "Pune", "5+ years of experience"),
        ("Software Engineer", "0-1 years of experience", "Pune", "a completed degree"),
        ("Senior Engineer", "", "London", None),  # two things stand in the way
        ("Software Intern", UG, "Pune", None),
        ("Software Intern", "", "Pune", None),
    ],
)
def test_missing_one(judge, title, description, location, missing):
    assert judge(title, description, location=location).missing_one == missing


def test_passed_deadline_is_not_eligible_now(judge):
    decision = judge("Software Intern", UG, deadline=date(2026, 12, 1))
    assert decision.eligibility == "unclear"
    assert "2026-12-01" in decision.reasons[0]


def test_reasons_quote_the_post(judge):
    decision = judge("Software Engineer", "- 4+ years of experience with Java")
    assert any('"4+ years of experience with Java"' in reason for reason in decision.reasons)
    assert any("Bengaluru" in reason for reason in decision.reasons)


@pytest.mark.parametrize(
    "description",
    [
        "This internship is not open to first and second year students.",
        "We do not accept second year students. Open to third year students.",
        "2nd year students are not eligible.",
        "First and second year students need not apply.",
        "Open to all engineering students except second year students.",
    ],
)
def test_a_post_that_turns_second_years_away_is_not_an_invitation(judge, description):
    decision = judge("Software Intern", description)
    assert (decision.eligibility, decision.missing_one) == (
        "eligible_later",
        "being in a later year of study",
    )


def test_turning_final_years_away_says_nothing_against_me(judge):
    text = "Final year students are not eligible. Open to second year students."
    assert judge("Software Intern", text).eligibility == "eligible_now"
