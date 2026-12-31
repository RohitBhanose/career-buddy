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
from career_buddy.coach import advice, match
from career_buddy.reports import common
from career_buddy.text import md_escape, safe_url
from dashboard import data

# (file next to app.py, title, address, needs my profile)
PAGES = (
    ("views/today.py", "Today", "today", False),
    ("views/jobs.py", "Jobs", "jobs", False),
    ("views/check_job.py", "Check a job", "check-a-job", True),
    ("views/apply.py", "Apply", "apply", True),
    ("views/me.py", "My resume", "my-resume", True),
    ("views/companies.py", "Companies", "companies", False),
    ("views/events.py", "Layoffs and hiring", "layoffs-and-hiring", False),
    ("views/radar.py", "Radar", "radar", False),
    ("views/coach.py", "Coach", "coach", True),
    ("views/preferences.py", "Preferences", "preferences", True),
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
HAVE, LEARNING, MISSING = "You have", "Learning", "Missing"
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
    """A coloured word; yellow is drawn as a highlighter. Only for our own fixed words, never for text from a post."""
    return f":yellow-background[{text}]" if colour == "yellow" else f":{colour}[{text}]"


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


def state(job: dict, today: date, say_who: bool = True) -> str:
    """Whether I can apply, how old the post is and when it closes, one per line.

    Without `say_who` the first is left out, for lists whose heading says it for every row.
    """
    lines = []
    if say_who and job.get("eligibility"):
        colour = ELIGIBILITY_COLOURS.get(job["eligibility"], "gray")
        lines.append(badge(ELIGIBILITY_WORDS[job["eligibility"]], colour))
    lines.append(age(job, today))
    if job.get("apply_by"):
        lines.append(f"**Apply by {common.day(job['apply_by'])}**")
    if job.get("possibly_inactive"):
        lines.append("Possibly inactive")
    return "  \n".join(line for line in lines if line)


def state_line(job: dict, today: date) -> str:
    """The same facts in one line. A highlighter stroke ends by itself, so no comma follows it."""
    first, *others = state(job, today).split("  \n")
    rest = ", ".join(fact[:1].lower() + fact[1:] for fact in others).replace("**Apply by", "**apply by")
    return f"{first}{' ' if first.startswith(':yellow') else ', '}{rest}" if rest else first


def skill_line(scored: match.ScoredJob, distances: dict[str, float]) -> str:
    """Every skill the post asks for that I have or am learning, then the first few I do not have."""
    if not scored.skills_read:
        return "No skills could be read from this post."
    matched = sorted(scored.score.matched, key=lambda skill: distances.get(skill, 1.0))
    have = [skill for skill in matched if distances.get(skill) == 0.0]
    return skill_words(
        have, [skill for skill in matched if skill not in have], scored.score.missing, MISSING_SHOWN
    )


def skill_words(have: list[str], learning: list[str], missing: list[str], most: int | None = None) -> str:
    """Skills in up to three groups, each named in words, with at most `most` missing ones."""
    lines = []
    for title, found in ((HAVE, have), (LEARNING, learning), (MISSING, missing)):
        shown = found[:most] if title == MISSING else found
        more = f" and {len(found) - len(shown)} more" if len(found) > len(shown) else ""
        if found:
            lines.append(f"- **{title}** {', '.join(esc(match.skill_name(skill)) for skill in shown)}{more}")
    return "\n".join(lines)


def wanted_line(job: dict) -> str:
    """The skills a post names, for the public view, where nobody's skills are compared."""
    names = [esc(match.skill_name(skill)) for skill in match.wanted_skills(job)]
    if not names:
        return "No skills could be read from this post."
    more = f" and {len(names) - 8} more" if len(names) > 8 else ""
    return f"Asks for {', '.join(names[:8])}{more}"


def place_line(job: dict) -> str:
    return common.company_and_place(job) + credit(job)


def score_cell(scored: match.ScoredJob | None, where: str, job_id: str) -> None:
    """The match out of 100. The stylesheet writes it in the margin of the page."""
    with st.container(key=f"score_{where}_{job_id}"):
        if scored:
            st.markdown(f"**{scored.score.total:.0f}**")


def fit_line(scored: match.ScoredJob, distances: dict[str, float]) -> str:
    """How many of the wanted skills I have, for rows too narrow to name them."""
    if not scored.skills_read:
        return "No skills could be read"
    have = sum(distances.get(skill) == 0.0 for skill in scored.score.matched)
    return f"You have {have} of {len(scored.score.matched) + len(scored.score.missing)} skills"


def open_job(job_id: str) -> None:
    """Go to the Jobs page with this job open beside the list."""
    st.switch_page("views/jobs.py", query_params={"job": job_id})


def job_row(
    key: data.Stamp,
    job: dict,
    scored: match.ScoredJob | None,
    where: str,
    note: str = "",
    say_who: bool = True,
) -> None:
    """One posting across the page: score, title, whether I can apply and the skill fit.

    The whole row is a button that opens the job. `style.css` places the children by position, so there
    are always exactly five.
    """
    kind = "jobrow" if scored else "jobrow_plain"  # the plain one hides the empty score
    with st.container(key=f"{kind}_{where}_{job['job_id']}"):
        score_cell(scored, where, job["job_id"])
        lines = [f"**{esc(job['title'], 100)}**", place_line(job)]
        if note:
            lines.append(note)
        st.markdown(md("  \n".join(lines)))
        st.markdown(state(job, key.today, say_who))
        st.markdown(skill_line(scored, data.skill_distances(key)) if scored else wanted_line(job))
        if st.button(f"Open {esc(job['title'], 100)}", key=f"open_{where}_{job['job_id']}"):
            open_job(job["job_id"])


# --- A list with the chosen posting beside it ----------------------------------------------------


def pick_row(key: data.Stamp, job: dict, scored: match.ScoredJob | None, where: str, chosen: bool) -> None:
    """One posting in the narrow list. The chosen one has its own key, so that the stylesheet can mark it."""
    kind = "picked" if chosen else "pick"
    with st.container(key=f"{kind}_{where}_{job['job_id']}"):
        score_cell(scored, f"pick_{where}", job["job_id"])
        st.markdown(md(f"**{esc(job['title'], 90)}**  \n{place_line(job)}"))
        facts = [state_line(job, key.today)]
        if scored:
            facts.append(fit_line(scored, data.skill_distances(key)))
        st.markdown("  \n".join(facts))
        st.button(
            f"Show {esc(job['title'], 90)}",
            key=f"show_{where}_{job['job_id']}",
            on_click=st.session_state.update,
            args=({f"chosen_{where}": job["job_id"]},),
        )


def step_buttons(ids: list[str], chosen: str, where: str) -> None:
    """Walk through the list without the mouse."""
    at = ids.index(chosen) if chosen in ids else -1
    for label, shortcut, to in (("Previous", "K", at - 1), ("Next", "J", at + 1)):
        st.button(
            label,
            key=f"{label.lower()}_{where}",
            type="tertiary",
            shortcut=shortcut,
            disabled=not 0 <= to < len(ids),
            on_click=st.session_state.update,
            args=({f"chosen_{where}": ids[to] if 0 <= to < len(ids) else chosen},),
        )


def job_detail(
    key: data.Stamp,
    job: dict,
    scored: match.ScoredJob | None,
    label: str | None,
    where: str,
    ids: list[str],
) -> None:
    """Everything known about one posting. The reasons and the full text exist only in the private view."""
    with st.container(key=f"detail_head_{where}"):
        with st.container(horizontal=True, vertical_alignment="center", key=f"detail_top_{where}"):
            st.markdown(state_line(job, key.today), width="content")
            with st.container(horizontal=True, width="content", key=f"steps_{where}"):
                step_buttons(ids, job["job_id"], where)
        st.header(esc(job["title"], 140), anchor=False)
        st.markdown(md(place_line(job)))
        with st.container(horizontal=True, vertical_alignment="center"):
            if not key.public and st.button(
                "Fit my resume to this job",
                key=f"fit_{where}_{job['job_id']}",
                type="primary",
            ):
                open_application(job["job_id"])
            if link := safe_url(job["url"]):
                st.link_button("Open the post", link)
            if not key.public:
                track_button(key, job["job_id"], where)
    if scored:
        score_card(scored, where)
        skill_groups(scored, data.skill_distances(key))
    else:
        st.markdown(wanted_line(job))
    if scored and not key.public:
        before_applying(key, scored, where)
    if job.get("reasons") and not key.public:
        reasons = "\n".join(f"- {esc(reason, 300)}" for reason in job["reasons"])
        st.markdown(f"### Why you can or cannot apply\n{reasons}")
    st.markdown(md(f"### What the post asks for\n{sentence(common.requirements(job))}"))
    st.markdown(f"### Company trend\n{md_escape(label) if label else 'Not on the watchlist'}")
    if key.public:
        return
    st.markdown("### The full post")
    with st.container(key=f"fulltext_{where}"):
        # st.text never reads Markdown or HTML.
        st.text(
            data.description(key, job["job_id"]) or "No description was stored. Open the post to read it."
        )


def score_card(scored: match.ScoredJob, where: str) -> None:
    """The match and the five parts it is made of, each as a bar."""
    with st.container(key=f"scorecard_{where}"):
        st.markdown(f"**{scored.score.total:.0f}**  \nmatch of 100")
        with st.container(key=f"scoreparts_{where}"):
            for part, (name, most) in SCORE_PARTS.items():
                points = scored.score.parts[part]
                st.progress(min(points / most, 1.0), text=f"{name} {points:g} of {most}")


def skill_groups(scored: match.ScoredJob, distances: dict[str, float]) -> None:
    """Every skill the post names, sorted into what I have, am learning and do not have."""
    if not scored.skills_read:
        st.markdown("### Skills\nNo skills could be read from this post.")
        return
    have = [skill for skill in scored.score.matched if distances.get(skill) == 0.0]
    learning = [skill for skill in scored.score.matched if skill not in have]
    with st.container(key="skilltable"):
        for title, found in (
            ("You have", have),
            ("You are learning", learning),
            ("You do not have", scored.score.missing),
        ):
            if found:
                st.markdown(f"**{title}**  \n{', '.join(esc(match.skill_name(skill)) for skill in found)}")


STEP_GROUPS = (
    (advice.CHECK, "Check first"),
    (advice.RESUME, "Improve on your resume"),
    (advice.LEARN, "Learn, the biggest gain first"),
)


def before_applying(key: data.Stamp, scored: match.ScoredJob, where: str) -> None:
    """The list of things to improve for this job, with what each skill would add to the match."""
    found = data.advice(key, scored)
    st.markdown("### Before you apply")
    if not found:
        st.markdown("Nothing stands out. Fit your resume to this job and send it.")
        return
    now, then = scored.score.total, advice.reachable(scored.score.total, found)
    if then > now:
        st.markdown(f"Your match is **{now:.0f}** now. With the skills below it would be **{then:.0f}**.")
    with st.container(key=f"advice_{where}"):
        for kind, title in STEP_GROUPS:
            steps = [step for step in found if step.kind == kind]
            if steps:
                st.markdown(f"**{title}**\n" + "\n".join(map(step_line, steps)))


def step_line(step: advice.Step) -> str:
    gain = f" {badge(f'+{step.points:.0f}', 'green')}" if step.points >= 0.5 else ""
    guide = f" {common.md_link('Read the guide', step.link)}" if step.link else ""
    return f"- **{esc(step.title, 120)}**{gain}  \n  {esc(step.detail, 400)}{guide}"


def open_application(job_id: str) -> None:
    """Go to the Apply page with this job chosen."""
    st.switch_page("views/apply.py", query_params={"job": job_id})


def skill_items(skills: list[tuple[str, str | None]]) -> str:
    """The same groups for skills that come with a level."""
    groups = {level: [skill for skill, found in skills if found == level] for level in ("have", "learning")}
    missing = [skill for skill, level in skills if level not in groups]
    return skill_words(groups["have"], groups["learning"], missing)


def track_button(key: data.Stamp, job_id: str, where: str) -> None:
    status = data.tracked_status(key).get(job_id)
    if status:
        st.markdown(f"On your Applications page: {status}", width="content")
        return
    st.button(
        "Track this job",
        key=f"track_{where}_{job_id}",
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
