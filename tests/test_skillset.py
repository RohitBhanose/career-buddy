"""Judging my skills from the resume and GitHub, and saving the result to the profile."""

from __future__ import annotations

import httpx
import pytest
import yaml
from made_up_me import GITHUB, RESUME

from career_buddy import config
from career_buddy.http import PoliteClient
from career_buddy.me import github, resume, skillset, vault

PROFILE = {"skills_known": ["python"], "skills_learning": ["sql", "machine learning"]}


def levels(**chosen: str) -> dict[str, skillset.Skill]:
    return {s.id: s for s in skillset.evaluate(resume.from_markdown(RESUME), GITHUB, PROFILE, chosen)}


def test_a_skill_needs_real_use_and_a_second_place():
    found = levels()
    assert found["sql"].level == skillset.HAVE  # a job, a project and the skills list
    assert found["excel"].level == skillset.LEARNING  # only listed
    assert found["airflow"].level == skillset.LEARNING  # one repository only
    assert found["docker"].level == skillset.HAVE  # two repositories
    assert "kafka" not in found


def test_my_old_profile_stays_when_nothing_else_is_known():
    skill = levels()["machine_learning"]
    assert skill.level == skillset.LEARNING
    assert skill.proofs[0].kind == "profile"


def test_my_own_answer_wins():
    found = levels(excel=skillset.HAVE, java=skillset.NOT_MINE)
    assert found["excel"].level == skillset.HAVE and found["excel"].chosen
    assert found["java"].level == skillset.NOT_MINE


def test_choices_are_kept_and_can_be_undone(buddy_home):
    skillset.choose("excel", skillset.HAVE)
    assert skillset.choices() == {"excel": "have"}
    skillset.choose("excel", None)
    assert skillset.choices() == {}
    with pytest.raises(ValueError, match="level must be"):
        skillset.choose("excel", "expert")


def test_only_the_skill_lines_of_the_profile_change(buddy_home):
    path = buddy_home / "config" / "profile.yaml"
    before = path.read_text(encoding="utf-8").splitlines()
    assert skillset.save_to_profile(levels().values())
    after = path.read_text(encoding="utf-8").splitlines()
    profile = config.profile()
    assert {"python", "sql", "docker"} <= set(profile["skills_known"])
    assert "excel" in profile["skills_learning"]
    assert not {"skills_known", "skills_learning"} & set(profile["defaults_to_confirm"])
    untouched = [line for line in before if "skills_" not in line]
    assert [line for line in after if "skills_" not in line] == untouched
    assert not skillset.save_to_profile(levels().values())


def test_a_profile_written_as_a_list_is_also_replaced(buddy_home):
    path = buddy_home / "config" / "profile.yaml"
    path.write_text(
        "name: A\nskills_known:\n  - python\n  - java\nskills_learning: []\ncity: null\n", encoding="utf-8"
    )
    skillset.save_to_profile([skillset.Skill("sql", skillset.HAVE, ())])
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == {
        "name": "A", "skills_known": ["sql"], "skills_learning": [], "city": None,
    }  # fmt: skip


def test_standing_counts_a_title_once_per_company_and_needs_enough_postings():
    def job(number: int, company: str = "", **over) -> dict:
        return {"company_id": company or f"c{number}", "title": "Data Intern", "location": "", "role": "data_engineer",
                "eligibility": "eligible_now", "skills_required": ["sql", "kafka"]} | over  # fmt: skip

    jobs = [job(n) for n in range(5)] + [job(9, "c1"), job(10, eligibility="not_eligible")]
    first, second = skillset.standing(jobs, ["data_engineer", "ml_engineer"], {"sql": skillset.HAVE})
    assert first.postings == 5 and first.have == 1
    assert first.asked == (("kafka", 5, None), ("sql", 5, "have"))
    assert (second.postings, second.asked) == (0, ())
    assert skillset.standing(jobs[:4], ["data_engineer"], {})[0].asked == ()


# --- GitHub --------------------------------------------------------------------------------------


def fake_github(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/users/asha-testperson/repos":
        repo = {"name": "loader", "full_name": "asha-testperson/loader", "fork": False, "size": 10, "topics": ["etl"],
                "html_url": "https://github.com/asha-testperson/loader", "default_branch": "main", "description": None}  # fmt: skip
        return httpx.Response(200, json=[repo, repo | {"name": "copied", "fork": True}])
    if path.endswith("/languages"):
        return httpx.Response(200, json={"Python": 9000, "Shell": 20})
    if "/git/trees/" in path:
        names = [
            "Dockerfile",
            "app.py",
            "requirements.txt",
            "README.md",
            "node_modules/x/app.py",
            "q/report.sql",
        ]
        return httpx.Response(200, json={"tree": [{"type": "blob", "path": name} for name in names]})
    files = {
        "app.py": "import os\nfrom sklearn import svm\nimport pandas as pd\n",
        "requirements.txt": "psycopg2-binary==2.9\n# airflow later\n",
        "README.md": "# Loader\n\n![badge](x)\n\nLoads shop files into a database every night. Uses Kafka.\n",
    }
    return httpx.Response(200, text=files.get(path.rsplit("/", 1)[-1], ""))


def read_fake(handler, name: str = "asha-testperson") -> dict:
    return github.read(name, PoliteClient(httpx.MockTransport(handler), sleep=lambda _: None))


def test_repositories_are_read_with_the_proof_of_each_skill(buddy_home):
    found = read_fake(fake_github, "https://github.com/asha-testperson/loader")
    assert (found["own"], found["forks"]) == (1, 1)
    repo = found["repos"][0]
    assert repo["proof"] == {
        "python": "100% of the code is Python",
        "docker": "the file Dockerfile",
        "sql": "the file q/report.sql",
        "scikit_learn": "app.py imports sklearn",
        "pandas": "app.py imports pandas",
        "postgresql": "requirements.txt lists psycopg2-binary",
    }
    assert repo["description"] == "Loads shop files into a database every night."
    assert "kafka" in repo["mentioned"]


@pytest.mark.parametrize(("status", "words"), [(404, "no user called"), (403, "60 requests an hour")])
def test_github_problems_are_explained(buddy_home, status, words):
    with pytest.raises(github.GitHubProblem, match=words):
        read_fake(lambda request: httpx.Response(status))


def test_a_name_that_is_not_a_github_user_is_refused():
    with pytest.raises(github.GitHubProblem):
        github.username("not a name!")
    assert github.username("@asha-testperson") == "asha-testperson"


def test_private_files_are_out_of_reach_in_public_mode(buddy_home, monkeypatch):
    vault.write_json("details.json", {"name": "A"})
    monkeypatch.setenv("PUBLIC_MODE", "1")
    with pytest.raises(PermissionError):
        vault.read_json("details.json")
