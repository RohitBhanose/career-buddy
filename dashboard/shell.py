"""The frame around every page: the side menu, with counts of what is waiting."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from career_buddy import config
from career_buddy.coach import match
from dashboard import data, ui

ICON = Path(__file__).with_name("assets") / "icon.png"
ICONS = {
    "today": ":material/today:",
    "jobs": ":material/work:",
    "check-a-job": ":material/fact_check:",
    "apply": ":material/draft:",
    "applications": ":material/checklist:",
    "my-resume": ":material/badge:",
    "coach": ":material/school:",
    "preferences": ":material/tune:",
    "companies": ":material/apartment:",
    "layoffs-and-hiring": ":material/swap_vert:",
    "radar": ":material/trending_up:",
    "data-health": ":material/monitor_heart:",
}
GROUPS = (
    ("", ("today", "jobs", "check-a-job", "apply", "applications")),
    ("You", ("my-resume", "coach", "preferences")),
    ("Market", ("companies", "layoffs-and-hiring", "radar")),
)


def counts(key: data.Stamp) -> dict[str, str]:
    """Menu address -> a label for what is waiting there. Both are about me, so not in public mode."""
    if key.public:
        return {}
    now = len(match.group_openings(data.ranked(key)))
    due = len(data.tracked_applications(key)[1])
    found = {"jobs": ui.badge(str(now), "yellow") if now else "", "applications": ""}
    if due:
        found["applications"] = ui.badge(f"{due} due", "orange")
    return found


def entry(address: str, waiting: dict[str, str], here: str) -> None:
    """One line of the menu. The open page has its own key, so that the stylesheet can mark it."""
    path, title, _, private = next(page for page in ui.PAGES if page[2] == address)
    if private and config.is_public_mode():
        return
    with st.container(key=f"{'navhere' if title == here else 'nav'}_{address}"):
        label = f"{title} {waiting.get(address, '')}".strip()
        st.page_link(path, label=label, icon=ICONS[address], width="stretch")


SETUP_STEPS = {
    "studies": "Your studies",
    "education": "Your education",
    "skills": "Your skills",
    "wishes": "Jobs you want",
    "claude": "AI help, if you like",
    "jobs": "Your first jobs",
}


def brand() -> None:
    with st.container(key="brand", horizontal=True, vertical_alignment="center"):
        st.image(str(ICON), width=30)
        st.markdown("**Career Buddy**", width="content")


def setup_menu(step: str) -> None:
    """The side of the setup: where I am in it. The stylesheet marks the bold line as the open step."""
    names = list(SETUP_STEPS)
    done = names.index(step)
    lines = [
        f"1. {'~~' if place < done else '**' if place == done else ''}{title}"
        f"{'~~' if place < done else '**' if place == done else ''}"
        for place, title in enumerate(SETUP_STEPS.values())
    ]
    with st.sidebar, st.container(key="menu"):
        brand()
        with st.container(key="setup_steps"):
            st.markdown("\n".join(lines))
        with st.container(key="menu_foot"):
            st.caption("Your answers stay on this computer.")


def side_menu(key: data.Stamp, here: str) -> None:
    """`here` is the title of the open page."""
    waiting = counts(key)
    with st.sidebar, st.container(key="menu"):
        brand()
        for number, (name, addresses) in enumerate(GROUPS):
            with st.container(key=f"menu_group_{number}"):
                if name:
                    st.caption(name)
                for address in addresses:
                    entry(address, waiting, here)
        with st.container(key="menu_foot"):
            entry("data-health", waiting, here)
            st.caption(f"Jobs collected {data.overview(key)['collected']}")
