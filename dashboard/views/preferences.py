"""Preferences: the answers from the setup, to change at any time."""

from __future__ import annotations

import streamlit as st

from career_buddy import background, config
from career_buddy.classify.pipeline import method_version
from career_buddy.me import profile
from dashboard import data, progress, questions, ui


def save(values: dict) -> None:
    before = method_version()
    profile.save(values)
    # Roles and hours are used when a page is drawn. Anything else changes who may apply, so sort again.
    if method_version() != before:
        background.start(background.SORT)


def sorting() -> bool:
    """While the jobs are sorted again. Returns whether that is still going on."""
    if background.sort_is_waiting():
        ui.empty(
            "Your answers are saved. Company news is still being collected, and your jobs are sorted again in a "
            "few minutes, as soon as the current part is done.",
            "waiting",
        )
        return False
    found = background.state()
    if not found or found["ready"] or not background.is_running(found):
        return False
    with st.container(key="card_sorting"):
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
        st.subheader("Your studies")
        studies = questions.studies(mine)
        st.subheader("Jobs you want")
        wishes = questions.wishes(mine)
        pressed = st.button("Save", type="primary", disabled=busy, key="save_preferences")
        if pressed and ui.save(lambda: save(studies() | wishes()), "Saved."):
            st.rerun()
        st.subheader("Claude")
        questions.claude()


render()
