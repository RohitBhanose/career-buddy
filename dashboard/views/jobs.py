"""Jobs: every open tech posting, with filters. Posts that do not say who can apply are kept apart."""

from __future__ import annotations

import streamlit as st

from career_buddy import fields
from career_buddy.coach import match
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
    widths = [3, 1] if key.public else [2.6, 3.2, 1.1, 0.9]
    cells = iter(st.columns(widths, vertical_alignment="center"))
    eligibility: list[str] = []
    order = NEWEST
    text = next(cells).text_input(
        label, placeholder=label, icon=":material/search:", label_visibility="collapsed"
    )
    if not key.public:
        eligibility = next(cells).pills(
            "Can I apply?",
            ELIGIBILITY_CHOICES,
            selection_mode="multi",
            default=["eligible_now", "eligible_later"],
            format_func=ui.ELIGIBILITY_WORDS.get,
            label_visibility="collapsed",
        )
        order = next(cells).selectbox("Order", [BEST, NEWEST], label_visibility="collapsed")
    with next(cells).popover("Filters", icon=":material/tune:", width="stretch"):
        roles, place, skills, companies = more_filters(found)
    chosen = [match.role_name(r) for r in roles] + [match.skill_name(s) for s in skills] + companies
    if place:
        chosen.append(place)
    if chosen:
        st.caption(f"Also filtered by: {ui.esc(', '.join(chosen))}")
    wanted = data.JobFilter(tuple(eligibility), tuple(roles), tuple(skills), tuple(companies), place, text)
    return wanted, order


def wanted_job(key: data.Stamp) -> str | None:
    """The job another page asked to open. Read once, so that a later choice in the list wins."""
    asked = st.query_params.get("job")
    if asked and st.session_state.get("job_asked_for") != asked:
        st.session_state["job_asked_for"] = asked
        return asked if any(job["job_id"] == asked for job in data.jobs(key)) else None
    return None


def start_again_after(wanted: data.JobFilter) -> None:
    """A new search opens its own first result, not the job I was reading before it."""
    before = st.session_state.get("jobs_filter", wanted)
    st.session_state["jobs_filter"] = wanted
    if before != wanted:
        for name in ("clear_jobs", "unclear_jobs", "public_jobs"):
            st.session_state.pop(f"chosen_{name}", None)


@st.fragment
def browse(key: data.Stamp, found: list[dict], name: str, nothing: str) -> None:
    """The list, and the chosen posting beside it. Only this part is drawn again when I pick another."""
    if data.stamp() != key:
        st.rerun()  # something was saved, so every page piece that shows it has to be drawn again
    by_id = {item.job["job_id"]: item for item in data.scored(key)}
    company_labels = {c.company_id: c.label for c in data.company_labels(key)} if key.public else {}
    chosen_key = f"chosen_{name}"
    chosen = next((job for job in data.jobs(key) if job["job_id"] == st.session_state.get(chosen_key)), None)
    if not found and not chosen:
        ui.empty(nothing, name)
        return
    ids = [job["job_id"] for job in found]
    chosen = chosen or found[0]
    if chosen["job_id"] in ids:  # walking on with the keyboard past the last row shows more rows
        at = ids.index(chosen["job_id"])
        if at >= ui.limit(name, STEP):
            st.session_state[name] = (at // STEP + 1) * STEP
    with st.container(key=f"split_{name}"):
        with st.container(key=f"list_{name}"):
            for job in found[: ui.limit(name, STEP)]:
                ui.pick_row(key, job, by_id.get(job["job_id"]), name, job is chosen)
            ui.more_button(name, len(found), STEP)
        with st.container(key=f"detail_{name}"):
            item = by_id.get(chosen["job_id"])
            label = item.label if item else company_labels.get(chosen["company_id"])
            ui.job_detail(key, chosen, item, label, name, ids)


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
    note = f"{len(found):,} {fields.word()} roles in {facts['open']:,} open postings, collected {facts['collected']}."
    if facts["unclassified"]:
        note += f" {facts['unclassified']:,} are not sorted yet and are not listed."
    ui.header("Jobs", note)
    wanted, order = read_filters(key, found)
    mentioning = data.ids_mentioning(key, wanted.text) if wanted.text.strip() and not key.public else None
    matching = in_order(key, data.filter_jobs(found, wanted, mentioning), order)
    nothing = "No posting matches these filters. Try fewer of them, or a shorter search."
    start_again_after(wanted)
    asked = wanted_job(key)

    if key.public:
        st.markdown(f"### {len(matching):,} postings match")
        if asked:
            st.session_state["chosen_public_jobs"] = asked
        browse(key, matching, "public_jobs", nothing)
        return
    chosen = wanted.eligibility or ELIGIBILITY_CHOICES
    clear = [job for job in matching if job.get("eligibility") in chosen]
    unclear = [job for job in matching if job.get("eligibility") in ("unclear", None)]
    names = [f"Matching ({len(clear):,})", f"Post does not say ({len(unclear):,})"]
    start = names[0]
    if asked:
        says = next(job for job in found if job["job_id"] == asked).get("eligibility")
        start = names[1] if says in ("unclear", None) else names[0]
        st.session_state["chosen_unclear_jobs" if start == names[1] else "chosen_clear_jobs"] = asked
    # Only the open tab is drawn: two copies of the list would answer the same keyboard keys.
    first, second = st.tabs(names, default=start, on_change="rerun")
    if first.open:
        with first:
            browse(key, clear, "clear_jobs", nothing)
    if second.open:
        with second:
            st.caption("These posts do not say who can apply. Read them before applying.")
            browse(key, unclear, "unclear_jobs", nothing)


render()
