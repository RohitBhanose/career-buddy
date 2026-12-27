"""Jobs: every open tech posting, with filters. Posts that do not say who can apply are kept apart."""

from __future__ import annotations

import streamlit as st

from career_buddy.coach import match
from career_buddy.reports import common
from dashboard import data, ui

STEP = 20
ELIGIBILITY_CHOICES = ("eligible_now", "eligible_later", "not_eligible")
BEST, NEWEST = "Best match", "Newest"


def more_filters(found: list[dict]) -> tuple[list[str], str, list[str], list[str]]:
    roles = st.multiselect(
        "Role", sorted({job["role"] for job in found}, key=match.role_name), format_func=match.role_name
    )
    cities = sorted({city for job in found if (city := data.geo.india_city(job.get("location")))})
    place = st.selectbox(
        "Where", ["", "Remote", "India", *cities], format_func=lambda value: value or "Anywhere"
    )
    asked = {skill for job in found for skill in match.wanted_skills(job)}
    skills = st.multiselect(
        "Skill asked for (any of these)",
        sorted(asked, key=lambda s: match.skill_name(s).lower()),
        format_func=match.skill_name,
    )
    companies = st.multiselect("Company", sorted({job["company_name"] for job in found}, key=str.lower))
    return roles, place, skills, companies


def read_filters(key: data.Stamp, found: list[dict]) -> tuple[data.JobFilter, str]:
    """One row of controls. Returns the filter and the order to list in."""
    label = "Search title, company or place" if key.public else "Search title, company, place or description"
    widths = [3, 1] if key.public else [3, 3, 1.2, 1]
    cells = iter(st.columns(widths, vertical_alignment="bottom"))
    eligibility: list[str] = []
    order = NEWEST
    text = next(cells).text_input(label, placeholder="For example: python, Bengaluru, Razorpay")
    if not key.public:
        eligibility = next(cells).pills(
            "Can I apply?",
            ELIGIBILITY_CHOICES,
            selection_mode="multi",
            default=["eligible_now", "eligible_later"],
            format_func=ui.ELIGIBILITY_WORDS.get,
        )
        order = next(cells).selectbox("Order", [BEST, NEWEST])
    with next(cells).popover("Filters", icon=":material/tune:", width="stretch"):
        roles, place, skills, companies = more_filters(found)
    chosen = [match.role_name(r) for r in roles] + [match.skill_name(s) for s in skills] + companies
    if place:
        chosen.append(place)
    if chosen:
        st.caption(f"Also filtered by: {ui.esc(', '.join(chosen))}")
    wanted = data.JobFilter(tuple(eligibility), tuple(roles), tuple(skills), tuple(companies), place, text)
    return wanted, order


def listing(key: data.Stamp, found: list[dict], by_id: dict, name: str, nothing: str) -> None:
    if not found:
        ui.empty(nothing, name)
        return
    company_labels = {c.company_id: c.label for c in data.company_labels(key)} if key.public else {}
    with st.container(key=f"list_{name}"):
        for job in found[: ui.limit(name, STEP)]:
            item = by_id.get(job["job_id"])
            label = item.label if item else company_labels.get(job["company_id"])
            ui.job_row(key, job, item, label, name)
    ui.more_button(name, len(found), STEP)


def in_order(key: data.Stamp, found: list[dict], order: str) -> list[dict]:
    """Best match first, or newest first when there is no profile to match against."""
    if order == NEWEST:
        return sorted(found, key=data.posted_or_seen, reverse=True)
    position = {item.job["job_id"]: index for index, item in enumerate(data.scored(key))}
    return sorted(found, key=lambda job: position[job["job_id"]])


def render() -> None:
    key = data.stamp()
    found = data.jobs(key)
    facts = data.overview(key)
    if not found:
        ui.header("Jobs")
        ui.empty(ui.UNCLASSIFIED if facts["open"] else ui.NO_POSTINGS, "jobs")
        return
    ui.header("Jobs")
    note = (
        f"{facts['open']:,} open postings stored, {len(found):,} of them sorted as tech roles. "
        f"Collected {facts['collected']}."
    )
    if facts["unclassified"]:
        note += f" {facts['unclassified']:,} are not sorted yet and are not listed."
    st.caption(note)
    wanted, order = read_filters(key, found)
    mentioning = data.ids_mentioning(key, wanted.text) if wanted.text.strip() and not key.public else None
    matching = in_order(key, data.filter_jobs(found, wanted, mentioning), order)
    by_id = {item.job["job_id"]: item for item in data.scored(key)}
    nothing = "No posting matches these filters. Try fewer of them, or a shorter search."

    if key.public:
        st.markdown(f"### {len(matching):,} postings match")
        listing(key, matching, by_id, "public_jobs", nothing)
        return
    chosen = wanted.eligibility or ELIGIBILITY_CHOICES
    clear = [job for job in matching if job.get("eligibility") in chosen]
    unclear = [job for job in matching if job.get("eligibility") in ("unclear", None)]
    first, second = st.tabs([f"Matching ({len(clear):,})", f"Post does not say ({len(unclear):,})"])
    with first:
        ui.skill_key()
        listing(key, clear, by_id, "clear_jobs", nothing)
    with second:
        st.caption(
            f"These posts do not say who can apply. Read them before applying. As of {common.day(key.today)}."
        )
        listing(key, unclear, by_id, "unclear_jobs", nothing)


render()
