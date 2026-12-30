"""The questions about me, asked by the setup and again on the Preferences page.

Each function draws one group of questions and returns a function that gives the checked answers as
profile lines, or raises ValueError with a message for the person answering.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import streamlit as st

from career_buddy import clock, config, geo
from career_buddy.coach import match
from career_buddy.me import profile, skillset
from career_buddy.models import TECH_ROLES
from dashboard import data, ui

Answers = Callable[[], dict[str, Any]]
NONE_CHOSEN = "None, or not in this list"


def _place(options: list, value: Any) -> int | None:
    return options.index(value) if value in options else None


def studies(mine: dict[str, Any]) -> Answers:
    degrees, today = profile.degrees(), clock.today_local()
    left, right = st.columns([2, 3])
    names = list(degrees)
    course = left.selectbox("Degree", names, index=_place(names, mine.get("course")), placeholder="Choose")
    known = degrees.get(course, {})
    fields = [known["field"]] if known.get("field") else profile.fields()
    field = right.selectbox(
        "Field of study",
        fields,
        index=0 if len(fields) == 1 else _place(fields, mine.get("field")),
        placeholder="Choose",
        disabled=len(fields) == 1,
        key=f"field_{len(fields)}",
    )
    special = [NONE_CHOSEN, *profile.specializations()]
    chosen = st.selectbox(
        "Specialization",
        special,
        index=_place(special, mine.get("specialization")) or 0,
        help="It decides which roles are suggested to you. You can change them in a moment.",
    )
    left, right = st.columns([2, 3])
    usual = mine.get("course_years") if course == mine.get("course") else None
    years = left.number_input(
        "Length of the course, in years", 1, 8, int(usual or known.get("years", 4)), key=f"years_{course}"
    )
    graduation = [*range(today.year - 5, today.year + 8)]
    finish = right.selectbox(
        "Year you finish, or finished",
        graduation,
        index=_place(graduation, mine.get("graduation_year")),
        placeholder="Choose",
    )

    def answers() -> dict[str, Any]:
        specialization = None if chosen == NONE_CHOSEN else chosen
        return profile.studies(course, field, specialization, int(years), finish)

    if course and finish:
        values = {"degree_level": known["level"], "course_years": years, "graduation_year": finish}
        with st.container(key="said_back"):
            st.markdown(profile.stage_words(values, today))
    return answers


def wishes(mine: dict[str, Any]) -> Answers:
    roles = st.multiselect(
        "Roles, the one you like most first",
        TECH_ROLES,
        default=[role for role in mine.get("preferred_roles") or [] if role in TECH_ROLES],
        format_func=lambda role: ui.sentence(match.role_name(role)),
        placeholder="Choose roles",
    )
    st.caption("Every tech job stays in your list. These roles come higher in it.")
    cities = st.multiselect(
        "Cities where you can work on site",
        geo.INDIAN_CITIES,
        default=[city for city in mine.get("onsite_cities") or [] if city in geo.INDIAN_CITIES],
        placeholder="Choose cities",
    )
    remote = st.toggle("Show remote jobs too", value=mine.get("open_to_remote", True))
    others = [code for code in geo.COUNTRIES if code != "IN"]
    abroad = st.multiselect(
        "Countries besides India where you may already work",
        sorted(others, key=geo.COUNTRIES.get),
        default=[code for code in mine.get("work_authorisation") or [] if code in others],
        format_func=geo.COUNTRIES.get,
        placeholder="None",
        help="Only countries where you need no visa for a job. Leave it empty if you are not sure.",
    )
    hours = st.slider(
        "Hours a week for learning something new", 1, 30, int(mine.get("study_hours_per_week") or 8)
    )
    return lambda: profile.wishes(roles, cities, remote, abroad, hours)


def skills(mine: data.Me) -> Callable[[], None]:
    """Two lists to correct. Returns what saves them."""
    every = sorted(skillset.skill_dictionary.all_skills(), key=lambda skill: match.skill_name(skill).lower())
    # New evidence starts the lists afresh, so the keys change with it.
    version = hash(tuple(sorted(mine.levels.items())))
    lists = {}
    for level, title in (
        (skillset.HAVE, "You can use these on your own"),
        (skillset.LEARNING, "You are still learning these"),
    ):
        lists[level] = st.multiselect(
            title,
            every,
            default=[skill for skill, stands in mine.levels.items() if stands == level],
            format_func=match.skill_name,
            placeholder="Type to find a skill",
            key=f"skills_{level}_{version}",
        )
    return lambda: data.choose_skills(lists[skillset.HAVE], lists[skillset.LEARNING])


def claude() -> None:
    """My own key for Claude: add it, or take it away again. It is never shown."""
    llm, saved = config.settings()["llm"], bool(config.secret("ANTHROPIC_API_KEY"))
    if llm["provider"] == "claude_cli":
        st.markdown(f"Claude is on, through the `claude` program on this computer. Model: {llm['model']}.")
        return
    if saved and llm["provider"] == "anthropic_api":
        st.markdown(
            f"Claude is **on** with your own key. At most {llm['daily_call_cap']} questions a day, "
            f"to {llm['model']}."
        )
        if st.button("Remove the key", icon=":material/delete:"):
            config.save_secret("ANTHROPIC_API_KEY", None)
            config.choose_setting("llm", provider="none")
            st.rerun()
        return
    with st.form("claude_key", border=False, clear_on_submit=True):
        key = st.text_input("Anthropic API key", type="password", placeholder="sk-ant-...")
        pressed = st.form_submit_button("Save the key and switch Claude on", icon=":material/key:")
    st.caption(
        "You make a key at [platform.claude.com](https://platform.claude.com/settings/keys) and pay Anthropic for "
        f"what is used: at most {llm['daily_call_cap']} questions a day. The key is saved in the file `.env` on "
        "this computer. It is not tried out until Claude is first needed."
    )
    if pressed:
        key = key.strip()
        if not key.startswith("sk-ant-"):
            st.error("That does not look like an Anthropic key. It starts with sk-ant-.")
        elif ui.save(lambda: config.save_secret("ANTHROPIC_API_KEY", key), "Key saved. Claude is on."):
            config.choose_setting("llm", provider="anthropic_api")
            st.rerun()
