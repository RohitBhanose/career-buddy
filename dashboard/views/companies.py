"""Companies: a label or the reason there is none, open roles, evidence and headcount."""

from __future__ import annotations

from collections import Counter

import pandas as pd
import streamlit as st

from career_buddy import fields
from career_buddy.coach import match
from career_buddy.companies import labels
from career_buddy.reports import common
from dashboard import charts, data, ui

CHART_ROWS = 14


def trend_notice(found: list[labels.CompanyLabel]) -> None:
    """How far the history is from the first growth label, and how many companies have one."""
    counts = Counter(str(company.label) for company in found)
    summary = f"{len(found)} companies watched: " + "; ".join(
        f"{n} {label[0].lower()}{label[1:]}" for label, n in counts.most_common()
    )
    waiting = [company.days_to_go for company in found if company.days_to_go]
    if not waiting:
        st.caption(summary)
        return
    needed, to_go = labels.HISTORY_NEEDED_DAYS, min(waiting)
    with st.container(key="card_trend"):
        st.progress(
            (needed - to_go) / needed,
            text=f"Company trends start after {needed} days of data. {to_go} to go.",
        )
        st.caption(summary)


def openings_chart(found: list[labels.CompanyLabel]) -> None:
    counted = sorted((c for c in found if c.open_roles_now), key=lambda c: (-c.open_roles_now, c.name))
    if not counted:
        return
    top = counted[:CHART_ROWS]
    days = sorted(c.open_roles_date for c in counted)
    about = charts.About(
        title=f"Most open {fields.word()} roles right now",
        units=f"open {fields.word()} postings",
        source="each company's public job board",
        dates=common.day(days[0])
        if days[0] == days[-1]
        else f"{common.day(days[0])} to {common.day(days[-1])}",
        sample=f"{len(counted)} companies with a count, {len(top)} largest shown",
    )
    values = [c.open_roles_now for c in top]
    figure = charts.bars([c.name for c in top], values, [f"{v:,}" for v in values])
    table = pd.DataFrame(
        {
            "Company": [c.name for c in counted],
            f"Open {fields.word()} roles": [c.open_roles_now for c in counted],
            "Fetched on": [c.open_roles_date for c in counted],
        }
    )
    charts.show(about, figure, table, "openings_chart")


def headcount_section(key: data.Stamp) -> None:
    stored = data.headcounts(key)
    names = {row["company_id"]: row["name"] for row in stored["rows"]}
    latest = [row for row in stored["latest"] if row["company_id"] in names]
    if not latest:
        st.subheader("Headcount at large Indian IT companies")
        ui.empty("Not enough data yet: no headcount figure is stored.", "headcount")
        return
    changed = sorted((r for r in latest if r["net_change"] is not None), key=lambda r: -r["net_change"])
    if changed:
        ends = sorted({r["period_end"] for r in changed})
        about = charts.About(
            title="Change in headcount at large Indian IT companies",
            units="people, net change in the latest reported quarter",
            source="company filings, fact sheets and named news reports (linked below)",
            dates="quarter ending " + " and ".join(common.day(d) for d in ends),
            sample=f"{len(changed)} companies",
        )
        values = [r["net_change"] for r in changed]
        figure = charts.gains_and_losses([names[r["company_id"]] for r in changed], values)
        table = pd.DataFrame(
            {
                "Company": [names[r["company_id"]] for r in changed],
                "Net change": values,
                "Quarter ending": [r["period_end"] for r in changed],
                "Source": [r["net_change_source_url"] for r in changed],
            }
        )
        config = {"Source": st.column_config.LinkColumn(display_text="open")}
        charts.show(about, figure, table, "headcount_chart", config)
    headcount_table(names, latest)


def sourced(row: dict, field: str, form: str) -> str:
    """One figure as a link to the page it was read from."""
    if row[field] is None:
        return "not stated"
    return common.md_link(form.format(row[field]), row.get(f"{field}_source_url") or row["source_url"])


