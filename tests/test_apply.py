"""Applying: nothing is sent without my approval, and only the approved form is ever sent.

The forms are small copies written for these tests. A real browser loads them, but every request is
answered here, so no website is contacted.
"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta

import httpx
import pytest
from made_up_me import RESUME

from career_buddy import clock
from career_buddy.apply import browser, forms, package
from career_buddy.coach import applications
from career_buddy.http import PoliteClient
from career_buddy.me import vault

PDF = b"%PDF-1.4 made up"
MINE = {"name": "Asha Testperson", "email": "asha.testperson@example.com", "phone": "+91 98765 43210",
        "city": "Pune", "country": "India", "github": "https://github.com/asha-testperson"}  # fmt: skip
JOB = {"job_id": "greenhouse:acme:42", "source": "greenhouse", "feed_id": "acme", "source_job_id": "42",
       "company_name": "Acme Labs", "title": "Data Intern", "url": "https://acme.example/jobs?gh_jid=42"}  # fmt: skip
LEVER = JOB | {"job_id": "lever:1", "source": "lever", "url": "https://jobs.lever.co/acme/0a1b-2c"}
AGGREGATOR = JOB | {
    "job_id": "himalayas:1",
    "source": "himalayas",
    "url": "https://himalayas.app/companies/acme/jobs/x",
}
FORM_URL = "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=42"

QUESTIONS = [
    forms.Question("first_name", "First Name", "text", True),
    forms.Question("last_name", "Last Name", "text", True),
    forms.Question("email", "Email", "text", True),
    forms.Question("resume", "Resume/CV", "file", True),
    forms.Question("question_1", "Why do you want to join us?", "long", True),
    forms.Question("question_2", "Do you need a visa?", "choice", True, ("Yes", "No")),
    forms.Question("question_3[]", "Privacy Policy", "choices", True, ("I agree",), True),
]
ANSWERS = {"first_name": "Asha", "last_name": "Testperson", "email": MINE["email"], "question_1": "I like clean data.",
           "question_2": "No", "question_3[]": "I agree"}  # fmt: skip


@pytest.fixture(autouse=True)
def helper_may_send(monkeypatch):
    """Sending is a setting. These tests say what they need instead of relying on the shipped value."""
    monkeypatch.setattr(forms, "may_press_send", lambda: True)


# --- Where a posting is applied to ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("job", "system", "url"),
    [
        (JOB, "greenhouse", FORM_URL),
        (LEVER, "lever", "https://jobs.lever.co/acme/0a1b-2c/apply"),
        ({"url": "https://jobs.ashbyhq.com/acme/77-aa?x=1"}, "ashby", "https://jobs.ashbyhq.com/acme/77-aa/application"),
        ({"url": "https://boards.greenhouse.io/acme/jobs/42?gh_src=x"}, "greenhouse", FORM_URL),
        (AGGREGATOR, "other", AGGREGATOR["url"]),
        ({"url": "https://in.linkedin.com/jobs/view/1"}, "by_hand", "https://in.linkedin.com/jobs/view/1"),
        ({"url": "https://www.naukri.com/x"}, "by_hand", "https://www.naukri.com/x"),
        ({"url": "javascript:alert(1)"}, "by_hand", ""),
    ],
)  # fmt: skip
def test_the_application_system_is_recognised(job, system, url):
    place = forms.destination(job)
    assert (place.system, place.url) == (system, url)


def test_only_the_postings_own_form_may_be_sent():
    place = forms.destination(JOB)
    assert place.is_form(FORM_URL)
    for other in (
        "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=43",
        "https://job-boards.greenhouse.io.evil.example/embed/job_app?for=acme&token=42",
        "http://job-boards.greenhouse.io/embed/job_app?for=acme&token=42",
        "https://evil.example/?u=job-boards.greenhouse.io&token=42",
    ):
        assert not place.is_form(other)
    assert not forms.destination(AGGREGATOR).is_form(AGGREGATOR["url"])
    assert not forms.destination({"url": "https://jobs.ashbyhq.com/acme/77-aa"}).can_send


# --- Questions and answers -----------------------------------------------------------------------


def test_greenhouse_questions_are_read_from_its_official_api(buddy_home):
    def field(name, kind, *labels):
        return {"name": name, "type": kind, "values": [{"label": text, "value": 1} for text in labels]}

    posting = {
        "questions": [
            {"label": "Resume/CV", "required": True, "fields": [field("resume", "input_file"), field("resume_text", "textarea")]},
            {"label": "Need a visa?", "required": True, "fields": [field("q1", "multi_value_single_select", "Yes", "No")]},
            {"label": "Read this", "description": "<p>The rules.</p>", "required": True, "fields": [field("q2", "multi_value_single_select", "Acknowledge")]},
        ],
        "demographic_questions": {"questions": [{"id": 9, "label": "Sex", "required": True, "type": "multi_value_single_select",
                                                 "answer_options": [{"label": "Decline"}]}]},
    }  # fmt: skip
    asked = []

    def reply(request):
        asked.append(str(request.url))
        return httpx.Response(200, json=posting)

    found = forms.greenhouse_questions(forms.destination(JOB), PoliteClient(httpx.MockTransport(reply)))
    assert found[2].note == "The rules."
    assert asked == ["https://boards-api.greenhouse.io/v1/boards/acme/jobs/42?questions=true"]
    assert [(q.key, q.kind, q.only_me) for q in found] == [
        ("resume", "file", False), ("q1", "choice", False), ("q2", "choice", True), ("9", "choice", True),
    ]  # fmt: skip


def question(label: str, kind: str = "text", *options: str) -> forms.Question:
    return forms.Question("k", label, kind, True, options)


def test_known_details_answer_the_usual_questions():
    known = lambda label, *rest: forms.known_answer(question(label, *rest), MINE, {})  # noqa: E731
    assert known("First Name *") == "Asha"
    assert known("Last name") == "Testperson"
    assert known("E-mail address") == MINE["email"]
    assert known("GitHub URL") == MINE["github"]
    assert known("Current location ✱") == "Pune"
    assert known("Name of your referrer") == ""
    assert known("LinkedIn Profile") == ""  # I never gave one
    studies = {"cgpa": "8.4", "graduation": "2029"}
    asked = lambda label: forms.known_answer(question(label), studies, {})  # noqa: E731
    assert (asked("CGPA/GPA"), asked("Graduation year *")) == ("8.4", "2029")
    assert asked("Minimum GPA of your previous degree") == ""


@pytest.mark.parametrize(
    "label",
    ["Gender", "What is your race?", "Privacy Policy", "I agree to the terms", "Agreement to Arbitrate",
     "AI Policy for Application", "Veteran status", "Do you have a disability?"],
)  # fmt: skip
def test_personal_questions_and_agreements_are_never_answered_from_memory(buddy_home, label):
    asked = question(label)
    forms.remember(forms.Question("k", label, "text", True, only_me=forms.only_me(label)), "Yes")
    assert forms.saved_answers() == {}
    saved = {forms.normalise(label): {"label": label, "answer": "Yes"}}
    assert forms.known_answer(asked, MINE, saved) == ""


def test_an_answer_is_remembered_for_the_same_question(buddy_home):
    forms.remember(question("Notice period?"), "None, I am a student")
    saved = forms.saved_answers()
    assert forms.known_answer(question("Notice period *"), MINE, saved) == "None, I am a student"
    assert forms.known_answer(question("Notice period", "choice", "30 days"), MINE, saved) == ""


# --- Approval ------------------------------------------------------------------------------------


def approve(job=JOB, questions=QUESTIONS, answers=ANSWERS) -> dict:
    forms.save_details(MINE)
    return package.approve(job, PDF, RESUME, questions, answers, MINE["name"])


def test_an_unanswered_required_question_blocks_the_approval(buddy_home):
    with pytest.raises(package.NotApproved, match="Privacy Policy"):
        approve(answers=ANSWERS | {"question_3[]": " "})


def test_a_site_to_apply_to_by_hand_cannot_be_approved(buddy_home):
    with pytest.raises(package.NotApproved, match="by hand"):
        approve(job=JOB | {"source": "email", "url": "https://www.linkedin.com/jobs/view/1"})


@pytest.mark.parametrize(
    ("settings", "allowed"),
    [({}, False), ({"apply": {}}, False), ({"apply": {"press_send": "yes"}}, False),
     ({"apply": {"press_send": False}}, False), ({"apply": {"press_send": True}}, True)],
)  # fmt: skip
def test_only_an_explicit_true_allows_sending(monkeypatch, settings, allowed):
    monkeypatch.undo()
    monkeypatch.setattr(forms.config, "settings", lambda: settings)
    assert forms.may_press_send() is allowed


def test_nothing_starts_without_an_approval(buddy_home, monkeypatch):
    monkeypatch.setattr(package.subprocess, "Popen", lambda *a, **k: pytest.fail("the helper was started"))
    with pytest.raises(package.NotApproved, match="not approved"):
        package.start(JOB["job_id"])


def test_an_approval_covers_exactly_what_i_saw(buddy_home):
    approve()
    assert package.approved(JOB["job_id"])["file_name"] == "Asha_Testperson_Acme_Labs.pdf"
    base = package.folder_name(JOB["job_id"])
    vault.write_bytes(f"{base}/{package.RESUME}", PDF + b" changed")
    with pytest.raises(package.NotApproved, match="changed after"):
        package.approved(JOB["job_id"])
    approval = approve()
    vault.write_json(
        f"{base}/{package.APPROVAL}", approval | {"answers": approval["answers"] | {"question_2": "Yes"}}
    )
    with pytest.raises(package.NotApproved, match="changed after"):
        package.approved(JOB["job_id"])


def test_an_old_approval_does_not_count(buddy_home):
    approval = approve()
    old = (clock.utcnow() - timedelta(hours=package.APPROVAL_HOURS + 1)).isoformat()
    vault.write_json(
        f"{package.folder_name(JOB['job_id'])}/{package.APPROVAL}", approval | {"approved_at": old}
    )
    with pytest.raises(package.NotApproved, match="older than"):
        package.approved(JOB["job_id"])


def test_an_application_is_never_sent_twice_and_only_one_runs_at_a_time(buddy_home):
    package.report(JOB["job_id"], "sent", "done")
    with pytest.raises(package.NotApproved, match="already sent"):
        approve()
    package.report(LEVER["job_id"], "your_turn", "waiting")
    assert package.is_running() == LEVER["job_id"]
    with pytest.raises(package.NotApproved, match="Another application"):
        approve(job=AGGREGATOR)


def test_a_helper_that_went_silent_is_not_running(buddy_home):
    package.report(JOB["job_id"], "filling", "working")
    file = package.path(JOB["job_id"], package.STATUS)
    row = json.loads(file.read_text(encoding="utf-8"))
    file.write_text(json.dumps(row | {"beat": time.time() - 60}), encoding="utf-8")
    assert package.status(JOB["job_id"])["state"] == "closed"
    assert package.is_running() is None


# --- The browser ---------------------------------------------------------------------------------

OWN_FORM = """<!DOCTYPE html><title>Apply</title><form onsubmit="return false">
<label for="first_name">First Name*</label><input id="first_name" required>
<label for="last_name">Last Name*</label><input id="last_name" required>
<label for="email">Email*</label><input id="email" type="email" required>
<div role="group"><label for="resume">Attach</label><input type="file" id="resume"></div>
<label for="question_1">Why do you want to join us?*</label><textarea id="question_1" required></textarea>
<label id="l2">Do you need a visa?*</label>
<div class="select__control"><span id="picked"></span>
  <input id="question_2" role="combobox" aria-labelledby="l2" aria-required="true"
    onclick="menu.hidden=false"><input aria-hidden="true" tabindex="-1" required></div>
