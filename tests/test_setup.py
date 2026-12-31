"""The setup: from no profile to a first list, and changing the answers later."""

from __future__ import annotations

import os
import sys
import time
import types
from datetime import date
from pathlib import Path

import pytest
import yaml
from made_up_me import RESUME

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st
from streamlit.testing.v1 import AppTest

from career_buddy import background, clock, config, fields, llm_usage, pipeline, schedule
from career_buddy.apply import forms
from career_buddy.classify import pipeline as classifier
from career_buddy.me import profile, skillset, vault
from career_buddy.sources import mailbox
from career_buddy.storage.store import Store
from dashboard import check, data, ui

REPO = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 30)
STUDIES = ("B.Tech", "Information Technology", "Data Science", 4, 2027)


@pytest.fixture(autouse=True)
def fresh_caches():
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture
def newcomer(buddy_home):
    """A project folder as it is after a download: no profile, no jobs, AI off."""
    profile.path().unlink()
    config.choose_setting("llm", provider="none")
    companies = buddy_home / "config" / "fields" / "computing" / "companies.yaml"
    found = yaml.safe_load(companies.read_text(encoding="utf-8"))
    found["companies"] = [c for c in found["companies"] if c["id"] in ("razorpay", "stripe")]
    companies.write_text(yaml.safe_dump(found), encoding="utf-8")
    return buddy_home


def app() -> AppTest:
    return AppTest.from_file(check.APP, default_timeout=check.TIMEOUT).run()


def press(page: AppTest, label: str) -> AppTest:
    return next(b for b in page.button if b.label == label).click().run()


# --- The profile file ----------------------------------------------------------------------------


def test_every_choice_can_be_used(buddy_home):
    for about in fields.packs().values():
        for roles in (*about["fields"].values(), *about["specializations"].values()):
            assert roles and set(roles) <= set(about["roles"]), about["name"]
    names = {name for about in fields.packs().values() for name in about["fields"]}
    for degree in profile.degrees().values():
        assert degree["level"] in ("bachelors", "masters", "phd")
        assert degree.get("field", "Computer Science") in names


def test_a_new_profile_has_every_field_and_reads_back_the_same(newcomer):
    values = profile.studies(*STUDIES)
    profile.save(values)
    written = config.profile()
    tested = yaml.safe_load((REPO / "tests/fixtures/profile.yaml").read_text(encoding="utf-8"))
    assert set(written) == set(tested)
    assert {key: written[key] for key in values} == values
    assert written["degree"] == "B.Tech Information Technology, Data Science"
    assert written["preferred_roles"] == ["data_scientist", "data_analyst", "data_engineer", "ml_engineer"]
    assert written["skills_known"] == written["skills_learning"] == []  # nothing is claimed for anybody


def test_a_degree_with_one_field_does_not_repeat_it(newcomer):
    values = profile.studies("MCA", None, None, 2, 2027)
    assert (values["degree"], values["field"], values["degree_level"]) == (
        "MCA", "Computer Applications", "masters",
    )  # fmt: skip
    assert "Computer Applications" not in profile.fields()


@pytest.mark.parametrize(
    ("answers", "problem"),
    [
        ((None, "Computer Science", None, 4, 2027), "degree"),
        (("B.Tech", None, None, 4, 2027), "field"),
        (("B.Tech", "Computer Science", None, 4, None), "year you finish"),
        (("B.Tech", "Computer Science", None, 9, 2027), "between 1 and 8"),
    ],
)
def test_missing_studies_are_asked_for(buddy_home, answers, problem):
    with pytest.raises(ValueError, match=problem):
        profile.studies(*answers)


def test_missing_wishes_are_asked_for():
    with pytest.raises(ValueError, match="role"):
        profile.wishes([], ["Pune"], True, [], 5)
    with pytest.raises(ValueError, match="city"):
        profile.wishes(["backend"], [], False, [], 5)
    assert profile.wishes(["backend"], [], True, ["GB"], 5)["work_authorisation"] == ["IN", "GB"]


def test_a_change_keeps_comments_and_everything_else(buddy_home):
    before = profile.path().read_text(encoding="utf-8")
    assert profile.save({"graduation_year": 2028, "onsite_cities": ["Pune"], "preferred_roles": ["qa"]})
    after = profile.path().read_text(encoding="utf-8")
    assert "# A made-up student for the tests" in after and "name: Student\n" in after
    assert "graduation_year: 2028\n" in after and "preferred_roles: [qa]\n" in after
    old, new = yaml.safe_load(before), config.profile()
    changed = {"graduation_year", "onsite_cities", "preferred_roles", "defaults_to_confirm"}
    assert {key for key in old if old[key] != new[key]} == changed
    assert not {"onsite_cities", "preferred_roles"} & set(new["defaults_to_confirm"])
    assert vault.read_text(profile.COPY) == before
    assert not profile.save({"graduation_year": 2028})  # nothing new, nothing written