def headcount_table(names: dict[str, str], latest: list[dict]) -> None:
    """Every number links to its own source, because one company's figures can come from several pages."""
    lines = [
        "| Company | Quarter to | Headcount | Net change | Freshers hired |",
        "|---|---|---:|---:|---:|",
    ]
    for row in latest:
        cells = [
            f"**{ui.esc(names[row['company_id']])}**",
            common.day(row["period_end"]),
            sourced(row, "headcount", "{:,}"),
            sourced(row, "net_change", "{:+,}"),
            sourced(row, "freshers_hired", "{:,}"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    st.markdown(ui.md("\n".join(lines)))
    st.caption("Each number links to the page it was read from.")
    for row in latest:
        disagreement(names[row["company_id"]], row)


def disagreement(name: str, row: dict) -> None:
    if row["conflict"]:
        others = sorted({common.md_link(ui.words(r["source_type"]), r["source_url"]) for r in row["rows"]})
        st.markdown(ui.md(f"Sources disagree on **{ui.esc(name)}**, so read each one: {', '.join(others)}."))


def headcount_lines(row: dict) -> None:
    parts = [
        f"{label} {sourced(row, field, form)}"
        for field, label, form in (
            ("headcount", "headcount", "{:,}"),
            ("net_change", "net change", "{:+,}"),
            ("freshers_hired", "freshers hired", "{:,}"),
        )
        if row[field] is not None
    ]
    st.markdown(ui.md(f"**Quarter ending {common.day(row['period_end'])}**  \n{', '.join(parts)}"))


def evidence(company: labels.CompanyLabel) -> None:
    st.markdown(ui.esc(company.reason))
    if company.roles_opening:
        opening = ", ".join(f"{match.role_name(role)} ({n})" for role, n in company.roles_opening[:6])
        st.markdown(f"**Roles opening**  \n{ui.esc(opening)}")
    if company.teams_cut:
        st.markdown(f"**Teams cut**  \n{ui.esc(', '.join(company.teams_cut))}")
    if not company.evidence:
        st.markdown("No company event is stored for the last 90 days.")
        return
    lines = [
        f"- {ui.words(e.type).capitalize()}, {common.day(e.date)}, {e.confidence}: "
        f"{common.md_link(common.short(e.headline, 110) or 'source', e.source_url)}"
        for e in company.evidence[:6]
    ]
    st.markdown(ui.md("**Events in the last 90 days**\n" + "\n".join(lines)))


def open_roles(company: labels.CompanyLabel) -> str:
    if company.open_roles_now is not None:
        return (
            f"{company.open_roles_now:,} open {fields.word()} roles on {common.day(company.open_roles_date)}"
        )
    if company.coverage != "board":
        return "No public job board, so open roles cannot be counted"
    return "Open roles not counted yet"


def company_panel(key: data.Stamp, company: labels.CompanyLabel, figures: dict) -> None:
    with st.container(key="card_company"):
        st.subheader(ui.esc(company.name))
        st.markdown(f"**{company.label}**  \n{open_roles(company)}")
        evidence(company)
        if company.company_id in figures:
            headcount_lines(figures[company.company_id])
            disagreement(company.name, figures[company.company_id])
        history = [r for r in data.openings_history(key) if r["company_id"] == company.company_id]
        if len(history) >= 2:
            history_chart(company, history)


def history_chart(company: labels.CompanyLabel, history: list[dict]) -> None:
    days = [row["date"] for row in history]
    values = [row["open_tech"] for row in history]
    about = charts.About(
        title=f"Open {fields.word()} roles over time",
        units=f"open {fields.word()} postings",
        source="the company's public job board",
        dates=f"{common.day(days[0])} to {common.day(days[-1])}",
        sample=f"{len(days)} successful daily fetches",
    )
    table = pd.DataFrame({"Date": days, f"Open {fields.word()} roles": values})
    figure = charts.line(days, values, form=",.0f", date_form="%-d %b %Y")
    charts.show(about, figure, table, f"history_{company.company_id}")


def watchlist(key: data.Stamp, found: list[labels.CompanyLabel]) -> None:
    st.subheader("Every watched company")
    left, right = st.columns([1.5, 1], gap="large")
    with left:
        first, second = st.columns([1.4, 1])
        text = first.text_input("Search by name").strip().lower()
        label = second.selectbox("Label", ["Any label", *sorted({str(c.label) for c in found})])
        shown = [
            c for c in found if text in c.name.lower() and (label == "Any label" or str(c.label) == label)
        ]
        shown.sort(key=lambda c: (-(c.open_roles_now or 0), c.name.lower()))
        if not shown:
            ui.empty("No watched company matches.", "companies")
            return
        picked = company_table(shown)
    with right:
        figures = {row["company_id"]: row for row in data.headcounts(key)["latest"]}
        company_panel(key, shown[picked], figures)


def company_table(shown: list[labels.CompanyLabel]) -> int:
    """The list. Returns the position of the chosen row, the first one until a row is picked."""
    most = max([1, *(c.open_roles_now or 0 for c in shown)])
    table = pd.DataFrame(
        {
            "Company": [c.name for c in shown],
            f"Open {fields.word()} roles": [c.open_roles_now for c in shown],
            "Label": [str(c.label) for c in shown],
            "Events, 90 days": [len(c.evidence) for c in shown],
        }
    )
    event = st.dataframe(
        table,
        key="company_table",
        hide_index=True,
        width="stretch",
        height=560,
        on_select="rerun",
        selection_mode="single-row",
        column_config={
            f"Open {fields.word()} roles": st.column_config.ProgressColumn(
                format="%d", min_value=0, max_value=most
            ),
        },
    )
    st.caption("Tick a row to read the reason and the evidence.")
    rows = event.selection.rows
    return rows[0] if rows and rows[0] < len(shown) else 0


def render() -> None:
    key = data.stamp()
    ui.header("Companies", "A label says what a company's job board and reported layoffs show, and no more.")
    found = data.company_labels(key)
    if not found:
        ui.empty("The watchlist of your field is empty.", "companies")
        return
    trend_notice(found)
    if "Headcount" in fields.about()["left_out"]:  # the stored figures are of IT companies
        openings_chart(found)
    else:
        left, right = st.columns(2, gap="large")
        with left:
            openings_chart(found)
        with right:
            headcount_section(key)
    watchlist(key, found)


render()
