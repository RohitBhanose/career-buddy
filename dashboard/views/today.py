"""Today: what to apply to, what closes soon, and what changed."""

from __future__ import annotations

from datetime import timedelta

import streamlit as st

from career_buddy import background, fields, internships
from career_buddy.coach import match
from career_buddy.reports import common
from career_buddy.storage.store import Store
from career_buddy.text import md_link
from dashboard import data, progress, ui

TOP = 5
DEADLINES_SHOWN = 6


def headline(key: data.Stamp, openings: int, tech: int) -> str:
    if key.public and tech:
        return f"{tech:,} open {fields.word()} jobs on public company boards"
    if openings:
        return f"{openings:,} {'job' if openings == 1 else 'jobs'} you can apply for today"
    return "Today"


def narrowing(key: data.Stamp, facts: dict) -> None:
    """How every stored posting was narrowed down to the ones worth opening today."""
    now = len(data.ranked(key))
    if key.public or not now:
        return
    steps = [
        (facts["open"], "open postings collected"),
        (len(data.jobs(key)), f"are {fields.word()} roles"),
        (now + len(data.ranked(key, "eligible_later")), "are open to you, now or later"),
        (now, "you can apply for today"),
    ]
    with st.container(key="narrowing"):
        st.markdown("\n".join(f"1. **{count:,}** {words}" for count, words in steps))


def best_matches(key: data.Stamp, groups: list, facts: dict) -> None:
    st.subheader("Best matches")
    if not groups:
        if not facts["open"]:
            ui.empty(ui.NO_POSTINGS, "matches")
        elif facts["unclassified"] == facts["open"]:
            ui.empty(ui.UNCLASSIFIED, "matches")
        else:
            later = len(data.ranked(key, "eligible_later"))
            unclear = len(data.ranked(key, "unclear"))
            ui.empty(
                f"No open posting is marked as one you can apply for today. {later:,} are marked as ones "
                f"you can apply for later, and {unclear:,} do not say who can apply.",
                "matches",
            )
            open_later(key)
            st.page_link("views/jobs.py", label="Read them on the Jobs page", icon=":material/list:")
        return
    top_match(key, groups[0][0])
    if len(groups) > 1:
        ui.skill_key()
        with st.container(key="list_matches"):
            for group in groups[1:TOP]:
                best = group[0]
                others = len(group) - 1
                note = f"The same title is also open in {others} other places" if others else ""
                ui.job_row(key, best.job, best, "today", note)
    st.page_link("views/jobs.py", label="See every job and filter them", icon=":material/list:")


def open_later(key: data.Stamp) -> None:
    """Something to aim for on a day without a job to apply for."""
    found = match.group_openings(data.ranked(key, "eligible_later"))[:TOP]
    if not found:
        return
    st.subheader("Open to you later")
    with st.container(key="list_later"):
        for group in found:
            ui.job_row(key, group[0].job, group[0], "today")


def top_match(key: data.Stamp, best: match.ScoredJob) -> None:
    """The one posting to look at first, with what to do about it right there."""
    job = best.job
    with st.container(key="feature"):
        with st.container(key="feature_score"):
            st.markdown(f"**{best.score.total:.0f}**  \nof 100")
            st.progress(min(best.score.total / 100, 1.0))
        with st.container(key="feature_body"):
            st.header(ui.esc(job["title"], 120), anchor=False)
            st.markdown(ui.md(ui.place_line(job)))
            st.markdown(ui.state(job, key.today).replace("  \n", " "))
            st.markdown(ui.skill_line(best, data.skill_distances(key)))
            with st.container(horizontal=True, vertical_alignment="center"):
                if st.button("Read about this job", type="primary", icon=":material/arrow_forward:"):
                    ui.open_job(job["job_id"])
                if st.button("Fit my resume to it", icon=":material/draft:"):
                    ui.open_application(job["job_id"])


def newest(key: data.Stamp, facts: dict) -> None:
    st.subheader("Newest postings")
    found = sorted(data.jobs(key), key=data.posted_or_seen, reverse=True)[:TOP]
    if not found:
        ui.empty(ui.UNCLASSIFIED if facts["open"] else ui.NO_POSTINGS, "newest")
        return
    with st.container(key="list_newest"):
        for job in found:
            ui.job_row(key, job, None, "today")
    st.page_link("views/jobs.py", label="See every job and filter them", icon=":material/list:")


def programmes(key: data.Stamp) -> None:
    """Internships that no job board carries. The student applies on the organisation's own page."""
    found, portals = internships.programmes(key.today), internships.portals()
    if not found and not portals:
        return
    st.subheader("Internship programmes")
    st.caption("You apply on their own pages. Check the dates and fees there first, because they can change.")
    with st.container(key="list_programmes"):
        for entry in [*found, *portals]:
            until = f" · **Apply by {common.day(entry['last_date'])}**" if entry.get("last_date") else ""
            lines = [
                f"**{md_link(entry['name'], entry['url'])}**, {ui.esc(entry['host'])}{until}",
                *(ui.esc(entry[part]) for part in ("money", "when", "who") if entry.get(part)),
            ]
            read = f"Read on {common.day(entry['checked_at'])}"
            if internships.is_old(entry, key.today):
                read += ", so it may be out of date"
            with st.container(key=f"programme_{entry['id']}"):
                st.markdown(ui.md("  \n".join(lines)))
                st.caption(read)


