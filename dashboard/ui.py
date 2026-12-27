"""Words and layout pieces shared by the pages.

Job and news text is untrusted: everything from it goes through `esc` (or the report helpers,
which escape) and `md` before Streamlit reads it as Markdown. Pages never write HTML. They put
Markdown into containers with a key, and `style.css` lays those containers out.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import date

import duckdb
import streamlit as st

from career_buddy import config
from career_buddy.coach import match
from career_buddy.reports import common
from career_buddy.text import md_escape, safe_url
from dashboard import data

# (file next to app.py, title, address, needs my profile)
PAGES = (
    ("views/today.py", "Today", "today", False),
    ("views/jobs.py", "Jobs", "jobs", False),
    ("views/companies.py", "Companies", "companies", False),
    ("views/events.py", "Layoffs and hiring", "layoffs-and-hiring", False),
    ("views/radar.py", "Radar", "radar", False),
    ("views/coach.py", "Coach", "coach", True),
    ("views/applications.py", "Applications", "applications", True),
    ("views/health.py", "Data health", "data-health", False),
)

PUBLIC_NOTE = (
    "Public view. Listings from private sources, full job descriptions, and everything based on a "
    "profile or on applications are left out."
)
ELIGIBILITY_WORDS = {
    "eligible_now": "You can apply now",
    "eligible_later": "You can apply later",
    "unclear": "The post does not say",
    "not_eligible": "You cannot apply",
}
# The highlighter yellow is kept for one thing only: what can be applied for today.
ELIGIBILITY_COLOURS = {"eligible_now": "yellow", "eligible_later": "green"}
EVENT_COLOURS = {
    "layoff": "orange",
    "hiring_freeze": "orange",
    "office_closing": "orange",
    "hiring_drive": "green",
    "office_opening": "green",
}
HAVE, LEARNING, MISSING = ":green[●]", ":green[◐]", ":gray[○]"
MISSING_SHOWN = 5
SCORE_PARTS = {
    "skills": ("Skills", match.SKILL_POINTS),
    "role": ("Role", match.ROLE_POINTS),
    "location": ("Place", match.LOCATION_POINTS),
    "freshness": ("Freshness", match.FRESHNESS_POINTS),
    "company": ("Company", match.COMPANY_POINTS),
}
NO_POSTINGS = "No job postings are stored yet. Run `uv run buddy daily` to collect them."
UNCLASSIFIED = "Postings are stored but not sorted into roles yet. Run `uv run buddy classify` to sort them."
_LINK_TARGET = re.compile(r"(\]\([^)\s]*\))")
_MONTH = re.compile(r"\b(\d{4})-(\d{2})\b(?!-)")


# --- Text ----------------------------------------------------------------------------------------


def md(text: str) -> str:
    """Stop `$` in untrusted text turning into a formula; link addresses are left as they are."""
    parts = _LINK_TARGET.split(text)
    return "".join(part if index % 2 else part.replace("$", "\\$") for index, part in enumerate(parts))


def esc(text: str | None, limit: int | None = None) -> str:
    return md(md_escape(common.short(text, limit) if limit else text))


def months(text: str) -> str:
    """'2026-09 to 2026-11' as 'Sep 2026 to Nov 2026'."""
    return _MONTH.sub(lambda found: f"{date(int(found[1]), int(found[2]), 1):%b %Y}", text)


def words(value: str) -> str:
    return value.replace("_", " ")


def sentence(text: str) -> str:
    """The report helpers write fragments; on their own line they start with a capital."""
    return text[:1].upper() + text[1:]


def badge(text: str, colour: str) -> str:
    """A coloured label. Only for our own fixed words, never for text from a post."""
    return f":{colour}-badge[{text}]"


# --- Page pieces ---------------------------------------------------------------------------------


def header(title: str, intro: str = "") -> None:
    st.title(title)
    if intro:
        with st.container(key="intro"):
            st.markdown(intro)
    if config.is_public_mode():
        st.info(PUBLIC_NOTE)


def private_page(title: str, what: str) -> None:
    """What a profile-based page shows in public mode."""
    header(title)
    empty(f"{what} is built from a personal profile, so it is not shown in the public view.", "private")


def empty(text: str, name: str) -> None:
    """An empty state: what is missing and what makes it appear."""
    with st.container(key=f"empty_{name}"):
        st.markdown(text)


def side(title: str, name: str):
    """A titled section in the narrow column."""
    box = st.container(key=f"side_{name}")
    box.subheader(title)
    return box


def limit(key: str, step: int) -> int:
    """How many items of a long list to draw."""
    return st.session_state.get(key, step)


def more_button(key: str, total: int, step: int) -> None:
    shown = limit(key, step)
    if total > shown:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button(
                f"Show {min(step, total - shown)} more",
                key=f"{key}_more",
                on_click=lambda: st.session_state.update({key: shown + step}),
            )
            st.caption(f"Showing {shown:,} of {total:,}", width="content")


def save(action: Callable[[], object], done: str) -> bool:
    """Run one change and say what happened. A refused change keeps its own message."""
    try:
        action()
    except ValueError as exc:
        st.error(esc(str(exc)))
    except (OSError, duckdb.Error):
        logging.getLogger(__name__).exception("could not save an application")
        st.error("Could not save. Another command may be using the files; try again in a moment.")
    else:
        st.toast(done, icon=":material/check:")
        return True
    return False


# --- Postings ------------------------------------------------------------------------------------


def credit(job: dict) -> str:
    """The credit a source's terms ask for, ready to follow the company and place."""
    return common.source_note(job).replace(" · ", ", ")


