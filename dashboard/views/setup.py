"""The first visit: six short steps from nothing to a list of jobs, without opening a file."""

from __future__ import annotations

from collections.abc import Callable

import streamlit as st

from career_buddy import background, config, fields
from career_buddy.apply import forms
from career_buddy.classify.pipeline import method_version
from career_buddy.me import profile
from dashboard import data, evidence, progress, questions, shell, ui

STEPS = profile.STEPS


def mine() -> dict:
    """My answers so far. Empty before the first step is saved."""
    try:
        return config.profile()
    except config.NoProfile:
        return {}


def go(step: str | None) -> None:
    profile.go_to(step)
    st.rerun()


def buttons(step: str, save: Callable[[], object] | None = None, label: str = "Continue") -> None:
    """Back and on. The next step opens only when this one could be saved."""
    place = STEPS.index(step)
    problem = None
    with st.container(key="setup_buttons", horizontal=True):
        if place and st.button("Back", icon=":material/arrow_back:"):
            go(STEPS[place - 1])
        if not place and profile.before() and st.button("Leave the setup", icon=":material/close:"):
            finish()
        if st.button(label, type="primary", key=f"next_{step}"):
            try:
                if save:
                    save()
            except ValueError as exc:
                problem = str(exc)
            else:
                go(STEPS[place + 1])
    if problem:
        st.error(ui.esc(problem))


def finish() -> None:
    """Close a setup that was opened again, and bring the stored jobs in line with the new answers."""
    before = profile.before() or {}
    if before.get("field") != fields.active():
        background.start(background.FIRST)
    elif before.get("method") != method_version():
        background.start(background.SORT)
    go(None)


def studies() -> None:
    ui.header(
        "What do you study?",
        "Career Buddy reads each job post for who may apply, and compares that with your degree and year.",
    )
    before = mine()
    answers = questions.studies(before)

    def save() -> None:
        values = answers()
        old = profile.suggested_roles(before.get("field"), before.get("specialization"))
        if before.get("preferred_roles") == old:  # never touched, so the suggestion follows the studies
            values["preferred_roles"] = profile.suggested_roles(values["field"], values["specialization"])
        field = fields.active()
        profile.save(values)
        questions.keep_degree(before, values)
        if fields.active() != field:
            data.use_field()

    buttons("studies", save)


def education() -> None:
    ui.header(
        "Your education so far",
        "Application forms in India often ask for this. Fill in what you like, and leave the rest empty.",
    )
    save = questions.education(forms.details())
    st.caption(
        "It stays in the `private` folder on this computer. It answers the same questions in application forms, "
        "which you check before anything is sent. It is not added to your resume."
    )
    buttons("education", save)


def skills() -> None:
    me = data.me()
    ui.header(
        "What can you do?",
        "Your resume shows most of it. Check what was found, because jobs are ranked by these skills.",
    )
    if me.resume:
        file = (data.resume_file() or {}).get("name") or "Your resume"
        with st.container(key="said_back"):
            st.markdown(
                f"Read from **{ui.esc(file)}**: {len(me.skills)} skills. Move or remove what is wrong."
            )
        with st.expander("Use another file, or add your GitHub"):
            evidence.upload_box("PDF, Word or text file")
            evidence.github_box((me.github or {}).get("user", ""))
    else:
        evidence.upload_box("Your resume, as a PDF, Word or text file")
        st.caption(
            "It is read on this computer and kept in the `private` folder. No resume yet? Choose your skills below."
        )
    save = questions.skills(me)
    buttons("skills", save)


def wishes() -> None:
    ui.header("Which jobs do you want?", "The roles are a suggestion from your studies. Change anything.")
    answers = questions.wishes(mine())
    buttons("wishes", lambda: profile.save(answers()))


def claude() -> None:
    ui.header(
        "Do you want help from an AI?",
        "Everything works without it. With your own key, for example from Google, OpenAI or Anthropic, it reads posts that do not clearly say who can apply, "
        "and suggests clearer wording for your resume when you ask for it.",
    )
    questions.ai_help()
    with st.expander("What is sent to the AI service"):
        st.markdown(
            "- For an unclear post: its text, with your degree, year of study and country. Not your name.\n"
            "- When you press the wording button: the summary and bullet points of your resume and the post. "
            "Not your contact details."
        )
    on = config.settings()["llm"]["provider"] != "none"
    buttons("claude", label="Continue" if on else "Continue without AI")


def all_set() -> None:
    """The end of a setup that was opened again: the jobs are already here."""
    before = profile.before() or {}
    if before.get("field") != fields.active():
        text = "You chose another field, so its employers are read now. That takes a few minutes."
    elif before.get("method") != method_version():
        text = (
            "Your stored jobs are sorted again with the new answers. The old list stays until that is done."
        )
    else:
        text = "Your answers are saved."
    ui.header("You are all set", text)
    with st.container(key="setup_buttons", horizontal=True):
        if st.button("Back", icon=":material/arrow_back:"):
            go("claude")
        if st.button("Open Career Buddy", type="primary", icon=":material/arrow_forward:"):
            finish()


def first_jobs() -> None:
    if profile.before():
        all_set()
        return
    found = background.state()
    if found and found["kind"] != background.FIRST:
        found = None
    running = background.is_running(found) if found else False
    if found and running and not found["ready"]:
        ui.header(
            "Finding your first jobs", "You can close the window. It goes on, and you can look again later."
        )
        progress.watch()
        return
    if found and found["ready"] and (running or found["finished"]):
        done(found)
        return
    stopped = found is not None
    ui.header(
        "It stopped before it was done" if stopped else "Ready to find your first jobs",
        "What was read is kept. Start again to finish it."
        if stopped
        else "Career Buddy now reads public job boards and sorts every post for you. The first time takes a few "
        "minutes. Nothing about you is sent to them.",
    )
    with st.container(key="setup_buttons", horizontal=True):
        if st.button("Back", icon=":material/arrow_back:"):
            go("claude")
        if st.button("Find my jobs", type="primary", icon=":material/search:"):
            background.start(background.FIRST)
            st.rerun()


def done(found: dict) -> None:
    data.ensure_current(patient=True)
    key = data.stamp()
    stored, now = data.overview(key)["open"], len(data.ranked(key))
    later = len(data.ranked(key, "eligible_later"))
    if not stored:
        ui.header("No jobs could be read", "Check your internet connection, then try again.")
        progress.steps(found)
        if st.button("Try again", type="primary", disabled=background.is_running()):
            background.start(background.FIRST)
            st.rerun()
        return
    ui.header(
        f"{now:,} {'job' if now == 1 else 'jobs'} you can apply for today"
        if now
        else "Nothing to apply for yet"
    )
    st.markdown(
        f"{stored:,} open posts were read. {later:,}{' more' if now else ''} are open to you later, when you are further in your "
        "studies or have finished."
    )
    progress.steps(found)
    st.caption("Company news is still being collected and appears by itself.")
    with st.expander("Get more jobs in India with an Adzuna key"):
        questions.more_jobs()
    st.subheader("New jobs every day")
    choose = questions.daily()
    opened = st.button("Open Career Buddy", type="primary", icon=":material/arrow_forward:")
    if opened and ui.save(choose, "Career Buddy is ready."):
        go(None)


step = profile.open_step() or profile.FIRST_STEP
shell.setup_menu(step)
with st.container(key="setup"):
    {
        "studies": studies,
        "education": education,
        "skills": skills,
        "wishes": wishes,
        "claude": claude,
        "jobs": first_jobs,
    }[step]()
