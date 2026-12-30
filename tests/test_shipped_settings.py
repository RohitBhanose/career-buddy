"""What a new user gets before changing anything: no AI calls, and nothing sent on their behalf."""

from __future__ import annotations

from pathlib import Path

import yaml

from career_buddy import config

REPO = Path(__file__).resolve().parents[1]


def test_ai_is_off_until_the_user_adds_a_key(buddy_home):
    assert config.settings()["llm"]["provider"] == "none"
    assert config.settings()["llm"]["daily_call_cap"] == 10


def test_the_user_presses_send(buddy_home):
    assert config.settings()["apply"]["press_send"] is False


def test_the_example_profile_has_every_field_of_the_test_profile():
    example = yaml.safe_load((REPO / "config" / "profile.example.yaml").read_text(encoding="utf-8"))
    tested = yaml.safe_load((REPO / "tests" / "fixtures" / "profile.yaml").read_text(encoding="utf-8"))
    assert set(example) == set(tested)


def test_nothing_is_scheduled_until_the_user_chooses(buddy_home):
    assert config.settings()["daily"] == {"collect": None, "at": "09:00"}