def age(job: dict, today: date) -> str:
    found = match.age_in_days(job, today)
    if not found:
        return ""
    days, posted = found
    when = "today" if days == 0 else "1 day ago" if days == 1 else f"{days} days ago"
    return f"{'Posted' if posted else 'First seen'} {when}"


def state(job: dict, today: date) -> str:
    """Whether I can apply, how old the post is and when it closes, one per line."""
    lines = []
    if job.get("eligibility"):
        colour = ELIGIBILITY_COLOURS.get(job["eligibility"], "gray")
        lines.append(badge(ELIGIBILITY_WORDS[job["eligibility"]], colour))
    lines.append(age(job, today))
    if job.get("apply_by"):
        lines.append(f"**Apply by {common.day(job['apply_by'])}**")
    if job.get("possibly_inactive"):
        lines.append("Possibly inactive")
    return "  \n".join(line for line in lines if line)


def skill_line(scored: match.ScoredJob, distances: dict[str, float]) -> str:
    """Every skill the post asks for that I have or am learning, then the first few I do not have."""
    if not scored.skills_read:
        return "No skills could be read from this post."
    matched = sorted(scored.score.matched, key=lambda skill: distances.get(skill, 1.0))
    items = [
        f"{HAVE if distances.get(skill) == 0.0 else LEARNING} {esc(match.skill_name(skill))}"
        for skill in matched
    ]
    items += [f"{MISSING} {esc(match.skill_name(skill))}" for skill in scored.score.missing[:MISSING_SHOWN]]
    more = len(scored.score.missing) - MISSING_SHOWN
    if more > 0:
        items.append(f":gray[and {more} more you do not have]")
    return "\n".join(f"- {item}" for item in items)


def skill_key() -> None:
    """What the three circles mean, once above a list."""
    with st.container(key="glyphs"):
        st.markdown(f"- {HAVE} you have it\n- {LEARNING} you are learning it\n- {MISSING} you do not have it")


def wanted_line(job: dict) -> str:
    """The skills a post names, for the public view, where nobody's skills are compared."""
    names = [esc(match.skill_name(skill)) for skill in match.wanted_skills(job)]
    if not names:
        return "No skills could be read from this post."
    more = f" and {len(names) - 8} more" if len(names) > 8 else ""
    return f"Asks for {', '.join(names[:8])}{more}"


def job_row(
    key: data.Stamp,
    job: dict,
    scored: match.ScoredJob | None,
    label: str | None,
    where: str,
    note: str = "",
) -> None:
    """One posting: score, title, whether I can apply and the skill fit. The rest opens in place.

    `style.css` places the children by position, so there are always exactly five.
    """
    kind = "jobrow" if scored else "jobrow_plain"  # the plain one hides the empty score
    with st.container(key=f"{kind}_{where}_{job['job_id']}"):
        st.markdown(f"**{scored.score.total:.0f}**  \nof 100" if scored else "&nbsp;")
        lines = [f"**{common.title_link(job)}**", common.company_and_place(job) + credit(job)]
        if note:
            lines.append(note)
        st.markdown(md("  \n".join(lines)))
        st.markdown(state(job, key.today))
        st.markdown(skill_line(scored, data.skill_distances(key)) if scored else wanted_line(job))
        with st.expander("Details", type="compact"):
            job_details(key, job, scored, label, where)


