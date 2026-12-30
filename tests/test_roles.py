"""Role families from job titles and free text."""

from __future__ import annotations

import pytest

from career_buddy import fields
from career_buddy.classify.roles import classify_role, find_roles


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Software Engineer - Payments Platform", "software"),
        ("Software Engineer Intern", "software"),
        ("Software Engineer, Marketing Technology", "software"),
        ("Software Engineer, Machine Learning", "ml_engineer"),
        ("Applied AI Engineer", "ai_llm_engineer"),
        ("GenAI Developer", "ai_llm_engineer"),
        ("LLM Engineer", "ai_llm_engineer"),
        ("Senior Data Engineer", "data_engineer"),
        ("Analytics Engineer", "data_engineer"),
        ("Marketing Data Analyst", "data_analyst"),
        ("Data Scientist, Marketing", "data_scientist"),
        ("Research Scientist", "research_scientist"),
        ("MLOps Engineer", "mlops"),
        ("SDE-2 Backend", "backend"),
        ("Frontend Engineer", "frontend"),
        ("Full Stack Developer", "full_stack"),
        ("Android Developer", "mobile"),
        ("DevOps Engineer", "devops_sre_platform"),
        ("Security Operations Analyst", "security"),
        ("Software Development Engineer in Test", "qa"),
        ("Embedded Software Engineer", "embedded"),
        ("Sales Engineer", "other_tech"),
        ("Solutions Engineer", "other_tech"),
        ("Customer Success Engineer", "other_tech"),
        ("Data Center Technician", "other_tech"),
        ("GTM Engineer", "other_tech"),
        ("Mechanical Engineer", "not_tech"),
        ("Civil Engineer", "not_tech"),
        ("Electrical Engineer", "not_tech"),
        ("Data Entry Operator", "not_tech"),
        ("Security Guard", "not_tech"),
        ("Product Manager", "not_tech"),
        ("Recruiter, Engineering", "not_tech"),
        ("Account Executive, AI", "not_tech"),
        ("Quality Engineer - Manufacturing", "not_tech"),
    ],
)
def test_title_decides(title, role):
    found, reason = classify_role(title)
    assert found == role
    assert found in {*fields.roles(), fields.OUTSIDE} and reason


def test_business_analyst_depends_on_the_description():
    assert classify_role("Business Analyst")[0] == "not_tech"
    assert classify_role("Business Analyst", "Write SQL and build dashboards")[0] == "data_analyst"


def test_general_engineering_title_uses_description_and_department():
    assert classify_role("Graduate Engineer Trainee", "You will write Python code")[0] == "software"
    assert classify_role("Engineer II", department="Engineering")[0] == "software"
    assert classify_role("Graduate Engineer Trainee", "Work on the shop floor with AutoCAD")[0] == "not_tech"


def test_roles_in_a_hiring_post():
    post = "Acme | Backend, iOS | Remote\nWe also need ML engineers, a DevOps person and a founding engineer."
    assert find_roles(post) == {"backend", "mobile", "ml_engineer", "devops_sre_platform", "software"}


def test_a_stack_description_is_not_a_role():
    assert find_roles("Our backend is written in Go and the mobile app is popular.") == set()
