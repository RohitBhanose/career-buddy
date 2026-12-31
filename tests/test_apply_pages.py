"""My resume and Apply: what they show, and that nothing starts before I approve it."""

from __future__ import annotations

import pytest
from made_up_me import GITHUB, ONE_PIXEL, RESUME
from test_dashboard import PAGE, fresh_caches, job, label, made_up_jobs, seed, shrink_watchlist  # noqa: F401

from career_buddy import config
from career_buddy.apply import forms, package
from career_buddy.coach import match
from career_buddy.me import vault
from career_buddy.me.pdf import Printed
from dashboard import check, data

QUESTIONS = [
    forms.Question("first_name", "First Name", "text", True),
    forms.Question("email", "Email", "text", True),
    forms.Question("resume", "Resume/CV", "file", True),
    forms.Question("notice", "Notice period", "text", True),
    forms.Question("terms", "I agree to the privacy policy", "choice", True, ("Yes",), True, "The rules."),
    forms.Question("extra", "Why us?", "long", False),
]


@pytest.fixture(autouse=True)
def helper_may_send(monkeypatch):
    """Sending is a setting. These tests say what they need instead of relying on the shipped value."""
    monkeypatch.setattr(forms, "may_press_send", lambda: True)


@pytest.fixture
def started(monkeypatch) -> list[str]:
    """Job ids whose application was started. No browser opens in these tests."""
    found: list[str] = []
    monkeypatch.setattr(package, "start", found.append)
    monkeypatch.setattr(forms, "greenhouse_questions", lambda place: list(QUESTIONS))
    monkeypatch.setattr(
        data.pdf, "print_first_that_fits", lambda versions: Printed(b"%PDF-1.4 made up", ONE_PIXEL, 1, 0)
    )
    monkeypatch.setattr(data.wording, "helper", lambda: None)
    return found


@pytest.fixture
def jobs_only(store, started):
    """Postings, but no resume yet."""
    shrink_watchlist()
    jobs, labels = made_up_jobs()
    others = [
        job("later", "greenhouse", "stripe", "stripe", "Stripe", "Graduate Data Engineer"),
        job(
            "hands-off",
            "himalayas",
            "x",
            "stripe",
            "Stripe",
            "Data Intern",
            url="https://www.linkedin.com/jobs/1",
        ),
        job(
            "elsewhere",
            "himalayas",
            "x",
            "stripe",
            "Stripe",
            "Data Trainee",
            url="https://jobs.example.com/1",
        ),
    ]
    labels += [label(others[0], eligibility="eligible_later", reasons=["For the 2027 batch"])]
    labels += [label(posting) for posting in others[1:]]
    seed(store, jobs + others, labels)
    return store


@pytest.fixture
def ready(jobs_only):
    """Postings, my resume and my GitHub."""
    vault.write_json(data.GITHUB, GITHUB)
    data.upload_resume("asha.md", RESUME.encode("utf-8"))
    data.ensure_current()  # as the app does when it opens
    return jobs_only


def open_job(job_id: str):
    app = check.open_page(PAGE["Apply"])
    app.query_params["job"] = job_id
    return app.run()


def button(app, label: str):
    return next((b for b in app.button if b.label == label), None)


# --- Before anything is uploaded -----------------------------------------------------------------


def test_both_pages_ask_for_the_resume_first(jobs_only):
    apply = check.rendered_text(check.open_page(PAGE["Apply"]))
    mine = check.rendered_text(check.open_page(PAGE["My resume"]))
    today = check.rendered_text(check.open_page(PAGE["Today"]))
    assert "add your resume first" in apply
    assert "pdf, word or text file" in mine and "github user name or link" in mine
    assert "make this yours" in today


# --- My resume -----------------------------------------------------------------------------------


def test_an_uploaded_resume_fills_my_details_and_my_profile(ready):
    mine = data.me()
    assert mine.details["name"] == "Asha Testperson"
    assert (mine.details["city"], mine.details["cgpa"], mine.details["graduation"]) == ("Pune", "8.4", "2029")
    assert mine.details["university"] == "Example Institute of Technology"
    assert {"python", "cpp", "java"} & set(config.profile()["skills_known"])


def test_my_corrections_to_details_survive_a_new_upload(ready):
    forms.save_details(data.me().details | {"phone": "+91 90000 00000"})
    data.upload_resume("asha.md", RESUME.encode("utf-8"))
    assert data.me().details["phone"] == "+91 90000 00000"


def test_a_file_that_is_not_a_resume_changes_nothing(ready):
    before = vault.read_text(data.RESUME)
    with pytest.raises(ValueError, match=r"."):
        data.upload_resume("empty.txt", b"   ")
    assert vault.read_text(data.RESUME) == before


