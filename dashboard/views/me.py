"""My resume: what I can do, where that shows, and how it compares with the roles I want."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from career_buddy import clock
from career_buddy.apply import forms
from career_buddy.coach import match
from career_buddy.me import github, resume, skillset
from career_buddy.me.pdf import PrintingFailed
from dashboard import data, ui

PROOF_WORDS = {
    "job": "job",
    "project": "project",
    "code": "code",
    "described": "mentioned in",
    "listed": "listed under",
    "profile": "from",
}


# --- Adding the two sources ----------------------------------------------------------------------


def upload_box(label: str) -> None:
    file = st.file_uploader(label, type=list(resume.FILE_TYPES), key="resume_upload", max_upload_size=10)
    if file and st.session_state.get("resume_read") != file.file_id:
        with st.spinner("Reading your resume"):
            try:
                data.upload_resume(file.name, file.getvalue())
            except ValueError as exc:
                st.error(ui.esc(str(exc)))
                return
        st.session_state["resume_read"] = file.file_id
        st.session_state.pop("resume_text", None)
        st.rerun()


def github_box(current: str) -> None:
    with st.form("github", border=False):
        user = st.text_input("GitHub user name or link", value=current, placeholder="github.com/your-name")
        pressed = st.form_submit_button("Read my GitHub", type="primary", icon=":material/code:")
    if pressed:
        bar = st.progress(0.0, "Asking GitHub for your repositories")
        try:
            data.read_github(user, lambda part, name: bar.progress(part, f"Reading {ui.esc(name)}"))
        except github.GitHubProblem as exc:
            bar.empty()
            st.error(ui.esc(str(exc)))
            return
        st.rerun()


def first_visit(mine: data.Me) -> None:
    ui.header(
        "My resume",
        "Add it once. Career Buddy reads what you can do, scores every posting against it, and fits the "
        "resume to each job you choose.",
    )
    left, right = st.columns(2, gap="large")
    with left, st.container(key="card_resume"):
        st.subheader("Your resume")
        upload_box("PDF, Word or text file")
    with right, st.container(key="card_github"):
        st.subheader("Your GitHub")
        github_box((mine.github or {}).get("user", ""))
        st.caption("Reads your public repositories, not forks: languages, imports and dependency files.")
    st.caption(
        "Both stay in the `private` folder on this computer, which git ignores. Nothing from your resume is sent "
        "anywhere until you approve an application or ask Claude for better wording."
    )


# --- What I can do -------------------------------------------------------------------------------


def shown_by(skill: skillset.Skill) -> str:
    """The strongest two places, in words."""
    order = {kind: place for place, kind in enumerate(PROOF_WORDS)}
    proofs = sorted(skill.proofs, key=lambda p: order[p.kind])
    parts = [f"{PROOF_WORDS[p.kind]} {p.where}" for p in proofs[:2]]
    if len(proofs) > 2:
        parts.append(f"{len(proofs) - 2} more")
    text = ui.sentence("; ".join(parts)) if parts else "You added it"
    return f"{text}. Level set by you" if skill.chosen and parts else text


def standing(key: data.Stamp, mine: data.Me) -> None:
    st.subheader("Where you stand for the roles you want")
    found = data.standing(key, mine.levels)
    if not found:
        ui.empty("No preferred roles are listed in `config/profile.yaml`.", "standing")
        return
    known = [role for role in found if role.asked]
    if known:
        ui.skill_key()
        with st.container(key="list_standing"):
            for role in known:
                standing_row(role)
    thin = [f"{match.role_name(role.role)} ({role.postings})" for role in found if not role.asked]
    if thin:
        st.caption(
            f"Not enough data yet for {', '.join(thin)}: {skillset.MIN_POSTINGS} postings that are open to you and "
            "name skills are needed. The numbers in brackets are what is stored today."
        )


def standing_row(role: skillset.Standing) -> None:
    """One role, laid out like a posting: how many of its skills I have, then each of them."""
    with st.container(key=f"jobrow_stand_{role.role}"):
        st.markdown(f"**{role.have}**  \nof {len(role.asked)}")
        st.markdown(
            f"**{ui.sentence(match.role_name(role.role))}**  \n"
            f"The {len(role.asked)} skills that its {role.postings} postings open to you ask for most"
        )
        st.markdown("&nbsp;")
        st.markdown(ui.skill_items([(skill, level) for skill, _, level in role.asked]))


def skills_table(mine: data.Me) -> None:
    st.subheader("Your skills")
    counts = {level: sum(s.level == level for s in mine.skills) for level in skillset.LEVELS}
    st.markdown(
        f"{counts['have']} you have, {counts['learning']} you are learning. You *have* a skill when a job, a "
        "project or your code uses it and a second place backs that up. Change any level that is wrong."
    )
    frame = pd.DataFrame(
        {
            "Skill": [s.name for s in mine.skills],
            "Level": [s.level for s in mine.skills],
            "Shown by": [shown_by(s) for s in mine.skills],
        }
    )
    edited = st.data_editor(
        frame,
        hide_index=True,
        height="content" if len(frame) <= 25 else 860,
        disabled=["Skill", "Shown by"],
        column_config={
            "Skill": st.column_config.TextColumn(width="small"),
            "Level": st.column_config.SelectboxColumn(
                options=list(skillset.LEVELS), required=True, width="small"
            ),
            "Shown by": st.column_config.TextColumn(width="large"),
        },
        key=f"levels_{len(frame)}",
    )
    changed = [
        (skill.id, level)
        for skill, level in zip(mine.skills, edited["Level"], strict=True)
        if level != skill.level
    ]
    if changed:
        for skill, level in changed:
            data.set_level(skill, level)
        st.toast("Level saved. Every page uses it.", icon=":material/check:")
        st.rerun()


# --- The text, the files and my details ----------------------------------------------------------


def text_tab(mine: data.Me) -> None:
    left, right = st.columns([1.1, 1], gap="large")
    with left:
        st.markdown(
            "This is what was read. Correct anything that is wrong, because every application starts from it. "
            "`##` starts a section, `###` a project or job as *title | tools | dates*, and `-` a line under it."
        )
        text = st.text_area(
            "Resume text",
            resume.to_markdown(mine.resume),
            height=620,
            key="resume_text",
            label_visibility="collapsed",
        )
        pressed = st.button("Save the text", type="primary")
        if pressed and ui.save(lambda: data.save_resume(text), "Saved. Your skills were read again."):
            st.rerun()
    with right, st.container(key="paper_master"):
        try:
            printed = data.print_resume((resume.to_markdown(mine.resume),))
        except PrintingFailed as exc:
            ui.empty(ui.esc(str(exc)), "printing")
            return
        st.image(printed.picture, width="stretch")


def details_tab(mine: data.Me) -> None:
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Details that forms ask for")
        with st.form("details", border=False):
            values = {
                field: st.text_input(label, value=mine.details.get(field, ""), key=f"detail_{field}")
                for field, label in forms.DETAIL_FIELDS.items()
            }
            pressed = st.form_submit_button("Save my details", type="primary")
        if pressed:
            ui.save(lambda: forms.save_details(values), "Details saved.")
    with right:
        st.subheader("Answers you gave before")
        saved = forms.saved_answers()
        if not saved:
            st.markdown(
                "None yet. When you answer a question on the Apply page, the answer can be kept for the next form."
            )
        for key, row in saved.items():
            with st.container(horizontal=True, vertical_alignment="center", key=f"answer_{key[:40]}"):
                st.markdown(f"**{ui.esc(row['label'], 120)}**  \n{ui.esc(row['answer'], 200)}")
                st.button("Forget", key=f"forget_{key}", on_click=forms.forget, args=(key,), type="tertiary")
        st.caption(
            "Agreements and questions about gender, race, disability and the like are never kept and never "
            "filled in for you."
        )


def when(text: str | None) -> str:
    return clock.show(datetime.fromisoformat(text)) if text else "an unknown time"


def files_tab(mine: data.Me) -> None:
    left, right = st.columns(2, gap="large")
    with left, st.container(key="card_resume"):
        st.subheader("Your resume")
        file = data.resume_file() or {}
        st.markdown(f"{ui.esc(file.get('name') or 'Your resume')}, read {when(file.get('read_at'))}.")
        upload_box("Replace it with a newer file")
        st.caption("A new file replaces the text, including your corrections.")
    with right, st.container(key="card_github"):
        st.subheader("Your GitHub")
        code = mine.github
        if code:
            count = len(code["repos"])
            line = (
                f"{ui.esc(code['user'])}: {count} of your {code['own']} public repositories read "
                f"{when(code['read_at'])}."
            )
            if code["forks"]:
                line += f" Forks left out: {code['forks']}."
            if code["unread"]:
                line += f" Not read: {ui.esc(', '.join(code['unread']), 200)}."
            st.markdown(line)
        address = mine.details.get("github", "").rstrip("/")
        github_box(code["user"] if code else address.rsplit("/", 1)[-1])


def next_step(mine: data.Me) -> None:
    if not mine.github:
        ui.empty(
            "Your GitHub is not read yet. Code is the strongest proof of a skill, so add it under **Files**.",
            "github",
        )


def render() -> None:
    key = data.stamp()
    if key.public:
        ui.private_page("My resume", "This page")
        return
    mine = data.me()
    if not mine.resume:
        first_visit(mine)
        return
    ui.header(
        "What you can do",
        f"{ui.esc(mine.details.get('name') or mine.resume.name)}, judged from your resume"
        f"{' and your public code' if mine.github else ''}. Every page of Career Buddy uses this.",
    )
    skills, text, details, files = st.tabs(["Skills", "Resume text", "Details and answers", "Files"])
    with skills:
        next_step(mine)
        standing(key, mine)
        skills_table(mine)
        st.page_link("views/apply.py", label="Choose a job to apply to", icon=":material/arrow_forward:")
    with text:
        text_tab(mine)
    with details:
        details_tab(mine)
    with files:
        files_tab(mine)


render()
