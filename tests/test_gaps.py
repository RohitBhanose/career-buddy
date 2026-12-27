"""Skill gaps: the formula, the minimum sample and what is counted."""

from __future__ import annotations

from types import SimpleNamespace

from test_match import posting, seed

from career_buddy import config
from career_buddy.coach import gaps
from career_buddy.storage import rebuild as rb


def found(store, rows, trends=None):
    seed(store, rows)
    with rb.memory_db(store) as db:
        return {gap.skill: gap for gap in gaps.skill_gaps(db, config.profile(), trends)}


def ten_postings():
    """Six ask for Spark, four for SQL, all for Python."""
    return [posting(n, skills_required=["python", "spark" if n < 6 else "sql"]) for n in range(10)]


def test_score_is_share_times_distance(store):
    result = found(store, ten_postings())
    assert result["spark"].score == 0.6  # 6 of 10, missing
    assert result["sql"].score == 0.2  # 4 of 10, learning = half
    assert "python" not in result  # already known
    assert (result["spark"].postings, result["spark"].total) == (6, 10)
    assert len(result["spark"].examples) == 3
    assert all(url.startswith("https://") for _, _, url in result["spark"].examples)


def test_a_rising_skill_gets_a_small_boost(store):
    rising = [SimpleNamespace(entity_type="skill", entity="spark", call="Rising")]
    result = found(store, ten_postings(), rising)
    assert result["spark"].rising and result["spark"].score == round(0.6 * gaps.RISING_BOOST, 4)
    assert not result["sql"].rising


def test_fewer_than_ten_postings_gives_no_gaps(store):
    assert found(store, ten_postings()[:9]) == {}


def test_only_open_to_me_postings_in_my_roles_count_and_copies_count_once(store):
    rows = [*ten_postings()]
    rows.append(posting(20, eligibility="not_eligible", skills_required=["kafka"]))
    rows.append(posting(21, role="frontend", skills_required=["kafka"]))
    rows.append(posting(22, eligibility="eligible_later", skills_required=["airflow"]))
    rows += [
        posting(30 + n, title="Data Intern", location=city, skills_required=["dbt"])
        for n, city in enumerate(("Pune", "Chennai", "Mumbai"))
    ]
    result = found(store, rows)
    assert "kafka" not in result
    assert result["airflow"].postings == 1
    assert result["dbt"].postings == 1
    assert result["airflow"].total == 12


def test_broad_words_are_not_recommended_as_skills(store):
    rows = [posting(n, skills_required=["agile", "data_science", "docker"]) for n in range(10)]
    assert set(found(store, rows)) == {"docker"}