def test_the_page_shows_each_skill_with_its_proof(ready):
    app = check.open_page(PAGE["My resume"])
    assert not app.exception
    shown = check.rendered_text(app)
    assert "project bus delay explorer" in shown
    assert "asha.testperson@example.com" in shown


def test_a_level_i_set_changes_the_scores(ready):
    before = data.skill_distances(data.stamp())
    data.set_level("sql", "not mine")
    after = data.skill_distances(data.stamp())
    assert "sql" in before and "sql" not in after
    data.upload_resume("asha.md", RESUME.encode("utf-8"))  # new evidence does not undo my choice
    assert "sql" not in data.skill_distances(data.stamp())


# --- Preparing -----------------------------------------------------------------------------------


def test_the_list_offers_only_postings_i_can_apply_to(ready):
    app = check.open_page(PAGE["Apply"])
    assert not app.exception
    shown = check.rendered_text(app)
    assert "prepare my application" in shown
    assert "staff engineer" not in shown and "platform trainee" not in shown


def test_nothing_starts_until_every_question_is_answered_and_i_approve(ready, started):
    app = open_job("g0")
    assert not app.exception
    assert button(app, "Approve and send").disabled
    assert "2 questions above still need your answer" in check.rendered_text(app)
    assert app.text_input(key="q_g0_first_name").value == "Asha"

    app.text_input(key="q_g0_notice").set_value("None").run()
    app.selectbox(key="q_g0_terms").set_value("Yes").run()
    assert not button(app, "Approve and send").disabled
    assert started == [] and vault.read_json(f"{package.folder_name('g0')}/approval.json") is None

    button(app, "Approve and send").click().run()
    assert started == ["g0"]
    approval = package.approved("g0")
    assert (
        approval["answers"]["notice"] == "None" and approval["answers"]["email"] == data.me().details["email"]
    )
    assert approval["form_url"].startswith("https://job-boards.greenhouse.io/")
    # The answer is kept for the next form, the agreement is not.
    assert list(forms.saved_answers()) == ["notice period"]


def test_a_post_for_later_years_says_so_before_i_apply(ready):
    shown = check.rendered_text(open_job("later"))
    assert "**think twice before you apply.** for the 2027 batch" in shown
    assert "it may be turned down" in shown


def test_a_site_that_forbids_helpers_is_left_to_me(ready, started):
    app = open_job("hands-off")
    assert button(app, "Approve and send") is None and button(app, "Approve and open the application") is None
    assert "does not allow helpers" in check.rendered_text(app)
    button(app, "I sent it").click().run()
    assert [(r["job_id"], r["status"]) for r in ready.read("application_log")] == [("hands-off", "applied")]
    assert started == []


def test_on_an_unknown_site_i_press_send_myself(ready):
    app = open_job("elsewhere")
    assert "you press send yourself" in check.rendered_text(app).replace("*", "")
    assert button(app, "Approve and send") is None


def test_a_sent_application_cannot_be_approved_again(ready):
    package.report(
        "g0", "sent", "The application was sent.", confirmation="Thank you", page="https://x.example"
    )
    app = open_job("g0")
    assert button(app, "Approve and send") is None
    assert "thank you" in check.rendered_text(app)


def test_only_one_application_runs_at_a_time(ready, started):
    app = open_job("g0")
    app.text_input(key="q_g0_notice").set_value("None").run()
    app.selectbox(key="q_g0_terms").set_value("Yes").run()
    assert not button(app, "Approve and send").disabled
    # Reported last: a helper that is silent for 25 seconds counts as stopped, and a busy computer needs that long.
    package.report("g1", "filling", "Filling in the form.")
    app.run()
    assert button(app, "Approve and send").disabled
    assert "another application is open" in check.rendered_text(app)


# --- Public mode ---------------------------------------------------------------------------------


def test_public_mode_shows_and_starts_nothing(ready, started):
    with check.public_mode(True):
        for title in ("Apply", "My resume"):
            shown = check.rendered_text(check.open_page(PAGE[title]))
            assert "asha" not in shown and "not shown in the public view" in shown
        with pytest.raises(PermissionError):
            data.me()
        with pytest.raises(PermissionError):
            data.job(data.stamp(), "g0")
        with pytest.raises(PermissionError):
            data.approve_and_start({"job_id": "g0"}, None, [], {}, False)
    assert started == []


def test_the_ranking_uses_the_resume(ready):
    shown = {s for item in data.ranked(data.stamp()) for s in match.wanted_skills(item.job)}
    assert "python" in shown and data.skill_distances(data.stamp())["python"] == 0