def this_week(key: data.Stamp) -> None:
    """The coach's pick, so that one visit shows both what to apply to and what to learn."""
    plan = data.coaching(key)["plan"]
    if not plan:
        return
    with ui.side("Skill to learn this week", "skill"):
        st.markdown(
            f"**{ui.esc(plan.gap.name)}**  \n"
            f"{plan.gap.postings} of {plan.gap.total} postings open to you ask for it."
        )
        st.page_link("views/coach.py", label="See the plan", icon=":material/school:")


def make_it_mine() -> None:
    """Until a resume is read, the matches rest on three skills typed into a file."""
    if data.me().resume:
        return
    with ui.side("Make this yours", "make_it_mine"):
        st.markdown(
            "These matches use only the skills in your profile file. Add your resume and GitHub to improve them."
        )
        st.page_link("views/me.py", label="Add my resume", icon=":material/upload_file:")


def deadlines(key: data.Stamp) -> None:
    wanted = (None,) if key.public else ("eligible_now", "unclear")
    due = sorted(
        (
            job
            for job in data.jobs(key)
            if job.get("eligibility") in wanted
            and job.get("apply_by")
            and key.today <= job["apply_by"] <= key.today + timedelta(days=7)
        ),
        key=lambda job: (job["apply_by"], job["job_id"]),
    )
    with ui.side("Deadlines in the next 7 days", "deadlines"):
        for job in due[:DEADLINES_SHOWN]:
            line = (
                f"**{common.day(job['apply_by'])}**  \n{common.title_link(job)}  \n"
                f"{common.company_and_place(job)}{ui.credit(job)}"
            )
            if job.get("eligibility") == "unclear":
                line += "  \nCheck that you can apply"
            st.markdown(ui.md(line))
        if len(due) > DEADLINES_SHOWN:
            st.caption(f"{len(due) - DEADLINES_SHOWN} more have a deadline this week.")
        if not due:
            st.markdown("No open job here states a deadline in the next 7 days.")


def follow_ups(key: data.Stamp) -> None:
    due = data.tracked_applications(key)[1]
    if not due:
        return
    with ui.side("Follow up", "follow_up"):
        for row in due:
            st.markdown(ui.follow_up(row))


def news(key: data.Stamp) -> None:
    total, found = data.recent_news(key)
    with ui.side("Company news since yesterday", "news"):
        if not total:
            st.markdown("No layoff, hiring, funding or office event was seen since yesterday.")
        for event in found:
            ui.event_brief(event)
        more = total - len(found)
        label = f"{more} more on Layoffs and hiring" if more else "All layoffs and hiring"
        st.page_link("views/events.py", label=label, icon=":material/newspaper:")


def data_problems(facts: dict) -> None:
    problems = facts["problems"]
    with ui.side("Data problems", "problems"):
        if not problems:
            st.markdown("None recorded today.")
            return
        count = f"{len(problems)} {'thing' if len(problems) == 1 else 'things'} to know about today's data"
        with st.expander(count, type="compact"):
            st.markdown(ui.md("\n".join(problems)))


def digest(key: data.Stamp) -> None:
    found = data.digest_text(key)
    if found:
        with st.expander(f"Read the daily digest of {common.day(found[0])}", type="compact"):
            st.markdown(ui.md(found[1]))


def new_day(key: data.Stamp) -> None:
    """A button for the days on which nothing has been read yet, and how far the reading is."""
    if key.public:
        return
    found = background.state()
    if background.is_running(found):
        if found["kind"] == background.DAILY and not found["ready"]:
            with st.container(key="card_new_day"):
                st.markdown("**Reading today's jobs.** This list stays as it is until that is done.")
                progress.watch()
        return
    if background.last_read(Store()) == key.today:
        return
    with st.container(key="card_new_day", horizontal=True, vertical_alignment="center"):
        st.markdown(
            "**Today's jobs have not been read yet.** It takes a few minutes, and you can go on meanwhile."
        )
        if st.button("Find new jobs", type="primary", icon=":material/refresh:"):
            background.start(background.DAILY)
            st.rerun()


def render() -> None:
    key = data.stamp()
    facts = data.overview(key)
    groups = match.group_openings(data.ranked(key))
    ui.header(
        headline(key, len(groups), len(data.jobs(key))),
        f"{key.today:%A}, {common.day(key.today)}. Job boards last collected: {facts['collected']}.",
    )
    new_day(key)
    narrowing(key, facts)
    main, side = st.columns([2.4, 1], gap="large")
    with main:
        if key.public:
            newest(key, facts)
        else:
            best_matches(key, groups, facts)
        programmes(key)
        digest(key)
    with side:
        if not key.public:
            make_it_mine()
            follow_ups(key)
            this_week(key)
        deadlines(key)
        news(key)
        data_problems(facts)


render()
