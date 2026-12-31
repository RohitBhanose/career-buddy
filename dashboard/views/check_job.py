"""Check a job: paste a post found anywhere, and see how it fits my resume and what to improve first."""

from __future__ import annotations

import streamlit as st

from career_buddy import manual
from dashboard import data, ui

LIST, CHOSEN = "mine", "chosen_mine"


def add_form(first: bool) -> None:
    """The post as text. Nothing is read from the site it came from."""
    with st.form("add_job", border=False, enter_to_submit=False):
        left, right = st.columns(2)
        title = left.text_input("Job title", placeholder="Data Analyst Intern")
        company = right.text_input("Company")
        text = st.text_area(
            "The whole post", height=220, placeholder="Copy the full text of the post and paste it here"
        )
        left, middle, right = st.columns([2, 2, 1.4])
        place = left.text_input("Place (optional)", placeholder="Pune, India, or Remote")
        link = middle.text_input("Link (optional)", placeholder="https://")
        kind = right.selectbox("Kind", list(manual.KINDS), index=len(manual.KINDS) - 1)
        pressed = st.form_submit_button("Check this job", type="primary", icon=":material/fact_check:")
    st.caption("The post stays on this computer. The site it came from is not contacted.")
    if pressed:
        added: list[str] = []
        fields = {
            "title": title,
            "company": company,
            "text": text,
            "place": place,
            "link": link,
            "kind": kind,
        }
        with st.spinner("Comparing the post with your resume"):
            saved = ui.save(lambda: added.append(data.add_job(**fields)), "Job added.")
        if saved:
            st.session_state[CHOSEN] = added[0]
            st.session_state["adding_job"] = False
            st.rerun()
    if not first and st.button("Cancel", type="tertiary"):
        st.session_state["adding_job"] = False
        st.rerun()


def remove(job_id: str) -> None:
    if ui.save(lambda: data.remove_job(job_id), "Job removed."):
        st.session_state.pop(CHOSEN, None)


def results(key: data.Stamp, items: list) -> None:
    """The jobs I added, and beside them the chosen one with its score and what to improve."""
    ids = [item.job["job_id"] for item in items]
    chosen = next((item for item in items if item.job["job_id"] == st.session_state.get(CHOSEN)), items[0])
    with st.container(key=f"split_{LIST}"):
        with st.container(key=f"list_{LIST}"):
            for item in items:
                ui.pick_row(key, item.job, item, LIST, item is chosen)
        with st.container(key=f"detail_{LIST}"):
            ui.job_detail(key, chosen.job, chosen, chosen.label, LIST, ids)
            st.button(
                "Remove this job",
                key="remove_job",
                type="tertiary",
                icon=":material/delete:",
                on_click=remove,
                args=(chosen.job["job_id"],),
            )


def render() -> None:
    key = data.stamp()
    if key.public:
        ui.private_page("Check a job", "This page")
        return
    ui.header(
        "Check a job",
        "Found a job on LinkedIn, Naukri, Internshala or a college notice? Paste it here to get a match score "
        "and a list of what to improve before you apply.",
    )
    items = [item for item in data.scored(key) if item.job["source"] == manual.SOURCE]
    if not items or st.session_state.get("adding_job"):
        with st.container(key="card_add_job"):
            add_form(first=not items)
    elif st.button("Check another job", type="primary", icon=":material/add:"):
        st.session_state["adding_job"] = True
        st.rerun()
    if items:
        results(key, items)


render()
