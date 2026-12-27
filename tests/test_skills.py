"""Skill matching: the dictionary itself and the context rules for ambiguous names."""

from __future__ import annotations

import time

import pytest

from career_buddy.classify import skills


def test_dictionary_is_large_and_well_formed():
    entries = skills.all_skills()
    categories = {
        "language", "data", "ml", "ai_llm", "cloud", "devops", "backend", "frontend", "mobile",
        "database", "security", "testing", "embedded", "tools", "concept",
    }  # fmt: skip
    assert len(entries) >= 150
    assert all(skill_id == skill_id.lower() for skill_id in entries)
    assert {entry["category"] for entry in entries.values()} == categories


@pytest.mark.parametrize(
    ("text", "skill_id"),
    [("python", "python"), ("SQL", "sql"), ("Machine  Learning", "machine_learning"), ("k8s", "kubernetes")],
)
def test_resolve_names_and_aliases(text, skill_id):
    assert skills.resolve(text) == skill_id


def test_resolve_unknown_name():
    assert skills.resolve("juggling") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Strong C/C++ and C# skills", {"c", "cpp", "csharp"}),
        ("Analysis in Python or R.", {"python", "r"}),
        ("We write services in Go.", {"go"}),
        ("Stack: Python, Go, Rust", {"python", "go", "rust"}),
        ("Proficient in Excel and SQL", {"excel", "sql"}),
        ("Pipelines in Apache Spark and Airflow", {"spark", "airflow"}),
        ("Experience with React and Node.js", {"react", "nodejs"}),
        ("Build REST APIs", {"rest_api"}),
        ("Spring Boot microservices in Java", {"spring", "microservices", "java"}),
        ("AI/ML with PyTorch", {"machine_learning", "pytorch"}),
    ],
)
def test_finds_skills(text, expected):
    assert set(skills.find_skills(text)) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Our R&D team in Bengaluru",
        "Meet the C-level leaders after our Series C round",
        "Series A, B and C funding. We offer vitamin C.",
        "Own our go to market plan and go above and beyond",
        "Go and see the world",
        "We spark creativity and you will excel at teamwork and excel in a fast pace",
        "React to incidents quickly and express your ideas",
        "Act with swift action and enjoy the rest of your day",
        "We are a SaaS company with less bureaucracy",
        "Improve airflow in the cooling ducts",
        "Apply at https://jobs.example.com/python or mail hr@ruby.example",
    ],
)
def test_ordinary_words_are_not_skills(text):
    assert skills.find_skills(text) == []


def test_a_company_describing_itself_is_not_asking_for_its_product():
    about = "At Snowflake we move fast. Snowflake is the data cloud."
    assert "snowflake" not in skills.find_skills(about)
    assert "snowflake" in skills.find_skills(about + " You have experience with Snowflake and dbt.")
    assert "snowflake" in skills.find_skills("Warehouses such as Snowflake or BigQuery")


def test_nice_to_have_section_and_inline_phrases():
    description = """Requirements:
- Python
- SQL
Nice to have:
- Kafka
- Python
Benefits
- Free Docker stickers
Redis is a plus. Java is required."""
    required, nice = skills.split_required(description)
    assert required == ["docker", "java", "python", "sql"]
    assert nice == ["kafka", "redis"]  # Python is also required, so it is not repeated here


def test_preferred_heading_ends_at_the_next_heading():
    description = "Preferred Qualifications\nExperience with Spark is welcome\nResponsibilities:\nWrite SQL"
    assert skills.split_required(description) == (["sql"], ["spark"])


def test_a_list_item_without_its_bullet_does_not_end_the_optional_section():
    text = "Preferred Skills:\n- Sales background\nFamiliarity with business classes (makers, sellers).\n- Python"
    assert skills.split_required(text) == ([], ["python"])
    after = "Preferred Skills:\n- Kafka\nYou will write Python every day.\nApply soon."
    assert skills.split_required(after) == (["python"], ["kafka"])


def test_one_line_nice_to_have():
    required, nice = skills.split_required("We need Python.\nNice to have: Kafka, Redis\nAlso SQL.")
    assert (required, nice) == (["python", "sql"], ["kafka", "redis"])


def test_empty_text():
    assert skills.split_required("") == ([], [])


def test_long_descriptions_are_fast():
    line = "We build Python services on AWS. You will react to incidents and work with our team.\n"
    text = (line * 70)[:6000]

    def seconds_per_call() -> float:
        started = time.perf_counter()
        for _ in range(40):
            skills.split_required(text)
        return (time.perf_counter() - started) / 40

    # 15,000 such descriptions must take about two minutes, which is 8 ms each.
    # The best of five batches, so that other programs on the machine do not decide the result.
    assert min(seconds_per_call() for _ in range(5)) < 0.008
