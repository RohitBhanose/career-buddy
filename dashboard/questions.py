"""The questions about me, asked by the setup and again on the Preferences page.

Each function draws one group of questions and returns a function that gives the checked answers as
profile lines, or raises ValueError with a message for the person answering.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time
from typing import Any

import streamlit as st

from career_buddy import clock, config, geo, llm_usage, schedule
from career_buddy import fields as packs
from career_buddy.coach import match
from career_buddy.http import PoliteClient
from career_buddy.llm import LLM
from career_buddy.me import profile, skillset
from career_buddy.sources import adzuna
from career_buddy.storage.store import Store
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
    special = [NONE_CHOSEN, *profile.specializations(field)]
    chosen = st.selectbox(
        "Specialization",
        special,
        index=_place(special, mine.get("specialization")) or 0,
        key=f"specialization_{packs.pack_of(field)}",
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

    pack = packs.pack_of(field)
    if field and packs.is_experimental(pack):
        st.info(
            f"**{ui.esc(field)} is new here and still experimental.** Its rules have not been checked by hand on "
            "enough real posts, so a job can be sorted wrongly. Read each post before you decide. "
            f"{ui.esc(packs.about(pack).get('note', ''), 400)}",
            icon=":material/science:",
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
        packs.roles(),
        default=[role for role in mine.get("preferred_roles") or [] if role in packs.roles()],
        format_func=lambda role: ui.sentence(match.role_name(role)),
        placeholder="Choose roles",
    )
    st.caption(f"Every {packs.word()} job stays in your list. These roles come higher in it.")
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


DAILY = {
    schedule.ASK: "A small window asks me, and I press Start",
    schedule.AUTOMATIC: "By itself, every day",
    schedule.OFF: "Only when I ask, on the Today page",
}


def daily() -> Callable[[], None]:
    """How new jobs come every day. Returns what sets it on this computer."""
    now = schedule.chosen()
    mode = st.radio(
        "How should new jobs come?",
        list(DAILY),
        index=list(DAILY).index(now["collect"] or schedule.ASK),
        format_func=DAILY.get,
    )
    hour, minute = map(int, now["at"].split(":"))
    at = time(hour, minute)
    if mode != schedule.OFF:
        at = st.time_input("Time of day", at, step=900, width=220)
        st.caption("When the computer is off or asleep at that time, it happens the next time you use it.")
    return lambda: schedule.choose(mode, f"{at:%H:%M}")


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


def more_jobs() -> None:
    """My own free key for Adzuna, which knows many employers in India without a public job board."""
    if config.secret("ADZUNA_APP_ID") and config.secret("ADZUNA_APP_KEY"):
        st.markdown("Adzuna is **on**. Its jobs come with the next collection.")
        if st.button("Remove the Adzuna key", icon=":material/delete:"):
            config.save_secret("ADZUNA_APP_ID", None)
            config.save_secret("ADZUNA_APP_KEY", None)
            st.rerun()
        return
    st.markdown("Many employers in India have no public job board. Adzuna lists a part of their jobs.")
    with st.form("adzuna_key", border=False, clear_on_submit=True):
        left, right = st.columns(2)
        app_id = left.text_input("Application ID", type="password")
        app_key = right.text_input("Application key", type="password")
        pressed = st.form_submit_button("Test the key and switch Adzuna on", icon=":material/key:")
    st.caption(
        "Both are free at [developer.adzuna.com](https://developer.adzuna.com/) and are saved in the file `.env` on "
        "this computer."
    )
    if not pressed:
        return
    app_id, app_key = app_id.strip(), app_key.strip()
    if not app_id or not app_key:
        st.error("Fill in both the ID and the key.")
        return

    def add() -> None:
        with PoliteClient() as client:
            adzuna.check_key(app_id, app_key, Store(), client, clock.utcnow())
        config.save_secret("ADZUNA_APP_ID", app_id)
        config.save_secret("ADZUNA_APP_KEY", app_key)

    with st.spinner("Asking Adzuna whether the key works"):
        works = ui.save(add, "The key works. Adzuna is on.")
    if works:
        st.rerun()


def _limit(llm: dict[str, Any]) -> None:
    """The most questions in one day. Every choice is kept at once."""
    chosen = st.number_input(
        "Most questions a day",
        1,
        llm_usage.MOST_CALLS,
        min(int(llm["daily_call_cap"]), llm_usage.MOST_CALLS),
        help="A normal day needs only a few. Each answer is saved, so no post is asked about twice.",
        width=220,
    )
    if chosen != llm["daily_call_cap"]:
        config.choose_setting("llm", daily_call_cap=int(chosen))
        st.rerun()


def _used(llm: dict[str, Any]) -> None:
    """How much of today's limit is gone, what this month took, and why the newest question failed."""
    today = clock.today_utc()
    asked, month = LLM(llm, today).calls_today(), llm_usage.this_month(today, llm["provider"])
    limit = llm["daily_call_cap"]
    st.progress(min(1.0, asked / limit), f"**{asked}** of {limit} questions used today")
    if month.problem:
        st.warning(f"The last question failed. {ui.esc(month.problem)}")
    questions = f"{month.calls:,} question{'' if month.calls == 1 else 's'} this month"
    if llm["provider"] != "anthropic_api":
        st.caption(f"{questions}. They count towards the limits of your Claude plan.")
        return
    if month.calls:
        questions += f", {month.tokens_in:,} tokens read and {month.tokens_out:,} written"
    if month.calls and month.dollars is not None:
        cents = month.dollars * 100
        questions += (
            f". That is {f'about {cents:.1f} US cents' if cents >= 0.05 else 'less than 0.1 US cents'}"
        )
    st.caption(
        f"{questions}. Counted on this computer with the [prices]({llm_usage.PRICES_URL}) of "
        f"{llm_usage.PRICES_CHECKED:%d %B %Y}. Your [Anthropic account](https://platform.claude.com) shows what "
        "you really pay."
    )


