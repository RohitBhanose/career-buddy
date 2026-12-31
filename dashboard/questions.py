"""The questions about me, asked by the setup and again on the Preferences page.

Each function draws one group of questions and returns a function that gives the checked answers as
profile lines, or raises ValueError with a message for the person answering.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time
from typing import Any

import streamlit as st

from career_buddy import clock, config, geo, llm_usage, providers, schedule
from career_buddy import fields as packs
from career_buddy.apply import forms
from career_buddy.coach import match
from career_buddy.http import PoliteClient
from career_buddy.llm import LLM, service_name, try_model
from career_buddy.me import profile, skillset
from career_buddy.sources import adzuna, mailbox
from career_buddy.storage.store import Store
from dashboard import data, ui

Answers = Callable[[], dict[str, Any]]
NONE_CHOSEN = "None, or not in this list"
CLAUDE, CLAUDE_MODEL = "anthropic_api", "claude-haiku-5-5"
NEW_AI = "new_ai"  # a tested key that waits for its model, in memory only


def _place(options: list, value: Any) -> int | None:
    return options.index(value) if value in options else None


def studies(mine: dict[str, Any]) -> Answers:
    degrees, today = profile.degrees(), clock.today_local()
    left, right = st.columns([3, 2])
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
    # Some courses are a specialization by themselves. My own earlier choice comes first.
    usual_special = (
        mine.get("specialization") if course == mine.get("course") else known.get("specialization")
    )
    chosen = st.selectbox(
        "Specialization",
        special,
        index=_place(special, usual_special or mine.get("specialization")) or 0,
        key=f"specialization_{packs.pack_of(field)}_{known.get('specialization', '')}",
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
        )

    def answers() -> dict[str, Any]:
        specialization = None if chosen == NONE_CHOSEN else chosen
        return profile.studies(course, field, specialization, int(years), finish)

    if course and finish:
        values = {"degree_level": known["level"], "course_years": years, "graduation_year": finish}
        with st.container(key="said_back"):
            st.markdown(profile.stage_words(values, today))
    return answers


def keep_degree(before: dict[str, Any], values: dict[str, Any]) -> None:
    """My details for forms follow the degree and year chosen here, whenever those change."""
    if any(before.get(key) != values[key] for key in ("degree", "graduation_year")):
        now = {"degree": values["degree"], "graduation": str(values["graduation_year"])}
        forms.save_details(forms.details() | now)


def education(mine: dict[str, str]) -> Callable[[], None]:
    """College, marks and school, all optional. Returns what checks and saves them."""
    fields, values = forms.EDUCATION_FIELDS, {}

    def ask(place: Any, key: str, label: str, example: str = "") -> None:
        values[key] = place.text_input(
            label, mine.get(key, ""), placeholder=example or None, key=f"education_{key}", max_chars=120
        )

    ask(st, "university", fields["university"])
    left, right = st.columns([3, 2])
    ask(left, "degree", fields["degree"])
    ask(right, "graduation", fields["graduation"])
    ask(st.columns([2, 3])[0], "cgpa", fields["cgpa"], "8.4 or 84%")
    for key, title in (("class12", "Class 12 or diploma"), ("class10", "Class 10")):
        with st.container(key=f"school_{key}"):
            st.markdown(f"**{title}**")
            school, marks, year = st.columns([3, 1.3, 1])
            ask(school, f"{key}_school", "School or college" if key == "class12" else "School")
            ask(marks, f"{key}_marks", "Marks", "8.4 or 84%")
            ask(year, f"{key}_year", "Year")
    ask(st, "other_degree", fields["other_degree"], "Degree, college, year")
    return lambda: forms.save_education(values, clock.today_local())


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
    """My own key for Adzuna, which knows many employers in India without a public job board."""
    if config.secret("ADZUNA_APP_ID") and config.secret("ADZUNA_APP_KEY"):
        st.markdown("Adzuna is **on**. Its jobs come with the next collection.")
        if st.button("Remove the Adzuna key"):
            config.save_secret("ADZUNA_APP_ID", None)
            config.save_secret("ADZUNA_APP_KEY", None)
            st.rerun()
        return
    st.markdown("Many employers in India have no public job board. Adzuna lists a part of their jobs.")
    with st.form("adzuna_key", border=False, clear_on_submit=True):
        left, right = st.columns(2)
        app_id = left.text_input("Application ID", type="password")
        app_key = right.text_input("Application key", type="password")
        pressed = st.form_submit_button("Test the key and switch Adzuna on")
    st.caption(
        "Optional. You get both by registering at [developer.adzuna.com](https://developer.adzuna.com/signup). Adzuna's "
        "[terms](https://developer.adzuna.com/docs/terms_of_service) promise a free key for trying it out, but you may "
        "be asked to choose a paid plan, which renews every month. Career Buddy works without it, so do not pay just "
        "for this. The key is saved in the file `.env` on this computer."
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


def job_alerts() -> None:
    """My mailbox, for the alerts of sites that a program may not read itself."""
    if mailbox.is_on():
        st.markdown("Your mailbox is **connected**. New job alerts come with the next collection.")
        if st.button("Disconnect the mailbox"):
            config.save_secret("MAIL_ADDRESS", None)
            config.save_secret("MAIL_PASSWORD", None)
            st.rerun()
        return
    st.markdown(
        "Most internships in India are on sites that Career Buddy may not read. They can write to you instead.\n\n"
        "1. Switch on daily job alerts at [Internshala](https://internshala.com), [Unstop](https://unstop.com), "
        "[LinkedIn](https://www.linkedin.com/help/linkedin/answer/a511279), "
        "[Naukri](https://www.naukri.com/alert/custom) and [Indeed](https://in.indeed.com).\n"
        "2. Make an app password for the mailbox they write to. For Gmail that is at "
        "[myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords), after switching on 2-Step "
        "Verification.\n"
        "3. Fill in both here."
    )
    with st.form("mailbox", border=False, clear_on_submit=True):
        left, right = st.columns(2)
        address = left.text_input("Email address")
        password = right.text_input("App password, not your normal one", type="password")
        typed = st.text_input("Mail server (IMAP), only if your provider is not Gmail, Yahoo, iCloud or Zoho")
        pressed = st.form_submit_button("Test and connect the mailbox")
    st.caption(
        "Optional. The mailbox is opened read-only. Only mails from job sites are read, and nothing in it is changed. "
        "A mailbox made just for job alerts is the safest choice, because an app password opens all of its mail. "
        "Both are saved in the file `.env` on this computer. New: no real alert was available to test with."
    )
    if not pressed:
        return
    # Google shows an app password in four groups; the spaces are not part of it.
    address, password = address.strip(), "".join(password.split())
    if not address or not password:
        st.error("Fill in both the address and the app password.")
        return

    def add() -> None:
        server = mailbox.server_for(address, typed)
        try:
            mailbox.check(address, password, server)
        except mailbox.MailboxError as problem:
            raise ValueError(str(problem)) from None
        config.save_secret("MAIL_ADDRESS", address)
        config.save_secret("MAIL_PASSWORD", password)
        config.choose_setting("mailbox", server=server)

    with st.spinner("Signing in to the mailbox"):
        works = ui.save(add, "The mailbox is connected.")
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
    if llm["provider"] == "claude_cli":
        st.caption(f"{questions}. They count towards the limits of your Claude plan.")
        return
    if month.calls:
        questions += f", {month.tokens_in:,} tokens read and {month.tokens_out:,} written"
    if llm["provider"] != CLAUDE:
        st.caption(f"{questions}. Counted on this computer. Your account there shows what you really pay.")
        return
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


def _off() -> None:
    config.save_secret("ANTHROPIC_API_KEY", None)
    config.save_secret(providers.SECRET, None)
    config.choose_setting("llm", provider="none", model=CLAUDE_MODEL, url=None)


def ai_help() -> None:
    """My own key for an AI service: add it, see what it used, or take it away again. It is never shown."""
    llm = config.settings()["llm"]
    kind = llm["provider"]
    secret = "ANTHROPIC_API_KEY" if kind == "anthropic_api" else providers.SECRET
    needs_key = kind not in ("none", "claude_cli", providers.OTHER)
    if kind != "none" and (not needs_key or config.secret(secret)):
        name = service_name(kind)
        if kind == "claude_cli":
            how = "through the `claude` program on this computer"
        elif kind == providers.OTHER:
            how = f"at {ui.esc(llm.get('url') or '')}"
        else:
            how = f"with your own key for {'Anthropic' if kind == 'anthropic_api' else name}"
        st.markdown(f"AI help is **on**, {how}. Model: {ui.esc(llm['model'])}.")
        _used(llm)
        _limit(llm)
        if kind != "claude_cli" and st.button("Switch off and remove the key"):
            _off()
            st.rerun()
        return
    if NEW_AI in st.session_state:
        _choose_model(*st.session_state[NEW_AI])
        return
    names = {CLAUDE: "Anthropic (Claude)"} | {
        key: service.name for key, service in providers.SERVICES.items()
    }
    chosen = st.selectbox("AI service", list(names), format_func=names.get, key="ai_service")
    if chosen == CLAUDE:
        _claude_key(llm)
    else:
        _other_key(providers.SERVICES[chosen])
    st.caption(
        f"At most {llm['daily_call_cap']} questions a day are asked, which you can change. The key is saved in the "
        "file `.env` on this computer."
    )


def _claude_key(llm: dict[str, Any]) -> None:
    with st.form("claude_key", border=False, clear_on_submit=True):
        key = st.text_input("Anthropic API key", type="password", placeholder="sk-ant-...")
        pressed = st.form_submit_button("Test the key and switch Claude on")
    st.caption(
        "You make a key at [platform.claude.com](https://platform.claude.com/settings/keys) and pay Anthropic for "
        "what is used. The test is free."
    )
    if not pressed:
        return
    key = key.strip()
    if not key.startswith("sk-ant-"):
        st.error("That does not look like an Anthropic key. It starts with sk-ant-.")
        return

    def add() -> None:
        llm_usage.check_key(key, CLAUDE_MODEL)
        config.save_secret("ANTHROPIC_API_KEY", key)
        config.choose_setting("llm", provider=CLAUDE, model=CLAUDE_MODEL)

    with st.spinner("Asking Anthropic whether the key works"):
        works = ui.save(add, "The key works. AI help is on.")
    if works:
        st.rerun()


def _other_key(service: providers.Service) -> None:
    """First the key. Its test also tells which models can be chosen next."""
    other = service.id == providers.OTHER
    with st.form(f"key_{service.id}", border=False, clear_on_submit=not other):
        url = st.text_input("Address", placeholder="https://api.example.org/v1") if other else service.url
        key = st.text_input(f"{'API' if other else service.name + ' API'} key", type="password").strip()
        pressed = st.form_submit_button("Test the key")
    where = (
        f"Make a key on the [key page of {service.name}]({service.keys_page}). " if service.keys_page else ""
    )
    st.caption(f"{where}{service.note}{'' if other else ' What it costs is between you and them.'}")
    if not pressed:
        return
    if not key and not other:
        st.error("Fill in the key.")
        return

    def test() -> None:
        checked = providers.address(url)
        st.session_state[NEW_AI] = (service.id, checked, key, providers.models(service, checked, key))

    with st.spinner("Asking whether the key works"):
        works = ui.save(test, "The key works. Now choose a model.")
    if works:
        st.rerun()


def _choose_model(kind: str, url: str, key: str, models: list[str]) -> None:
    """The key waits in the memory of this window until one model has answered a small question."""
    service = providers.SERVICES[kind]
    st.markdown(f"**{service.name}** accepted the key. Which model should answer?" if key else "Which model?")
    model = st.selectbox(
        "Model",
        models,
        index=_place(models, service.suggested),
        placeholder="Choose or type to search",
        help="A small, cheap model is enough. The questions are short.",
    )
    st.caption(
        "The test asks one tiny made-up question, which counts as normal use of your account."
        + (f" {service.suggested} is a small, low-cost model." if service.suggested in models else "")
    )

    def add() -> None:
        try_model(kind, url, key, model)
        config.save_secret(providers.SECRET, key or None)
        config.choose_setting("llm", provider=kind, model=model, url=url)

    with st.container(horizontal=True):
        pressed = st.button("Test the model and switch AI help on", type="primary", disabled=model is None)
        if st.button("Use another key"):
            del st.session_state[NEW_AI]
            st.rerun()
    if pressed:
        with st.spinner("Asking a small question"):
            works = ui.save(add, "The model works. AI help is on.")
        if works:
            del st.session_state[NEW_AI]
            st.rerun()