def test_a_layout_that_cannot_be_changed_is_left_alone(buddy_home):
    text = (
        profile.path().read_text(encoding="utf-8").replace("open_to_remote: true", "open_to_remote:\n  true")
    )
    profile.path().write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="by hand"):
        profile.save({"open_to_remote": False})
    assert profile.path().read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    ("graduation", "words"),
    [
        (2029, "year 2 of 4. In July 2027"),
        (2027, "final year, and graduate by July 2027"),
        (2026, "graduated"),
    ],
)
def test_the_dates_are_said_back(graduation, words):
    mine = {"degree_level": "bachelors", "course_years": 4, "graduation_year": graduation}
    assert words in profile.stage_words(mine, TODAY)


# --- Keys and settings ---------------------------------------------------------------------------


def test_a_key_is_saved_beside_the_others_and_removed_again(buddy_home):
    (buddy_home / ".env").write_text("# mine\nADZUNA_APP_ID=abc\nANTHROPIC_API_KEY=\n", encoding="utf-8")
    config.save_secret("ANTHROPIC_API_KEY", "sk-ant-made-up")
    assert config.secret("ANTHROPIC_API_KEY") == "sk-ant-made-up"
    config.save_secret("ANTHROPIC_API_KEY", None)
    assert config.secret("ANTHROPIC_API_KEY") is None
    assert (buddy_home / ".env").read_text(encoding="utf-8").startswith("# mine\nADZUNA_APP_ID=abc\n")
    with pytest.raises(ValueError, match="letters"):
        config.save_secret("ANTHROPIC_API_KEY", "sk-ant-x\nADZUNA_APP_KEY=y")
    with pytest.raises(KeyError):
        config.save_secret("PATH", "x")


def test_a_choice_in_the_app_lies_over_the_settings_file(buddy_home):
    shipped = config.settings()
    config.choose_setting("llm", provider="anthropic_api")
    assert config.settings()["llm"] == shipped["llm"] | {"provider": "anthropic_api"}
    assert config.settings()["http"] == shipped["http"]


# --- The pages -----------------------------------------------------------------------------------


def test_a_newcomer_gets_from_nothing_to_the_app(newcomer, monkeypatch):
    started = []
    monkeypatch.setattr(background, "start", lambda kind: started.append(kind))
    page = app()
    assert page.title[0].value == "What do you study?"
    page = press(page, "Continue")
    assert "Choose your degree" in page.error[0].value and not profile.path().exists()

    page.selectbox[0].select("B.Tech").run()
    page.selectbox[1].select("Information Technology").run()
    page.selectbox[2].select("Data Science").run()
    page.selectbox[3].select(clock.today_local().year + 4).run()
    page = press(page, "Continue")
    assert page.title[0].value == "Your education so far"
    page.text_input(key="education_class12_marks").input("900")
    page = press(page, "Continue")
    assert "is not a mark" in page.error[0].value and "class12_marks" not in forms.details()
    page.text_input(key="education_class12_marks").input("88.5 %")
    page.text_input(key="education_university").input("A made-up college")
    page = press(page, "Continue")
    mine = forms.details()
    assert (mine["class12_marks"], mine["university"]) == ("88.5%", "A made-up college")
    assert mine["degree"] == "B.Tech Information Technology, Data Science"
    assert mine["graduation"] == str(clock.today_local().year + 4)
    assert page.title[0].value == "What can you do?"

    data.upload_resume("asha.md", RESUME.encode("utf-8"))
    page = app()  # the window was closed: it opens where it was left
    assert page.title[0].value == "What can you do?"
    have, learning = page.multiselect
    assert "python" in have.value
    dropped = have.value[0]
    have.set_value([*have.value[1:], "kafka"]).run()
    page = press(page, "Continue")
    levels = data.me().levels
    assert levels["kafka"] == skillset.HAVE and levels[dropped] == skillset.NOT_MINE
    assert (
        forms.details()["university"] == "A made-up college"
    )  # typed by hand, so the resume does not replace it
    assert dropped not in config.profile()["skills_known"]
    assert set(learning.value) == set(config.profile()["skills_learning"])

    assert page.title[0].value == "Which jobs do you want?"
    page.multiselect[0].set_value(["backend", "qa"]).run()
    page = press(page, "Continue")
    assert config.profile()["preferred_roles"] == ["backend", "qa"]

    page = press(page, "Continue without AI")
    assert page.title[0].value == "Ready to find your first jobs"
    press(page, "Find my jobs")
    assert started == [background.FIRST]

    background._write({"kind": "first", "ready": True, "finished": True, "steps": []})
    assert app().title[0].value == "No jobs could be read"  # nothing is made up when nothing came back
    profile.go_to(None)
    assert app().title[0].value == "Today"