def job_details(
    key: data.Stamp, job: dict, scored: match.ScoredJob | None, label: str | None, where: str
) -> None:
    """The reasons and the full text exist only in the private view."""
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(md(f"**What the post asks for**  \n{sentence(common.requirements(job))}"))
        if job.get("reasons"):
            reasons = "\n".join(f"- {esc(reason, 300)}" for reason in job["reasons"])
            st.markdown(f"**Why you can or cannot apply**\n{reasons}")
        st.markdown(f"**Company label**  \n{md_escape(label) if label else 'Not on the watchlist'}")
    with right:
        if scored:
            rows = "\n".join(
                f"| {name} | {scored.score.parts[part]:g} of {most} |"
                for part, (name, most) in SCORE_PARTS.items()
            )
            st.markdown(f"| Where the score comes from | Points |\n|---|---:|\n{rows}")
            st.caption(sentence(esc(scored.score.why)))
    if key.public:
        return
    with st.container(horizontal=True, vertical_alignment="center"):
        link = safe_url(job["url"])
        if link:
            st.link_button("Open the post", link, icon=":material/open_in_new:")
        track_button(key, job["job_id"], where)
        full = st.toggle("Show the full text here", key=f"post_{job['job_id']}")
    if full:
        # st.text never reads Markdown or HTML.
        st.text(data.description(key, job["job_id"]) or "No description was stored.")


def track_button(key: data.Stamp, job_id: str, where: str) -> None:
    status = data.tracked_status(key).get(job_id)
    if status:
        st.markdown(f"On your Applications page: {status}", width="content")
        return
    st.button(
        "Track this job",
        key=f"track_{where}_{job_id}",
        icon=":material/bookmark_add:",
        help="Saves it to your Applications page. Nothing is sent to the company.",
        on_click=save,
        args=(lambda: data.track_job(job_id), "Saved to Applications."),
    )


# --- Company events ------------------------------------------------------------------------------


def event_body(event: dict) -> str:
    """Company, kind, headline, then how sure it is and where it was read."""
    kind = badge(words(event["type"]), EVENT_COLOURS.get(event["type"], "gray"))
    country = f" {md_escape(event['country'])}" if event.get("country") else ""
    lines = [f"**{md_escape(common.short(event['company_name'], 50))}** {kind}{country}"]
    if event.get("headline"):
        lines.append(md_escape(common.short(event["headline"], 130)))
    if event.get("stated_reason"):
        lines.append(f"Stated reason: {md_escape(common.short(event['stated_reason'], 200))}")
    lines.append(f":gray[{md_escape(event['confidence']).capitalize()}, from] {common.event_sources(event)}")
    return "  \n".join(lines)


def event_row(event: dict, where: str) -> None:
    """One event across the page. `style.css` places the children by position, so the size comes last."""
    when = event["date"]
    with st.container(key=f"eventrow_{where}_{event['event_id']}"):
        st.markdown(f"**{when.day} {when:%b}**  \n{when.year}" if when else "No date")
        st.markdown(md(event_body(event)))
        size = common.event_size(event)
        if size:
            st.markdown(size.replace(", ", "  \n"))


def event_brief(event: dict) -> None:
    """One event in a narrow column."""
    size = common.event_size(event)
    facts = common.day(event["date"]) + (f", {size}" if size else "")
    st.markdown(md(f"{event_body(event)}  \n:gray[{facts}]"))


# --- Applications --------------------------------------------------------------------------------


def follow_up(row: dict) -> str:
    """One application whose reminder date has arrived."""
    title = common.md_link(common.short(row["title"]), row["url"])
    return md(
        f"**{title}**  \n{esc(row['company_name'])}  \n{row['status']}, due {common.day(row['follow_up_on'])}"
    )
