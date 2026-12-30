"""Career Buddy dashboard. Run with: uv run streamlit run dashboard/app.py"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import streamlit as st  # noqa: E402

from career_buddy import config  # noqa: E402
from career_buddy.me import profile  # noqa: E402
from dashboard import data, shell, ui  # noqa: E402

HOME = ui.PAGES[0][2]


def go_home() -> None:
    st.switch_page(ui.PAGES[0][0])


st.set_page_config(page_title="Career Buddy", page_icon=str(shell.ICON), layout="wide")
st.html(Path(__file__).with_name("style.css"))
if profile.open_step():
    st.navigation([st.Page("views/setup.py", title="Set up", default=True)], position="hidden").run()
    st.stop()
pages = [
    st.Page(
        path,
        title=title,
        url_path="home" if address == HOME else address,  # the first page itself is served at "/"
        default=address == HOME,
        # Hidden, not removed: a saved address still opens and says why there is nothing to see.
        visibility="hidden" if private and config.is_public_mode() else "visible",
    )
    for path, title, address, private in ui.PAGES
]
# Streamlit never serves the first page under its own name, so this sends /today to it.
pages.append(st.Page(go_home, title=ui.PAGES[0][1], url_path=HOME, visibility="hidden"))
page = st.navigation(pages, position="hidden")  # shell.py draws the menu, because it shows counts
warning = data.ensure_current(patient=True)
shell.side_menu(data.stamp(), page.title)
if warning:
    st.warning(warning)
page.run()