def test_the_setup_can_be_opened_again_and_sorts_only_what_changed(newcomer, monkeypatch):
    started = []
    monkeypatch.setattr(background, "start", started.append)
    profile.save(profile.studies(*STUDIES))
    data.ensure_current()
    page = check.open_page("views/preferences.py")
    press(page, "Go through the setup again")
    assert app().title[0].value == "What do you study?"
    assert press(app(), "Leave the setup").title[0].value == "Today" and started == []

    for pages, wanted in ((("jobs",), []), (("wishes", "jobs"), [background.SORT])):
        profile.go_again({"field": fields.active(), "method": classifier.method_version()})
        if "wishes" in pages:
            profile.save({"onsite_cities": ["Pune"]})
        profile.go_to("jobs")  # the note of how it was before must survive every step
        page = app()
        assert page.title[0].value == "You are all set"
        assert press(page, "Open Career Buddy").title[0].value == "Today"
        assert started == wanted


def test_a_course_with_two_degrees_brings_its_usual_roles(newcomer):
    page = app()
    page.selectbox[0].select("B.Pharm + MBA (Pharmaceutical Technology)").run()
    assert page.selectbox[1].value == "Pharmacy" and page.number_input[0].value == 5
    assert page.selectbox[2].value == "Pharmaceutical Technology and Management"
    page.selectbox[3].select(clock.today_local().year + 2).run()
    press(page, "Continue")
    mine = config.profile()
    assert mine["degree"] == "B.Pharm + MBA (Pharmaceutical Technology)"  # the name says the specialization
    assert mine["degree_level"] == "masters" and mine["preferred_roles"][0] == "pharma_business"


def test_suggested_roles_follow_the_studies_until_they_are_changed(newcomer):
    profile.save(profile.studies(*STUDIES))
    profile.go_to("studies")
    page = app()
    page.selectbox[2].select("Cyber Security").run()
    press(page, "Continue")
    assert config.profile()["preferred_roles"][0] == "security"
    profile.save({"preferred_roles": ["mobile"]})
    profile.go_to("studies")
    page = app()
    page.selectbox[2].select("Data Science").run()
    press(page, "Continue")
    assert config.profile()["preferred_roles"] == ["mobile"]


def test_a_key_in_the_setup_switches_claude_on_and_is_never_shown(newcomer, monkeypatch):
    refused = [llm_usage.REFUSED_KEY]

    def check_key(key, model):
        if refused:
            raise llm_usage.KeyProblem(refused.pop())

    monkeypatch.setattr(llm_usage, "check_key", check_key)
    profile.save(profile.studies(*STUDIES))
    profile.go_to("claude")
    page = app()
    page.text_input[0].input("hello")
    page = press(page, "Test the key and switch Claude on")
    assert "does not look like" in page.error[0].value and config.settings()["llm"]["provider"] == "none"
    page.text_input[0].input("sk-ant-made-up-key-123")
    page = press(page, "Test the key and switch Claude on")
    assert "does not accept this key" in page.error[0].value
    assert config.secret("ANTHROPIC_API_KEY") is None and config.settings()["llm"]["provider"] == "none"
    page.text_input[0].input("sk-ant-made-up-key-123")
    page = press(page, "Test the key and switch Claude on")
    assert config.settings()["llm"]["provider"] == "anthropic_api"
    assert "made-up-key" not in check.rendered_text(page)
    page = page.number_input[0].set_value(25).run()
    assert config.settings()["llm"]["daily_call_cap"] == 25
    press(page, "Switch off and remove the key")
    assert config.secret("ANTHROPIC_API_KEY") is None and config.settings()["llm"]["provider"] == "none"


