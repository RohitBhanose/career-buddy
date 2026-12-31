"""Preferences: the answers from the setup, to change at any time."""

from __future__ import annotations

import streamlit as st

from career_buddy import background, config, fields
from career_buddy.apply import forms
from career_buddy.classify.pipeline import method_version
from career_buddy.me import profile
from dashboard import data, progress, questions, ui


def save(values: dict) -> None:
    before, field, old = method_version(), fields.active(), data.profile()
    profile.save(values)
    questions.keep_degree(old, values)
    if fields.active() != field:  # other employers and searches, so the stored posts are not enough
        data.use_field()
        background.start(background.FIRST)
        return
    # Roles and hours are used when a page is drawn. Anything else changes who may apply, so sort again.
    if method_version() != before:
        background.start(background.SORT)


def sorting() -> bool:
    """While the jobs are sorted again. Returns whether that is still going on."""
    if waiting := background.waits():
        next_up = (
            "jobs in your new field are read" if waiting == background.FIRST else "your jobs are sorted again"
        )
        ui.empty(
            f"Your answers are saved. Other work is still going on, and {next_up} in a few minutes, as soon as "
            "that is done.",
            "waiting",
        )
        return False
    found = background.state()
    if not found or found["ready"] or not background.is_running(found):
        return False
    with st.container(key="card_sorting"):
        if found["kind"] == background.FIRST:
            st.subheader("Finding jobs in your new field")
            st.markdown(
                "Its employers and searches are read now. The other pages fill up as soon as that is done."
            )
        elif found["kind"] == background.DAILY:
            st.subheader("Reading today's jobs")
            st.markdown("The other pages show the old list until this is done.")
        else:
            st.subheader("Sorting your jobs again")
            st.markdown(
                "Every stored post is compared with your new answers. The other pages show the old list until then."
            )
        progress.watch()
    return True


def render() -> None:
    if config.is_public_mode():
        ui.private_page("Preferences", "This page")
        return
    ui.header("Preferences", "These answers decide which jobs you see and in which order.")
    busy = sorting()
    mine = data.profile()
    with st.container(key="setup"):
        if st.button("Go through the setup again", disabled=busy):
            profile.go_again({"field": fields.active(), "method": method_version()})
            st.rerun()
        st.subheader("Your studies")
        studies = questions.studies(mine)
        st.subheader("Jobs you want")
        wishes = questions.wishes(mine)
        pressed = st.button("Save", type="primary", disabled=busy, key="save_preferences")
        if pressed and ui.save(lambda: save(studies() | wishes()), "Saved."):
            st.rerun()
        st.subheader("Your education")
        save_education = questions.education(forms.details())
        if st.button("Save my education", type="primary"):
            ui.save(save_education, "Saved.")
        st.subheader("New jobs every day")
        choose = questions.daily()
        if st.button("Save the daily choice", type="primary"):
            ui.save(choose, "Saved.")
        st.subheader("More jobs in India")
        questions.more_jobs()
        st.subheader("Job alerts by email")
        questions.job_alerts()
        st.subheader("AI help")
        questions.ai_help()


render()
