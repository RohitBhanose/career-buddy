"""Applications: what you applied to and what needs a follow-up. Writes only through the tracker."""

from __future__ import annotations

from collections import Counter

import pandas as pd
import streamlit as st

from career_buddy.coach import applications
from dashboard import data, ui

TYPED = "Type it myself"


def add_form(key: data.Stamp) -> None:
    suggested = {item.job["job_id"]: item.job for item in data.ranked(key)[:100]}
    with st.form("add", clear_on_submit=True, border=False):
        job_id = st.selectbox(
            "Job",
            [TYPED, *suggested],
            format_func=lambda i: (
                i if i == TYPED else f"{suggested[i]['title']} at {suggested[i]['company_name']}"
            ),
        )
        st.caption("Pick a stored posting, or choose to type it and fill in the next three boxes.")
        company = st.text_input("Company")
        title = st.text_input("Job title")
        url = st.text_input("Link")
        left, right = st.columns(2)
        status = left.selectbox("Status", applications.STATUSES)
        follow_up = right.date_input("Follow up on (optional)", value=None, format="YYYY-MM-DD")
        notes = st.text_area("Notes", height=80)
        submitted = st.form_submit_button("Save application", type="primary")
    if submitted:
        ui.save(
            lambda: data.add_application(
                job_id=None if job_id == TYPED else job_id,
                company=company.strip() or None,
                title=title.strip() or None,
                url=url.strip() or None,
                status=status,
                notes=notes.strip() or None,
                follow_up_on=follow_up,
            ),
            "Application saved.",
        )


def update_form(tracked: list[dict]) -> None:
    by_id = {row["app_id"]: row for row in tracked}
    with st.form("update", clear_on_submit=True, border=False):
        app_id = st.selectbox(
            "Application",
            list(by_id),
            format_func=lambda i: f"{by_id[i]['title']} at {by_id[i]['company_name']} ({by_id[i]['status']})",
        )
        status = st.selectbox("New status", ["Keep the same", *applications.STATUSES])
        follow_up = st.date_input("New follow-up date (optional)", value=None, format="YYYY-MM-DD")
        notes = st.text_area("Replace the notes (leave empty to keep them)")
        submitted = st.form_submit_button("Save changes", type="primary")
    if submitted:
        ui.save(
            lambda: data.update_application(
                app_id,
                status=None if status == "Keep the same" else status,
                notes=notes.strip() or None,
                follow_up_on=follow_up,
            ),
            "Changes saved.",
        )


def progress(tracked: list[dict]) -> None:
    """How many applications stand at each stage, in the order they normally move."""
    counts = Counter(row["status"] for row in tracked)
    with st.container(key="stages"):
        st.markdown("\n".join(f"- **{counts[status]}** {status}" for status in applications.STATUSES))


def overview(tracked: list[dict], due: list[dict]) -> None:
    if not tracked:
        ui.empty(
            "Nothing tracked yet. Press **Track this job** under Details on any posting, or fill in the form.",
            "applications",
        )
        st.page_link("views/jobs.py", label="Find a job to track", icon=":material/list:")
        return
    progress(tracked)
    st.subheader("Follow up")
    if not due:
        st.markdown("No follow-up is due.")
    for row in due:
        st.markdown(ui.follow_up(row))
    st.subheader("All applications")
    table = pd.DataFrame(
        {
            "Job": [row["title"] for row in tracked],
            "Company": [row["company_name"] for row in tracked],
            "Status": [row["status"] for row in tracked],
            "Since": [row["status_date"] for row in tracked],
            "Follow up": [row["follow_up_on"] for row in tracked],
            "Notes": [row["notes"] for row in tracked],
            "Link": [row["url"] for row in tracked],
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={"Link": st.column_config.LinkColumn(display_text="open")},
    )


def render() -> None:
    if data.stamp().public:
        ui.private_page("Applications", "The application tracker")
        return
    ui.header(
        "Applications",
        "A record of what you did, and what needs a follow-up. It never applies or messages anyone.",
    )
    # Filled after the forms, so that a change made just now already shows.
    current, forms = st.columns([1.7, 1], gap="large")
    with forms, st.container(key="card_forms"):
        tracked = data.tracked_applications(data.stamp())[0]
        if tracked:
            add, change = st.tabs(["Add", "Update"])
            with add:
                add_form(data.stamp())
            with change:
                update_form(tracked)
        else:
            st.subheader("Add an application")
            add_form(data.stamp())
    with current:
        overview(*data.tracked_applications(data.stamp()))


render()