def test_a_mailbox_is_tried_before_it_is_kept_and_its_password_is_never_shown(newcomer, monkeypatch):
    refused = ["The mailbox did not accept this address and password."]

    def try_mailbox(address, password, server):
        assert (address, password, server) == ("me@gmail.com", "abcdefghijklmnop", "imap.gmail.com")
        if refused:
            raise mailbox.MailboxError(refused.pop())

    monkeypatch.setattr(mailbox, "check", try_mailbox)
    profile.save(profile.studies(*STUDIES))

    def connect(address: str) -> AppTest:
        page = check.open_page("views/preferences.py")
        next(t for t in page.text_input if t.label == "Email address").input(address)
        next(t for t in page.text_input if t.label.startswith("App password")).input("abcd efgh ijkl mnop")
        return press(page, "Test and connect the mailbox")

    assert "Outlook" in connect("me@outlook.com").error[0].value and not mailbox.is_on()
    assert "did not accept" in connect("me@gmail.com").error[0].value and not mailbox.is_on()
    page = connect("me@gmail.com")
    assert mailbox.is_on() and not page.error
    assert "abcdefgh" not in check.rendered_text(page) and "abcd efgh" not in check.rendered_text(page)
    press(page, "Disconnect the mailbox")
    assert not mailbox.is_on() and config.secret("MAIL_PASSWORD") is None


def test_preferences_show_what_claude_used_and_why_it_failed(newcomer):
    profile.save(profile.studies(*STUDIES))
    config.save_secret("ANTHROPIC_API_KEY", "sk-ant-made-up")
    config.choose_setting("llm", provider="anthropic_api")
    today = clock.today_utc()
    llm_usage.record(today, "anthropic_api", "claude-haiku-5-5", (400_000, 20_000))
    page = check.open_page("views/preferences.py")
    shown = check.rendered_text(page)
    assert "1 question this month, 400,000 tokens read and 20,000 written" in shown
    assert "about 5.0 us cents" in shown and not page.warning
    llm_usage.record(today, "anthropic_api", "claude-haiku-5-5", problem=llm_usage.NO_CREDIT)
    assert "no credit left" in check.open_page("views/preferences.py").warning[0].value


def test_a_profile_written_by_hand_needs_no_setup_and_public_mode_never_asks(buddy_home, monkeypatch):
    assert profile.open_step() is None
    profile.path().unlink()
    assert profile.open_step() == "studies"
    monkeypatch.setenv("PUBLIC_MODE", "1")
    assert profile.open_step() is None


def test_preferences_sort_again_only_when_it_matters(newcomer, monkeypatch):
    started = []
    monkeypatch.setattr(background, "start", lambda kind: started.append(kind))
    profile.save(profile.studies(*STUDIES))
    data.ensure_current()
    page = check.open_page("views/preferences.py")
    page.multiselect[0].set_value(["qa"]).run()
    page = press(page, "Save")
    assert config.profile()["preferred_roles"] == ["qa"] and started == []
    page.multiselect[1].set_value(["Pune"]).run()
    press(page, "Save")
    assert config.profile()["onsite_cities"] == ["Pune"] and started == [background.SORT]


def test_the_daily_choice_can_be_changed(newcomer, monkeypatch):
    asked = []
    monkeypatch.setattr(schedule, "_system", lambda: (asked.append, lambda: asked.append("removed")))
    config.choose_setting("daily", collect=None)
    profile.save(profile.studies(*STUDIES))
    data.ensure_current()
    page = check.open_page("views/preferences.py")
    [choice] = page.radio
    assert choice.value == schedule.ASK  # the careful one is only a suggestion until it is saved
    assert asked == []
    press(page, "Save the daily choice")
    choice.set_value(schedule.OFF).run()
    press(page, "Save the daily choice")
    assert asked == ["09:00", "removed"] and schedule.chosen()["collect"] == schedule.OFF


def test_today_offers_to_read_a_day_that_was_missed(newcomer, monkeypatch):
    started = []
    monkeypatch.setattr(background, "start", started.append)
    profile.save(profile.studies(*STUDIES))
    data.ensure_current()
    page = check.open_page("views/today.py")
    press(page, "Find new jobs")
    assert started == [background.DAILY]
    monkeypatch.setattr(background, "last_read", lambda _: clock.today_local())
    assert "Find new jobs" not in [b.label for b in check.open_page("views/today.py").button]


def test_a_pharmacy_student_is_told_that_the_field_is_new(newcomer):
    page = app()
    page.selectbox[0].select("B.Pharm").run()
    assert "experimental" in page.info[0].value and "job feed" in page.info[0].value
    page.selectbox[0].select("BCA").run()
    assert not page.info


def test_without_a_profile_commands_say_what_to_do(newcomer):
    with pytest.raises(config.NoProfile, match="setup"):
        config.profile()
    classifier.classify_all()  # one failing step never stops the others, so it is logged
    [run] = Store().read("runs")
    assert run["status"] == "failed" and "answer the setup questions" in run["error"]


# --- The work in the background --------------------------------------------------------------------


