"""Layoffs and hiring: every event with its size, date, confidence word and sources."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from career_buddy.radar import trends as radar
from career_buddy.reports import common
from dashboard import charts, data, ui

STEP = 20
PERIODS = {"Last 12 months": 365, "Last 90 days": 90, "Last 30 days": 30, "All stored": None}
CONFIDENCE = {
    "confirmed": "A company statement, filing or government notice.",
    "reported": "At least two independent news sites.",
    "unconfirmed": "One source only.",
}


def read_filters(found: list[dict], today: date) -> list[dict]:
    """The controls above the list. Each type carries its count, so an empty choice is never a surprise."""
    kinds_found = Counter(e["type"] for e in found)
    kinds = st.pills(
        "Type",
        [kind for kind, _ in kinds_found.most_common()],
        selection_mode="multi",
        format_func=lambda kind: f"{ui.words(kind).capitalize()} ({kinds_found[kind]})",
    )
    first, second, third, fourth = st.columns([1.2, 2, 2, 1], vertical_alignment="bottom")
    period = first.selectbox("Period", list(PERIODS))
    text = second.text_input("Search company or headline").strip().lower()
    sure = third.multiselect(
        "Confidence", [word for word in CONFIDENCE if any(e["confidence"] == word for e in found)]
    )
    with fourth.popover("Filters", icon=":material/tune:", width="stretch"):
        countries = st.multiselect("Country", sorted({e["country"] for e in found if e["country"]}))
        watched = st.toggle("Watched companies only")
    days = PERIODS[period]
    return [
        e
        for e in found
        if (days is None or (e["date"] and e["date"] >= today - timedelta(days=days)))
        and (not kinds or e["type"] in kinds)
        and (not sure or e["confidence"] in sure)
        and (not countries or e["country"] in countries)
        and (not watched or e["watched"])
        and text in f"{e['company_name']} {e['headline'] or ''}".lower()
    ]


def monthly_chart(shown: list[dict]) -> None:
    dated = [e["date"].replace(day=1) for e in shown if e["date"]]
    if not dated:
        return
    months = [min(dated)]
    while months[-1] < max(dated):
        months.append(radar.add_months(months[-1], 1))
    counts = [dated.count(month) for month in months]
    days = sorted(e["date"] for e in shown if e["date"])
    about = charts.About(
        title="Events per month",
        units="events that match the filters",
        source="news articles and US layoff notices stored here; months before collection began are thin",
        dates=f"{common.day(days[0])} to {common.day(days[-1])}",
        sample=f"{len(dated)} events",
    )
    table = pd.DataFrame({"Month": [f"{m:%b %Y}" for m in months], "Events": counts})
    charts.show(about, charts.monthly_counts(months, counts), table, "events_chart")


def confidence_words() -> None:
    st.subheader("How sure each one is")
    st.markdown("\n\n".join(f"**{word.capitalize()}**  \n{meaning}" for word, meaning in CONFIDENCE.items()))
    st.caption(
        "US layoff notices: CanaryWhistle us-warn-layoffs, CC BY 4.0. It covers some US states only and "
        "can lag."
    )


def render() -> None:
    key = data.stamp()
    found = data.events(key)
    if not found:
        ui.header("Layoffs and hiring")
        ui.empty(
            "No company event is stored yet. Events appear after `uv run buddy daily` has read the news "
            "and the US layoff notices.",
            "events",
        )
        return
    ui.header("Layoffs and hiring", f"{len(found):,} events stored. Each one links to where it was read.")
    shown = read_filters(found, key.today)
    main, side = st.columns([2.1, 1], gap="large")
    with main:
        st.subheader(f"{len(shown):,} {'event matches' if len(shown) == 1 else 'events match'}")
        if not shown:
            ui.empty("Nothing matches. Try a longer period or fewer filters.", "events")
        else:
            with st.container(key="list_events"):
                for event in shown[: ui.limit("events", STEP)]:
                    ui.event_row(event, "all")
            ui.more_button("events", len(shown), STEP)
    with side:
        monthly_chart(shown)
        confidence_words()


render()