def claude() -> None:
    """My own key for Claude: add it, see what it used, or take it away again. It is never shown."""
    llm, saved = config.settings()["llm"], bool(config.secret("ANTHROPIC_API_KEY"))
    own_key = llm["provider"] == "anthropic_api"
    if llm["provider"] == "claude_cli" or (saved and own_key):
        how = "with your own key" if own_key else "through the `claude` program on this computer"
        st.markdown(f"Claude is **on**, {how}. Model: {llm['model']}.")
        _used(llm)
        _limit(llm)
        if own_key and st.button("Remove the key", icon=":material/delete:"):
            config.save_secret("ANTHROPIC_API_KEY", None)
            config.choose_setting("llm", provider="none")
            st.rerun()
        return
    with st.form("claude_key", border=False, clear_on_submit=True):
        key = st.text_input("Anthropic API key", type="password", placeholder="sk-ant-...")
        pressed = st.form_submit_button("Test the key and switch Claude on", icon=":material/key:")
    st.caption(
        "You make a key at [platform.claude.com](https://platform.claude.com/settings/keys) and pay Anthropic for "
        f"what is used: at most {llm['daily_call_cap']} questions a day, which you can change. The test is free. "
        "The key is saved in the file `.env` on this computer."
    )
    if not pressed:
        return
    key = key.strip()
    if not key.startswith("sk-ant-"):
        st.error("That does not look like an Anthropic key. It starts with sk-ant-.")
        return

    def add() -> None:
        llm_usage.check_key(key, llm["model"])
        config.save_secret("ANTHROPIC_API_KEY", key)
        config.choose_setting("llm", provider="anthropic_api")

    with st.spinner("Asking Anthropic whether the key works"):
        works = ui.save(add, "The key works. Claude is on.")
    if works:
        st.rerun()