def fake_steps(monkeypatch, broken: str = "") -> list[str]:
    done = []

    def step(name):
        def action():
            done.append(name)
            if name == broken:
                raise OSError("no connection")

        return name, action

    names = (*background.JOB_SOURCES, "News feeds")
    monkeypatch.setattr(pipeline, "collect_steps", lambda *_: [step(name) for name in names])
    monkeypatch.setattr(pipeline, "finish_steps", lambda *_: [step("Daily digest")])
    monkeypatch.setattr(pipeline, "classify", lambda *_: done.append("classify"))
    monkeypatch.setattr(background, "rebuild", lambda: done.append("rebuild"))
    return done


def test_jobs_are_ready_before_the_news_is_read(buddy_home, monkeypatch):
    done = fake_steps(monkeypatch, broken="Student list")
    states = []
    write = background._write
    monkeypatch.setattr(background, "_write", lambda s: (states.append((s["ready"], len(done))), write(s)))
    found = background.run(background.FIRST)
    ready_after = next(count for ready, count in states if ready)
    assert done[:ready_after] == [*background.JOB_SOURCES, "classify", "rebuild"]
    assert done[ready_after:] == ["News feeds", "Daily digest"]
    assert found["finished"] and background.state() == found
    failed = [s for s in found["steps"] if s["status"] == "failed"]
    assert [s["name"] for s in failed] == ["Student list"] and "no connection" in failed[0]["detail"]


def test_work_that_was_ended_from_outside_can_be_started_again(buddy_home, monkeypatch):
    begun = []
    monkeypatch.setattr(background.subprocess, "Popen", lambda command, **_: begun.append(command[-1]))
    assert not background.is_running() and background.start(background.SORT)
    assert background.is_running() and not background.start(background.SORT)  # never two at once
    old = time.time() - background.SILENT_SECONDS - 1
    os.utime(background._file("beat"), (old, old))
    assert not background.is_running() and background.start(background.FIRST)
    assert begun == ["sort", "first"]


def test_answers_changed_during_the_work_are_sorted_before_it_ends(buddy_home, monkeypatch):
    done = fake_steps(monkeypatch)
    monkeypatch.setattr(background.subprocess, "Popen", lambda *_, **__: None)
    background.start(background.FIRST)
    news = pipeline.collect_steps

    def with_a_change(*given):
        def change():
            done.append("changed")
            assert not background.start(background.SORT) and background.waits() == background.SORT

        return [*news(*given), ("GDELT news", change)]

    monkeypatch.setattr(pipeline, "collect_steps", with_a_change)
    background.run(background.FIRST)
    assert done[done.index("changed") :] == ["changed", "classify", "rebuild", "Daily digest"]
    assert not background.waits()


def test_many_posts_shared_out_get_the_same_labels(buddy_home, monkeypatch):
    jobs = [
        {
            "job_id": str(n), "content_hash": str(n), "title": title, "location": "Pune, India",
            "description": "Open to students in their final year. You need Python.", "country": "IN",
        }
        for n, title in enumerate(["Data Intern", "Senior Data Engineer", "QA Trainee"] * 4)
    ]  # fmt: skip
    mine = config.profile()
    alone = list(classifier._label_each(jobs, mine, TODAY, "x"))
    # Streamlit's test runner leaves its app as the main program, which new processes would load again.
    monkeypatch.setitem(sys.modules, "__main__", types.ModuleType("__main__"))
    monkeypatch.setattr(classifier, "MANY", 5)
    monkeypatch.setattr(classifier, "WORKERS", 2)
    assert list(classifier._label_each(jobs, mine, TODAY, "x")) == alone


def test_a_helper_that_dies_does_not_lose_the_sorting(buddy_home, monkeypatch):
    class Dying:
        def __init__(self, *_, **__): ...
        def __enter__(self):
            return self

        def __exit__(self, *_): ...
        def map(self, label, jobs, chunksize):
            yield label(jobs[0])
            raise classifier.BrokenProcessPool

    monkeypatch.setattr(classifier, "MANY", 2)
    monkeypatch.setattr(classifier, "ProcessPoolExecutor", Dying)
    monkeypatch.setattr(classifier, "label_job", lambda job, **_: job["n"])
    assert list(classifier._label_each([{"n": n} for n in range(5)], {}, TODAY, "x")) == [0, 1, 2, 3, 4]


def test_every_page_has_exactly_one_place_in_the_menu():
    from dashboard import shell

    addresses = sorted(address for _, _, address, _ in ui.PAGES)
    assert addresses == sorted(address for group in shell.GROUPS for address in group)
