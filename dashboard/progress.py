"""How far the work in the background is, drawn again every second or two while it runs."""

from __future__ import annotations

import re
from typing import Any

import streamlit as st

from career_buddy import background
from dashboard import ui

WORDS = {
    "Company job boards": "Job boards of the companies on the watchlist",
    "Employers on Keka": "Indian employers that use Keka",
    "Student list": "Internships and new-graduate jobs for students",
    "Himalayas remote jobs": "Remote jobs from Himalayas",
    "Adzuna": "Adzuna",
    "Job-alert emails": "Job-alert emails",
    "Hacker News jobs": "Jobs posted on Hacker News",
    "Classify jobs": "Working out which ones fit you",
    "Rebuild database": "Putting your list together",
}
OPTIONAL = ("Adzuna", "Job-alert emails")  # most people do not set these up, so they show only when used
ICONS = {
    "waiting": ":gray[:material/radio_button_unchecked:]",
    "running": ":green[:material/progress_activity:]",
    "ok": ":green[:material/check_circle:]",
    "partial": ":orange[:material/error:]",
    "failed": ":orange[:material/error:]",
    "skipped": ":gray[:material/remove:]",
}
_ROWS = re.compile(r"^([\d,]+) rows")


def line(step: dict[str, Any]) -> str:
    note = ""
    if step["status"] in ("ok", "partial") and (rows := _ROWS.match(step["detail"])):
        note = f"{rows[1]} {'sorted' if step['name'] == 'Classify jobs' else 'jobs'}"
    if step["status"] == "partial":
        note = f"{note}, some parts did not answer".removeprefix(", ")
    if step["status"] == "failed":
        note = "did not work this time"
    words = WORDS.get(step["name"], step["name"])
    return f"- {ICONS[step['status']]} {words}{f' :gray[{note}]' if note else ''}"


def steps(found: dict[str, Any]) -> None:
    shown = [s for s in found["steps"] if s["needed"] and (s["name"] not in OPTIONAL or s["status"] == "ok")]
    with st.container(key="work_steps"):
        st.markdown("\n".join(line(step) for step in shown) or "Starting")
    if bad := [step for step in shown if step["status"] == "failed"]:
        with st.expander("What went wrong"):
            for step in bad:
                st.markdown(f"**{WORDS.get(step['name'], step['name'])}**  \n{ui.esc(step['detail'], 300)}")


@st.fragment(run_every=1.5)
def watch() -> None:
    """Only this part of the page is drawn again, until the jobs can be shown."""
    found = background.state()
    if not found or found["ready"] or not background.is_running(found):
        st.rerun()
    steps(found)
