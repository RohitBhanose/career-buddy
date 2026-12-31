"""Data health: what is stale or broken, how much is stored, and whose data this is."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from career_buddy import clock
from career_buddy.reports import common
from dashboard import data, ui

LEVELS = {"problem": ("Problem", "orange"), "warning": ("Warning", "orange"), "info": ("Note", "gray")}
BOARD = "board:"

CREDITS = (
    "- Company job boards: the public posting APIs of Greenhouse, Lever, Ashby, SmartRecruiters and Workable, "
    "the job feeds on employers' own sites and the careers pages on Keka. Each posting links back to the company's page.\n"
    "- Addresses of most boards beyond the watchlist: [StoreSignal ATS job boards directory]"
    "(https://github.com/storesignalhq/ats-job-boards), CC BY 4.0.\n"
    "- US layoff notices: [CanaryWhistle us-warn-layoffs]"
    "(https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs), CC BY 4.0. US only, may lag.\n"
    "- Market series: [Indeed Hiring Lab](https://github.com/hiring-lab), CC BY 4.0. India is not included.\n"
    "- Role and skill history: [Hacker News 'Who is hiring?' threads]"
    "(https://news.ycombinator.com/submitted?id=whoishiring), read through the Algolia API.\n"
    "- Company news: GDELT and public news feeds. Each event links to its article.\n"
    "- Headcount: company filings, fact sheets and named news reports, linked beside each figure."
)
PRIVATE_CREDITS = (
    f"- [Himalayas]({common.HIMALAYAS_URL}): remote jobs. Private use with a visible credit; not passed on.\n"
    "- [Adzuna](https://www.adzuna.in): private use only. Their terms require a licence to publish "
    "figures from their listings.\n"
    "- [speedyapply student list](https://github.com/speedyapply/2027-AI-College-Jobs): no licence file, "
    "so private use only and never republished.\n"
    f"- [Hacker News]({common.HACKER_NEWS_URL}) job posts: the words of their writers, so private.\n"
    "- Job-alert emails from your mailbox or in `inbox/`: private, experimental."
)


def findings(found: list) -> None:
    st.subheader("What needs attention")
    if not found:
        ui.empty("Nothing: no source has failed, gone stale or dropped sharply.", "findings")
        return
    with st.container(key="card_findings"):
        for item in found:
            st.markdown(
                f"{ui.badge(*LEVELS[item.level])} **{ui.esc(item.source)}** {ui.esc(item.message, 200)}"
            )


def last_runs(runs: list[dict], public: bool) -> None:
    st.subheader("Last run of each source")
    if not runs:
        ui.empty("Nothing has run yet. `uv run buddy daily` runs every source.", "runs")
        return
    boards = [r for r in runs if r["source"].startswith(BOARD)]
    others = [r for r in runs if not r["source"].startswith(BOARD)]
    worked = sum(r["status"] == "ok" for r in boards)
    first, second = st.tabs([f"Other sources ({len(others)})", f"Job boards ({worked} of {len(boards)} ok)"])
    with first:
        run_table(others, public)
    with second:
        run_table(boards, public)


def run_table(runs: list[dict], public: bool) -> None:
    if not runs:
        st.markdown("None has run yet.")
        return
    table = pd.DataFrame(
        {
            "Source": [r["source"].removeprefix(BOARD) for r in runs],
            "Status": [r["status"] for r in runs],
            "Rows": [r["rows"] for r in runs],
            "Finished": [clock.show(r["finished_at"]) for r in runs],
        }
    )
    if not public:
        table["Detail"] = [r["error"] or "" for r in runs]
    st.dataframe(table, hide_index=True, width="stretch", height=430)


def row_counts(counts: dict[str, int], public: bool) -> None:
    st.subheader("Rows stored")
    hidden = {"application_log", "digest_log"} if public else set()
    shown = {ui.words(name): n for name, n in counts.items() if name not in hidden}
    st.dataframe(
        pd.DataFrame({"Table": list(shown), "Rows": list(shown.values())}),
        hide_index=True,
        width="stretch",
        height=475,
        column_config={"Rows": st.column_config.NumberColumn(format="localized")},
    )


def accuracy(found: dict) -> None:
    if not found:
        return
    st.subheader("Saved accuracy checks")
    for name, numbers in found.items():
        with st.expander(ui.esc(ui.words(name).capitalize()), type="compact"):
            st.dataframe(
                pd.DataFrame({"Measure": list(numbers), "Value": [str(v) for v in numbers.values()]}),
                hide_index=True,
                width="stretch",
            )


def render() -> None:
    key = data.stamp()
    state = data.health(key)
    ui.header(
        "Data health",
        f"Job boards last collected: {data.overview(key)['collected']}. Today: {common.day(key.today)}.",
    )
    findings(state["findings"])
    left, right = st.columns([2.2, 1], gap="large")
    with left:
        last_runs(state["latest"], key.public)
    with right:
        row_counts(state["counts"], key.public)
    accuracy(data.evaluations(key))
    st.subheader("Credits and licences")
    left, right = st.columns(2, gap="large")
    left.markdown(CREDITS)
    if not key.public:
        right.markdown(PRIVATE_CREDITS)


render()
