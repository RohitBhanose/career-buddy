"""Coach: the skill to work on this week, three places to apply, and the gaps behind both."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from career_buddy.coach import gaps, match
from career_buddy.reports import common
from dashboard import charts, data, ui

GAP_ROWS = 10


def hours(count: int) -> str:
    return f"{count} hour" if count == 1 else f"{count} hours"


def compared_with(mine: dict) -> str:
    known, learning = len(mine.get("skills_known") or []), len(mine.get("skills_learning") or [])
    return (
        f"Worked out from the {known} skills you have, the {learning} you are learning and "
        f"{mine.get('study_hours_per_week') or 8} study hours a week. Change your skills on the My resume page."
    )


def profile_used(mine: dict) -> None:
    """What the coach believes about me, folded away. A wrong skill here makes every answer below wrong."""
    with st.expander("See the skills this uses", type="compact"):
        for title, field in (("You have", "skills_known"), ("You are learning", "skills_learning")):
            names = sorted(match.skill_name(skill) for skill in mine.get(field) or [])
            st.markdown(f"**{title}:** {ui.esc(', '.join(names) or 'nothing listed')}")
        st.caption(f"Name in the profile: {ui.esc(mine.get('name') or 'none')}")


def weekly_skill(plan, found: list) -> None:
    if not plan:
        why = (
            "no gap on the list has a study plan with a checked documentation link."
            if found
            else "a skill is picked from the gaps below, and there are none yet."
        )
        st.subheader("This week's skill")
        ui.empty(f"{common.NOT_ENOUGH}: {why}", "skill")
        return
    gap = plan.gap
    with st.container(key="card_plan"):
        st.subheader(f"This week, work on {ui.esc(gap.name)}")
        st.markdown(f"{gap.postings} of {gap.total} postings open to you ask for it.")
        steps = (
            ("Learn", hours(plan.reading_hours), plan.learn),
            ("Build", hours(plan.building_hours), plan.build),
            ("Check", hours(plan.checking_hours), f"Done when: {plan.done}"),
        )
        with st.container(key="plan_steps"):
            st.markdown(
                ui.md("\n".join(f"1. **{name}, {time}**  \n   {ui.esc(what)}" for name, time, what in steps))
            )
        link = common.md_link("Official documentation", plan.docs_url)
        st.markdown(f"{link}, link checked {common.day(plan.checked_at)}.")


def three_jobs(key: data.Stamp, found: list, can_apply: int) -> None:
    st.subheader("Three jobs to apply to")
    if not found:
        ui.empty(
            f"{common.NOT_ENOUGH}: no open posting is marked as one you can apply for now.", "three_jobs"
        )
        return
    with st.container(key="list_three"):
        for item, reason in found:
            # The row already shows the score and names the skills.
            others = [part for part in reason.split("; ")[1:] if not part.startswith("you ")]
            why = f"Why: {ui.esc('; '.join(others))}" if others else ""
            ui.job_row(key, item.job, item, "coach", why, say_who=False)
    st.caption(
        f"Chosen from {can_apply:,} open postings you can apply for now. Nothing is sent until you approve it."
    )


def gap_section(found: list[gaps.Gap], postings: int, today, credits: dict[str, str]) -> None:
    if not found:
        st.subheader("Skill gaps")
        if postings < gaps.MIN_POSTINGS:
            ui.empty(
                f"{common.NOT_ENOUGH}: gaps are counted once {gaps.MIN_POSTINGS} postings in your roles, "
                f"open to you now or later, name a skill. There are {postings} now.",
                "gaps",
            )
        else:
            ui.empty(f"No gap found in {postings} postings.", "gaps")
        return
    left, right = st.columns([1.5, 1], gap="large")
    with left:
        gap_chart(found, postings, today)
    with right:
        examples(found[:GAP_ROWS], credits)


def gap_chart(found: list[gaps.Gap], postings: int, today) -> None:
    top = found[:GAP_ROWS]
    status = ["learning" if g.distance == 0.5 else "missing" for g in top]
    about = charts.About(
        title="Your skill gaps, biggest first",
        units="postings asking for the skill; one you are already learning counts half in the order",
        source="open postings in your roles that you can apply for now or later",
        dates=f"open on {common.day(today)}",
        sample=f"{postings} postings, one title per company counted once",
    )
    figure = charts.bars(
        [f"{g.name} ({word})" for g, word in zip(top, status, strict=True)],
        [g.postings for g in top],
        [str(g.postings) for g in top],
    )
    table = pd.DataFrame(
        {
            "Skill": [g.name for g in found],
            "Postings asking": [g.postings for g in found],
            "Of": [g.total for g in found],
            "You": ["learning" if g.distance == 0.5 else "missing" for g in found],
            "Rising on Hacker News": ["yes" if g.rising else "no" for g in found],
            "Gap score": [g.score for g in found],
        }
    )
    charts.show(about, figure, table, "gaps_chart")


def examples(top: list[gaps.Gap], credits: dict[str, str]) -> None:
    """Postings that ask for one gap, picked from a list instead of ten boxes to open."""
    st.subheader("Who asks for it")
    by_skill = {gap.skill: gap for gap in top}
    chosen = st.selectbox("Skill", list(by_skill), format_func=lambda skill: by_skill[skill].name)
    gap = by_skill[chosen]
    lines = [
        f"- **{common.md_link(common.short(title), url)}**  \n  {ui.esc(company)}{credits.get(url, '')}"
        for title, company, url in gap.examples
    ]
    st.markdown(ui.md("\n".join(lines)))
    if gap.postings > len(gap.examples):
        st.caption(f"{len(gap.examples)} examples of {gap.postings} postings.")
    st.caption(
        "Gap score: share of postings asking, times 1 if missing or 0.5 if learning, times "
        f"{gaps.RISING_BOOST} if rising on Hacker News."
    )


def predictions(key: data.Stamp) -> None:
    st.subheader("Predictions")
    found = data.predictions(key)
    if not found:
        ui.empty("No prediction is logged yet. They are written when the radar makes a call.", "predictions")
        return
    pending = [p for p in found if p["outcome"] == "pending"]
    done = len(found) - len(pending)
    right = sum(p["outcome"] == "correct" for p in found)
    text = f"{len(pending)} waiting, {done} resolved ({right} correct)."
    if pending:
        first = pending[0]
        name = (
            match.skill_name(first["entity"])
            if first["entity_type"] == "skill"
            else match.role_name(first["entity"])
        )
        text += f" Next due on {common.day(first['resolves_on'])}: {ui.esc(name)}."
    st.markdown(text)
    st.page_link("views/radar.py", label="See each prediction on the Radar")


def render() -> None:
    key = data.stamp()
    if key.public:
        ui.private_page("Coach", "The coach")
        return
    ui.header("Coach", compared_with(data.profile()))
    profile_used(data.profile())
    found = data.coaching(key)
    weekly_skill(found["plan"], found["gaps"])
    three_jobs(key, found["jobs"], found["can_apply"])
    credits = {job["url"]: ui.credit(job) for job in data.jobs(key)}
    gap_section(found["gaps"], found["postings"], key.today, credits)
    predictions(key)


render()
