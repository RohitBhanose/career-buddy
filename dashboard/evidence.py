"""Adding the two things my skills are read from. Shared by the setup and the My resume page."""

from __future__ import annotations

import streamlit as st

from career_buddy.me import github, resume
from dashboard import data, ui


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