<ul id="menu" hidden><li role="option" onclick="choose('Yes')">Yes</li><li role="option" onclick="choose('No')">No</li></ul>
<fieldset><legend>Privacy Policy*</legend><label><input type="checkbox" name="question_3[]" value="7">I agree</label></fieldset>
<!--extra-->
<button type="button">Attach</button><button type="button" onclick="send()">Submit application</button></form>
<script>

function choose(t) { picked.textContent = t; picked.className = 'select__single-value'; question_2.value = ''; menu.hidden = true; }
function send() {
  window.sent = { first: first_name.value, why: question_1.value, visa: picked.textContent, file: resume.files[0].name,
    agreed: document.querySelector('[name="question_3[]"]').checked };
  /*after*/ document.body.innerHTML = '<h1>Thank you for applying.</h1>';
}
</script>"""


@pytest.fixture(scope="module")
def edge():
    from playwright.sync_api import sync_playwright

    from career_buddy.me.pdf import PrintingFailed, launch

    with sync_playwright() as playwright:
        try:
            started = launch(playwright, headless=True)
        except PrintingFailed as exc:
            pytest.skip(str(exc))
        yield started
        started.close()


class Site:
    """Answers every request of the browser from a dictionary of pages."""

    def __init__(self, edge, pages: dict[str, str]):
        self.pages, self.asked = pages, []
        self.context = edge.new_context()
        self.context.route("**/*", self.answer)

    def answer(self, route) -> None:
        url = route.request.url
        self.asked.append(url)
        body = next((html for start, html in self.pages.items() if url.startswith(start)), None)
        route.fulfill(status=200 if body else 404, content_type="text/html", body=body or "nothing here")

    def helper(self, job=JOB, **approval) -> browser.Helper:
        approve(job, **approval)
        helper = browser.Helper(self.context, package.approved(job["job_id"]), PDF, pause=0.05)
        self.page = self.context.new_page()
        self.page.goto(helper.approval["form_url"])
        return helper

    def steps(self, helper: browser.Helper, count: int = 4) -> dict:
        for _ in range(count):
            if helper.step(self.context.pages):
                break
            self.page.wait_for_timeout(60)
        return package.status(helper.job_id)


@pytest.fixture
def site(edge, store):
    made = []

    def build(pages: dict[str, str]) -> Site:
        made.append(Site(edge, pages))
        return made[-1]

    yield build
    for one in made:
        one.context.close()


def test_an_approved_form_is_filled_in_sent_and_recorded(site, store):
    page = OWN_FORM.replace("/*after*/", "localStorage.sent = JSON.stringify(window.sent);")
    here = site({FORM_URL: page})
    status = here.steps(here.helper())
    assert status["state"] == "sent"
    assert status["confirmation"] == "Thank you for applying"
    assert json.loads(here.page.evaluate("localStorage.sent")) == {
        "first": "Asha", "why": "I like clean data.", "visa": "No", "file": "Asha_Testperson_Acme_Labs.pdf", "agreed": True,
    }  # fmt: skip
    assert [(r["job_id"], r["status"]) for r in applications.latest(store)] == [(JOB["job_id"], "applied")]


def test_with_sending_off_the_form_is_filled_in_and_i_press_send(site, store, monkeypatch):
    monkeypatch.setattr(forms, "may_press_send", lambda: False)
    here = site({FORM_URL: OWN_FORM})
    helper = here.helper()
    status = here.steps(helper)
    assert status["state"] == "your_turn" and "send it there" in status["message"]
    assert here.page.evaluate("window.sent") is None
    assert applications.latest(store) == []
    here.page.get_by_role("button", name="Submit application").click()
    assert here.steps(helper)["state"] == "sent"


def test_a_question_i_did_not_see_stops_the_sending(site, store):
    extra = '<label for="new">What is your home address?*</label><input id="new" required>'
    here = site({FORM_URL: OWN_FORM.replace("<!--extra-->", extra)})
    helper = here.helper()
    status = here.steps(helper)
    assert status["state"] == "your_turn"
    assert status["left"] == ["What is your home address?"]
    assert here.page.evaluate("window.sent") is None
    assert applications.latest(store) == []
    # I answer it and press the button myself; the helper then sees the confirmation.
    here.page.fill("#new", "Pune")
    here.page.get_by_role("button", name="Submit application").click()
    assert here.steps(helper)["state"] == "sent"


LEVER_FORM = """<form onsubmit="return false"><label>Full name<input name="name"></label><label>Email<input name="email"></label>
<label>Phone<input name="phone"></label><label>GitHub URL<input id="hub" name="urls[GitHub]" value="read-from-the-resume"></label>
<label>Resume/CV<input type="file" name="resume"></label><!--extra-->
<button onclick="window.sent = hub.value">Submit application</button></form>"""


def lever(site, extra: str = "", **changed):
    url = forms.destination(LEVER).url
    here = site({url: LEVER_FORM.replace("<!--extra-->", extra)})
    helper = here.helper(LEVER, questions=forms.basic_questions(), answers=MINE | changed)
    return here, here.steps(helper)


def test_what_i_approved_for_this_job_goes_before_what_is_stored(site):
    forms.save_details(MINE | {"github": "https://github.com/an-older-one"})
    here, status = lever(site)
    assert status["state"] == "sending"
    assert here.page.evaluate("window.sent") == MINE["github"]


def test_an_answer_from_an_earlier_form_is_shown_to_me_before_it_is_sent(site):
    forms.remember(question("Notice period"), "None, I am a student")
    here, status = lever(site, '<label>Notice period<input name="n"></label>')
    assert here.page.input_value("[name=n]") == "None, I am a student"
    assert status["state"] == "your_turn" and status["unseen"] == ["Notice period"]
    assert here.page.evaluate("window.sent") is None


@pytest.mark.parametrize(
    "extra",
    ['<label>Current company<input name="org" value="Read from the resume"></label>',
     '<label><input type="checkbox" name="news" checked>Send me news</label>'],
)  # fmt: skip
def test_what_the_site_filled_in_by_itself_is_shown_to_me_before_it_is_sent(site, extra):
    here, status = lever(site, extra)
    assert status["state"] == "your_turn" and len(status["unseen"]) == 1
    assert here.page.evaluate("window.sent") is None


def test_a_detail_i_emptied_for_this_job_is_not_filled_in(site):
    forms.save_details(MINE | {"linkedin": "https://linkedin.com/in/asha-testperson"})
    here, _ = lever(site, '<label>LinkedIn URL<input name="li"></label>', linkedin="")
    assert here.page.input_value("[name=li]") == ""


def test_an_approved_answer_without_a_place_stops_the_sending(site):
    here = site({FORM_URL: OWN_FORM.replace('id="question_1"', 'id="renamed"').replace("Why do you want to join us?*", "Other")
                 .replace('id="renamed" required', 'id="renamed"')})  # fmt: skip
    status = here.steps(here.helper())
    assert status["state"] == "your_turn"
    assert status["unplaced"] == ["Why do you want to join us?"]


def test_without_a_confirmation_it_is_not_called_sent(site, store, monkeypatch):
    monkeypatch.setattr(browser, "CONFIRM_SECONDS", 0)
    page = OWN_FORM.replace("Thank you for applying.", "Something went wrong.")
    here = site({FORM_URL: page})
    status = here.steps(here.helper())
    assert status["state"] == "your_turn" and "not confirmed" in status["message"]
    assert applications.latest(store) == []


def test_a_robot_check_is_left_to_me(site):
    check = '<iframe src="https://newassets.hcaptcha.com/captcha/v1/x" width="400" height="500"></iframe>'
    here = site({FORM_URL: OWN_FORM + check, "https://newassets.hcaptcha.com/": "<p>Pick the buses</p>"})
    status = here.steps(here.helper())
    assert status["state"] == "your_turn" and "robot" in status["message"]
    assert here.page.evaluate("window.sent") is None


OTHER_FORM = """<form onsubmit="return false"><label>Full name<input name="n"></label><label>Email<input name="e" value="typed@by.me"></label>
<label>Phone<input name="p"></label><label>Upload your CV<input type="file" name="cv" required></label>
<label>Expected salary<input name="s" required></label><label><input type="checkbox" name="ok" required>I agree to the terms</label>
<button onclick="document.title='SENT'">Submit</button></form>"""


def test_another_sites_form_is_filled_only_when_i_say_so_and_never_sent(site, store):
    other = "https://careers.acme.example/apply"
    here = site({AGGREGATOR["url"]: f'<a href="{other}">Apply</a>', other: OTHER_FORM})
    helper = here.helper(
        AGGREGATOR, questions=forms.basic_questions(), answers={k: v for k, v in MINE.items()}
    )
    assert here.steps(helper)["state"] == "your_turn"
    here.page.goto(other)
    status = here.steps(helper)
    assert (status["state"], status["url"]) == ("form_found", other)
    assert here.page.input_value("[name=n]") == ""

    package.command(helper.job_id, "fill", "https://somewhere.else/")
    assert here.steps(helper)["state"] == "form_found"
    package.command(helper.job_id, "fill", other)
    status = here.steps(helper)
    assert status["state"] == "your_turn"
    assert status["left"] == ["Expected salary", "I agree to the terms"]
    assert here.page.input_value("[name=n]") == "Asha Testperson"
    assert here.page.input_value("[name=e]") == "typed@by.me"  # what I typed stays
    assert not here.page.is_checked("[name=ok]")
    assert here.page.title() != "SENT"
    assert applications.latest(store) == []


@pytest.mark.parametrize(
    ("url", "page", "words"),
    [
        ("https://www.linkedin.com/jobs/1", OTHER_FORM, "does not allow helpers"),
        ("https://acme.wd5.example/login", '<label>Email<input></label><label>Password<input type="password"></label>', "sign in"),
    ],
)  # fmt: skip
def test_sign_ins_and_closed_sites_are_left_to_me(site, url, page, words):
    here = site({AGGREGATOR["url"]: "<p>job</p>", url: page})
    helper = here.helper(
        AGGREGATOR, questions=forms.basic_questions(), answers={k: v for k, v in MINE.items()}
    )
    here.page.goto(url)
    status = here.steps(helper)
    assert status["state"] == "your_turn" and words in status["message"]


def test_i_can_stop_it(site):
    here = site({AGGREGATOR["url"]: "<p>job</p>"})
    helper = here.helper(
        AGGREGATOR, questions=forms.basic_questions(), answers={k: v for k, v in MINE.items()}
    )
    package.command(helper.job_id, "stop")
    assert here.steps(helper)["state"] == "closed"


def test_words_of_thanks_that_were_there_before_do_not_count(site):
    here = site(
        {
            FORM_URL: "<p>Thank you for applying to Acme.</p>"
            + OWN_FORM.replace("Thank you for applying.", "Error")
        }
    )
    assert here.steps(here.helper(), 2)["state"] != "sent"


# --- Education --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "kept"),
    [("8.4", "8.4"), ("8.4/10", "8.4"), ("9 CGPA", "9"), ("84 %", "84%"), ("84", "84%"), ("9.5%", "9.5%")],
)
def test_marks_are_kept_in_one_form(typed, kept):
    assert forms.marks(typed) == kept


@pytest.mark.parametrize("typed", ["0", "101", "11 cgpa", "84/10", "first class"])
def test_what_cannot_be_a_mark_is_asked_again(typed):
    with pytest.raises(ValueError, match="not a mark"):
        forms.marks(typed)


def test_education_is_checked_and_leaves_the_other_details_alone(buddy_home):
    today = date(2026, 12, 31)
    forms.save_details(MINE)
    forms.save_education({"cgpa": "84", "class10_year": "2019", "class12_year": "2021"}, today)
    assert forms.details() == MINE | {"cgpa": "84%", "class10_year": "2019", "class12_year": "2021"}
    for wrong in ({"class12_year": "2018"}, {"class10_year": "2030"}, {"class10_year": "last year"}):
        with pytest.raises(ValueError, match=r"year|class 10"):
            forms.save_education({"class10_year": "2019"} | wrong, today)
    forms.save_education({"cgpa": ""}, today)
    assert "cgpa" not in forms.details()


@pytest.mark.parametrize(
    ("label", "answer"),
    [
        ("Class 12 percentage", "88%"),
        ("12th marks *", "88%"),
        ("Percentage in 10th", "9.2"),
        ("10th Standard Percentage", "9.2"),
        ("CGPA/Percentage", "84%"),
        ("CGPA", ""),  # a percentage is no answer to it
        ("Marks", ""),
        ("10 years of experience?", ""),
    ],
)
def test_forms_that_ask_for_school_marks_are_answered(label, answer):
    mine = {"cgpa": "84%", "class12_marks": "88%", "class10_marks": "9.2"}
    assert forms.known_answer(forms.Question("q", label, "text", True), mine, {}) == answer
