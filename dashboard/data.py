"""Everything the pages read, and the one place where public mode is enforced.

Normally each query opens the DuckDB cache read-only and closes it again, because Windows locks
open files. With `PUBLIC_MODE=1` the pages instead read an in-memory copy from which private rows,
descriptions, everything derived from my profile, my applications and run errors have been removed.
A page cannot show what the copy does not hold. Nothing private is read from files either: see
`profile`, `digest_text` and `evaluations`.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import duckdb
import streamlit as st

from career_buddy import background, clock, config, dedupe, doctor, geo, manual
from career_buddy.apply import forms, package
from career_buddy.coach import advice as advice_rules
from career_buddy.coach import applications, gaps, match, recommend
from career_buddy.companies import headcount, labels
from career_buddy.me import github, pdf, resume, skillset, tailor, vault, wording
from career_buddy.radar import forecast
from career_buddy.radar import trends as radar
from career_buddy.reports import common
from career_buddy.sources import adzuna, email_alerts, himalayas, hn_jobs, student_list
from career_buddy.storage import rebuild
from career_buddy.storage.store import Store

PRIVATE_SOURCES = match.PRIVATE_SOURCES
PRIVATE_RUNS = (
    adzuna.SOURCE, adzuna.CALL_COUNTER, email_alerts.FEED, himalayas.SOURCE, hn_jobs.SOURCE, *student_list.LISTS,
)  # fmt: skip
_LOCK = threading.RLock()


@dataclass(frozen=True)
class Stamp:
    """What a cached answer depends on. A new database file, a changed profile or a new day changes it."""

    path: str
    mtime_ns: int
    public: bool
    today: date
    profile_ns: int = 0


# --- The database --------------------------------------------------------------------------------


def ensure_current(patient: bool = False) -> str | None:
    """Bring the database up to date, one browser session at a time. Returns a warning if it could not.

    `patient`: while work in the background still adds data, show the last database instead of building
    a new one for every click. That work ends with a rebuild of its own.
    """
    if patient and config.db_path().exists() and background.is_running():
        return None
    with _LOCK:
        return rebuild.ensure_current()


def stamp() -> Stamp:
    path, public = config.db_path(), config.is_public_mode()
    mine = 0 if public else (config.home() / "config" / "profile.yaml").stat().st_mtime_ns
    return Stamp(str(path), path.stat().st_mtime_ns, public, clock.today_local(), mine)


def _private_sources(connection: duckdb.DuckDBPyConnection) -> list[str]:
    """The known private sources and any other source that has a row marked `private_only`."""
    marked = connection.execute("SELECT DISTINCT source FROM jobs WHERE private_only").fetchall()
    return sorted({*PRIVATE_SOURCES, *(source for (source,) in marked)})


def _remove_private(connection: duckdb.DuckDBPyConnection) -> None:
    """Delete or blank every private thing in an in-memory copy of the database."""
    sources = _private_sources(connection)
    connection.execute("DELETE FROM jobs WHERE list_contains(?, source) OR private_only", [sources])
    connection.execute("DELETE FROM job_labels WHERE job_id NOT IN (SELECT job_id FROM jobs)")
    # A public posting hidden as the copy of a private one must show again, so match them afresh.
    duplicates = dedupe.find_duplicates(connection)
    connection.execute("DELETE FROM job_duplicates")
    for row in duplicates:
        connection.execute(
            "INSERT INTO job_duplicates VALUES (?, ?, ?)",
            [row["job_id"], row["duplicate_of"], row["similarity"]],
        )
    connection.execute("UPDATE jobs SET description = ''")
    # These are judgements about me (year of study, cities) or quotes from the description.
    connection.execute(
        "UPDATE job_labels SET eligibility = NULL, missing_one = NULL, reasons = [], "
        "location_fit = NULL, visa_text = NULL"
    )
    # Snapshot rows list posting ids, and an id can name the company.
    connection.execute("DELETE FROM job_snapshots WHERE list_contains(?, source)", [sources])
    connection.execute("DELETE FROM application_log")
    connection.execute("DELETE FROM digest_log")
    connection.execute("DELETE FROM runs WHERE list_contains(?, source)", [[*PRIVATE_RUNS, *sources]])
    connection.execute("UPDATE runs SET error = NULL")


@st.cache_resource(max_entries=1, show_spinner="Preparing the public view")
def _public_copy(path: str, mtime_ns: int) -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect(":memory:")
    quoted = path.replace("'", "''")
    connection.execute(f"ATTACH '{quoted}' AS source (READ_ONLY)")
    connection.execute("COPY FROM DATABASE source TO memory")
    connection.execute("DETACH source")
    _remove_private(connection)
    return connection


@contextmanager
def db(key: Stamp) -> Iterator[duckdb.DuckDBPyConnection]:
    """A connection for a few quick queries: the file read-only, or the filtered public copy."""
    with _LOCK:
        if key.public:
            connection = _public_copy(key.path, key.mtime_ns).cursor()
        else:
            connection = duckdb.connect(key.path, read_only=True)
        try:
            yield connection
        finally:
            connection.close()


# --- Private files -------------------------------------------------------------------------------


def profile() -> dict[str, Any] | None:
    """My profile, or None in public mode. Pages must not call `config.profile` themselves."""
    return None if config.is_public_mode() else config.profile()


def digest_text(key: Stamp) -> tuple[date, str] | None:
    """The newest daily digest. It contains reasons drawn from my profile, so never in public mode."""
    if key.public:
        return None
    files = sorted((config.reports_dir() / "daily").glob("????-??-??.md"))
    if not files:
        return None
    return date.fromisoformat(files[-1].stem), files[-1].read_text(encoding="utf-8")


def backtest() -> dict[str, Any] | None:
    """The radar's saved backtest: counts and scores only, safe to publish."""
    path = config.data_dir() / "evaluations" / "backtest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def growth_forecast() -> dict[str, Any] | None:
    """The trained model's saved test. Built only from Hacker News and Indeed, so safe to publish."""
    return forecast.load(config.data_dir())


def evaluations(key: Stamp) -> dict[str, dict[str, Any]]:
    """Plain numbers from the other saved accuracy checks. Their files can quote private postings."""
    if key.public:
        return {}
    found = {}
    for path in sorted((config.data_dir() / "evaluations").glob("*.json")):
        content = json.loads(path.read_text(encoding="utf-8"))
        if path.stem not in ("backtest", "forecast") and isinstance(content, dict):
            found[path.stem] = {k: v for k, v in content.items() if isinstance(v, str | int | float)}
    return found


# --- Jobs ----------------------------------------------------------------------------------------


@st.cache_resource(max_entries=2, show_spinner="Reading postings")
def jobs(key: Stamp) -> list[dict[str, Any]]:
    """Open tech postings without their descriptions, and all I added myself. Treat the list as read-only."""
    with db(key) as connection:
        return common.rows(
            connection,
            "SELECT * EXCLUDE (description) FROM open_jobs "
            "WHERE role IS NOT NULL AND (role <> 'not_tech' OR source = 'manual') ORDER BY job_id",
        )


@st.cache_resource(max_entries=2, show_spinner="Scoring postings")
def scored(key: Stamp) -> list[match.ScoredJob]:
    """Every open tech posting scored against my profile, best first. Empty in public mode."""
    if key.public:
        return []
    with db(key) as connection:
        return match.score_jobs(jobs(key), connection, key.today)


@st.cache_data(max_entries=2, show_spinner=False)
def skill_distances(key: Stamp) -> dict[str, float]:
    """0 for a skill I know, 0.5 for one I am learning. Empty in public mode."""
    return {} if key.public else match.skill_distances(config.profile())


def ranked(key: Stamp, eligibility: str = "eligible_now") -> list[match.ScoredJob]:
    """The same list `coach.match.rank` gives: one eligibility class, deadline not passed."""
    return [
        item
        for item in scored(key)
        if item.job.get("eligibility") == eligibility and not match.deadline_passed(item.job, key.today)
    ]


def description(key: Stamp, job_id: str) -> str:
    """The full text of one posting; always empty in public mode."""
    with db(key) as connection:
        found = connection.execute("SELECT description FROM jobs WHERE job_id = ?", [job_id]).fetchone()
    return found[0] or "" if found else ""


def ids_mentioning(key: Stamp, words: str) -> set[str]:
    with db(key) as connection:
        found = connection.execute(
            "SELECT job_id FROM open_jobs WHERE contains(lower(description), ?)", [words.lower()]
        ).fetchall()
    return {job_id for (job_id,) in found}


@dataclass(frozen=True)
class JobFilter:
    """What the Jobs page asks for. An empty choice means "any"."""

    eligibility: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    companies: tuple[str, ...] = ()
    place: str = ""  # "", "Remote", "India" or an Indian city
    text: str = ""


def in_place(job: dict, place: str) -> bool:
    if not place:
        return True
    if place == "Remote":
        return bool(job.get("remote"))
    city = geo.india_city(job.get("location"))
    if place == "India":
        return job.get("country") == "IN" or city is not None
    return city == place


def filter_jobs(found: list[dict], wanted: JobFilter, mentioning: set[str] | None = None) -> list[dict]:
    """Apply every filter except eligibility, which the page splits into its two tabs."""
    words = wanted.text.strip().lower()
    mentioning = mentioning or set()
    kept = []
    for job in found:
        if wanted.roles and job["role"] not in wanted.roles:
            continue
        if wanted.companies and job["company_name"] not in wanted.companies:
            continue
        if wanted.skills and not set(wanted.skills) & set(match.wanted_skills(job)):
            continue
        if not in_place(job, wanted.place):
            continue
        heading = f"{job['title']} {job['company_name']} {job.get('location') or ''}".lower()
        if words and words not in heading and job["job_id"] not in mentioning:
            continue
        kept.append(job)
    return kept


def posted_or_seen(job: dict) -> datetime:
    return job.get("posted_at") or job["first_seen"]


# --- Overview ------------------------------------------------------------------------------------


@st.cache_data(max_entries=2, show_spinner=False)
def overview(key: Stamp) -> dict[str, Any]:
    with db(key) as connection:
        one = lambda sql: connection.execute(sql).fetchone()[0]  # noqa: E731
        return {
            "open": one("SELECT count(*) FROM open_jobs"),
            "unclassified": one("SELECT count(*) FROM open_jobs WHERE role IS NULL"),
            "boards": one(
                "SELECT count(DISTINCT s.company_id) FROM job_snapshots s "
                "JOIN companies c ON c.id = s.company_id WHERE s.fetch_ok AND c.coverage = 'board'"
            ),
            "collected": common.data_as_of(connection),
            "problems": common.data_problems(connection, key.today),
        }


@st.cache_data(max_entries=2, show_spinner=False)
def recent_news(key: Stamp, days: int = 1, limit: int = 6) -> tuple[int, list[dict]]:
    with db(key) as connection:
        found = common.events_between(connection, key.today - timedelta(days=days), key.today)
    return len(found), found[:limit]


# --- Companies and events ------------------------------------------------------------------------


@st.cache_resource(max_entries=2, show_spinner="Reading company evidence")
def company_labels(key: Stamp) -> list[labels.CompanyLabel]:
    with db(key) as connection:
        return labels.all_labels(connection, key.today)


@st.cache_data(max_entries=2, show_spinner=False)
def headcounts(key: Stamp) -> dict[str, Any]:
    """`latest`: each company's newest quarter with a URL per number. `rows`: every stored figure."""
    with db(key) as connection:
        rows = common.rows(
            connection,
            "SELECT h.*, c.name FROM headcount h JOIN companies c ON c.id = h.company_id "
            "ORDER BY c.name, h.period_end, h.source_url",
        )
        return {"latest": headcount.latest(connection), "rows": rows}


@st.cache_data(max_entries=2, show_spinner=False)
def openings_history(key: Stamp) -> list[dict[str, Any]]:
    with db(key) as connection:
        return common.rows(connection, "SELECT * FROM daily_openings ORDER BY company_id, date")


@st.cache_data(max_entries=2, show_spinner=False)
def events(key: Stamp) -> list[dict[str, Any]]:
    with db(key) as connection:
        return common.rows(
            connection,
            "SELECT e.*, c.id IS NOT NULL AS watched FROM company_events e "
            "LEFT JOIN companies c ON c.id = e.company_id ORDER BY e.date DESC, e.event_id",
        )


# --- Radar ---------------------------------------------------------------------------------------


@st.cache_resource(max_entries=4, show_spinner="Comparing periods")
def hackernews_trends(key: Stamp, entity_type: str) -> list[radar.Trend]:
    with db(key) as connection:
        return radar.hackernews_trends(connection, radar.last_complete_month(key.today), entity_type)


@st.cache_data(max_entries=4, show_spinner=False)
def monthly_share(key: Stamp, entity_type: str, entity: str) -> list[tuple[date, int, int]]:
    """(month, posts mentioning it, all posts) for every Hacker News month up to the last complete one."""
    with db(key) as connection:
        rows = radar.mention_rows(connection, radar.HACKERNEWS, entity_type)
    last = radar.last_complete_month(key.today)
    data = radar.Monthly(rows)
    return [(m, data.count(entity, [m]), data.totals[m]) for m in sorted(data.totals) if m <= last]


@st.cache_resource(max_entries=4, show_spinner=False)
def board_radar(key: Stamp, entity_type: str) -> radar.BoardRadar:
    with db(key) as connection:
        return radar.board_trends(connection, key.today, entity_type)


@st.cache_resource(max_entries=2, show_spinner=False)
def openness(key: Stamp) -> list[radar.Openness]:
    """Empty in public mode: who counts as a fresher here depends on my profile."""
    if key.public:
        return []
    with db(key) as connection:
        return radar.fresher_openness(connection)


@st.cache_resource(max_entries=2, show_spinner=False)
def market_series(key: Stamp) -> list[radar.SeriesSummary]:
    with db(key) as connection:
        return radar.market_series_summary(connection)


@st.cache_data(max_entries=8, show_spinner=False)
def series_points(key: Stamp, source: str, country: str, series: str) -> list[tuple[date, float]]:
    with db(key) as connection:
        return connection.execute(
            "SELECT date, value FROM market_series WHERE source = ? AND country = ? AND series = ? "
            "ORDER BY date",
            [source, country, series],
        ).fetchall()


@st.cache_data(max_entries=2, show_spinner=False)
def predictions(key: Stamp) -> list[dict[str, Any]]:
    with db(key) as connection:
        return common.rows(connection, "SELECT * FROM predictions ORDER BY resolves_on, id")


# --- Coach and applications (private) ------------------------------------------------------------


@st.cache_resource(max_entries=2, show_spinner="Comparing postings with my skills")
def coaching(key: Stamp) -> dict[str, Any]:
    """Gaps, this week's skill and three jobs. Never called in public mode."""
    _refuse_public(key.public)
    mine = config.profile()
    with db(key) as connection:
        found = gaps.skill_gaps(connection, mine, hackernews_trends(key, "skill"))
        considered = len(gaps.gap_postings(connection, mine))
        tracked = applications.list_applications(connection)
    can_apply = ranked(key)
    return {
        "gaps": found,
        "postings": considered,
        "plan": recommend.weekly_skill(found, mine),
        "jobs": recommend.three_jobs(can_apply, tracked),
        "can_apply": len(can_apply),
    }


def tracked_applications(key: Stamp) -> tuple[list[dict], list[dict]]:
    """(all applications, follow-ups that are due). Both empty in public mode."""
    if key.public:
        return [], []
    with db(key) as connection:
        return applications.list_applications(connection), applications.due_follow_ups(connection, key.today)


@st.cache_data(max_entries=2, show_spinner=False)
def tracked_status(key: Stamp) -> dict[str, str]:
    """Posting id -> where I am with it, for the postings I track. Empty in public mode."""
    return {row["job_id"]: row["status"] for row in tracked_applications(key)[0] if row["job_id"]}


def _refuse_public(public: bool) -> None:
    if public:
        raise PermissionError("this is private and is not available in public mode")


def add_application(**fields: Any) -> str:
    """Record a new application through the tracker, then refresh the database."""
    _refuse_public(config.is_public_mode())
    app_id = applications.add(Store(), today=clock.today_local(), **fields)
    ensure_current()
    return app_id


def track_job(job_id: str) -> str:
    """Save a stored posting to my applications. Company, title and link come from the posting."""
    return add_application(
        job_id=job_id, company=None, title=None, url=None, status="saved", notes=None, follow_up_on=None
    )


def add_job(**fields: str) -> str:
    """Store a post I pasted, judged and scored like any other. Returns its id."""
    _refuse_public(config.is_public_mode())
    job_id = manual.add(Store(), **fields)
    ensure_current()
    return job_id


def remove_job(job_id: str) -> None:
    _refuse_public(config.is_public_mode())
    manual.remove(Store(), job_id)
    ensure_current()


def advice(key: Stamp, item: match.ScoredJob) -> list[advice_rules.Step]:
    """What to do before applying to this job."""
    _refuse_public(key.public)
    mine = me()
    return advice_rules.steps(item.job, mine.resume, mine.skills, skill_distances(key), key.today)


def update_application(app_id: str, **changes: Any) -> None:
    _refuse_public(config.is_public_mode())
    applications.update(Store(), app_id, today=clock.today_local(), **changes)
    ensure_current()


# --- My resume and skills (private) --------------------------------------------------------------

RESUME, GITHUB, BASELINE = "resume.md", "github.json", "profile_before.json"


@dataclass(frozen=True)
class Me:
    """Everything known about me, read fresh from the private folder."""

    resume: resume.Resume | None
    github: dict[str, Any] | None
    skills: list[skillset.Skill]
    details: dict[str, str]

    @property
    def levels(self) -> dict[str, str]:
        return {skill.id: skill.level for skill in self.skills}


def me() -> Me:
    text, code = vault.read_text(RESUME), vault.read_json(GITHUB)
    read = resume.from_markdown(text) if text else None
    return Me(read, code, _evaluate(read, code), forms.details())


def _evaluate(read: resume.Resume | None, code: dict | None) -> list[skillset.Skill]:
    # The skills I had written down myself, before any resume. Kept apart, because the profile is
    # rewritten below and must not become evidence for itself.
    before = vault.read_json(BASELINE) or config.profile()
    return skillset.evaluate(read, code, before, skillset.choices())


def _use_new_evidence() -> None:
    """Judge my skills again and let every page use the result."""
    if vault.read_json(BASELINE) is None:
        mine = config.profile()
        vault.write_json(BASELINE, {key: mine.get(key) for key in ("skills_known", "skills_learning")})
    skillset.save_to_profile(me().skills)


def upload_resume(name: str, content: bytes) -> resume.Resume:
    """Read a resume file, keep the original, and fill in contact details I have not typed yet."""
    read = resume.read_file(name, content)
    vault.write_bytes(f"original.{name.rsplit('.', 1)[-1].lower()}", content)
    vault.write_json("resume_file.json", {"name": name, "read_at": clock.utcnow().isoformat()})
    save_resume(resume.to_markdown(read))
    return read


def save_resume(text: str) -> None:
    read = resume.from_markdown(text)
    if not read.name or not read.sections:
        raise ValueError("The text needs your name after '# ' and at least one section after '## '.")
    vault.write_text(RESUME, resume.to_markdown(read))
    name = read.name.title() if read.name.isupper() else read.name
    found = {"name": name, **resume.contact(read), **resume.studies(read)}
    if city := next((city for part in read.contacts if (city := geo.india_city(part))), None):
        found["city"] = city
    found["country"] = "India" if config.profile().get("country") == "IN" else ""
    forms.save_details(found | forms.details())
    _use_new_evidence()


def resume_file() -> dict[str, str] | None:
    return vault.read_json("resume_file.json")


def read_github(user: str, progress: Any) -> dict[str, Any]:
    found = github.read(user, progress=progress)
    vault.write_json(GITHUB, found)
    address = f"https://github.com/{found['user']}"
    forms.save_details({"github": address} | forms.details())
    _use_new_evidence()
    return found


def set_level(skill: str, level: str) -> None:
    skillset.choose(skill, level)
    _use_new_evidence()


def use_field() -> None:
    """After a change of field: read my resume again with the skills of the new one."""
    if vault.read_text(RESUME) or vault.read_json(GITHUB):
        _use_new_evidence()


def choose_skills(have: list[str], learning: list[str]) -> None:
    """Keep the two lists exactly as I left them. Where the evidence already says so, nothing is stored."""
    if both := set(have) & set(learning):
        names = ", ".join(sorted(match.skill_name(skill) for skill in both))
        raise ValueError(f"Choose one of the two lists for: {names}.")
    wanted = dict.fromkeys(learning, skillset.LEARNING) | dict.fromkeys(have, skillset.HAVE)
    now = me().levels
    for skill in {**now, **wanted}:
        level = wanted.get(skill, skillset.NOT_MINE)
        if now.get(skill) != level:
            skillset.choose(skill, level)
    _use_new_evidence()


@st.cache_data(max_entries=2, show_spinner=False)
def standing(key: Stamp, levels: dict[str, str]) -> list[skillset.Standing]:
    return skillset.standing(jobs(key), config.profile().get("preferred_roles") or [], levels)


# --- Preparing and sending one application (private) -----------------------------------------------


@dataclass(frozen=True)
class Draft:
    """A resume fitted to one job, printed."""

    markdown: str
    printed: pdf.Printed
    changes: tuple[str, ...]
    shown: tuple[str, ...]
    unshown: tuple[str, ...]
    missing: tuple[str, ...]


def job(key: Stamp, job_id: str) -> match.ScoredJob | None:
    _refuse_public(key.public)
    return next((item for item in scored(key) if item.job["job_id"] == job_id), None)


@st.cache_data(max_entries=40, show_spinner="Printing your resume")
def print_resume(versions: tuple[str, ...]) -> pdf.Printed:
    """The first of these texts that fits one page, as a PDF and a picture."""
    return pdf.print_first_that_fits([resume.from_markdown(text) for text in versions])


def draft(key: Stamp, job_id: str, mine: Me, edited: str | None = None) -> Draft:
    """My resume for one job: fitted by the rules, or exactly as I edited it."""
    wanted, posting = job(key, job_id).job, description(key, job_id)
    if edited:
        shown, unshown, missing = tailor.coverage(resume.from_markdown(edited), wanted, mine.skills)
        return Draft(
            edited, print_resume((edited,)), ("You edited this version yourself.",), shown, unshown, missing
        )
    versions: dict[str, tailor.Tailored] = {}
    for budget in tailor.BUDGETS:
        made = tailor.tailor(
            mine.resume,
            wanted,
            posting,
            mine.skills,
            (mine.github or {}).get("repos", []),
            config.profile(),
            budget,
        )
        versions.setdefault(resume.to_markdown(made.resume), made)
    printed = print_resume(tuple(versions))
    markdown = list(versions)[printed.version]
    made = versions[markdown]
    return Draft(markdown, printed, made.changes, made.shown, made.unshown, made.missing)


@st.cache_data(max_entries=20, show_spinner=False)
def coverage(key: Stamp, resume_text: str, job_id: str, levels: dict[str, str]) -> tuple[int, int]:
    """(skills my resume can show, skills the post asks for), without printing anything."""
    wanted = match.wanted_skills(job(key, job_id).job)
    on_paper = set(
        skillset.skill_dictionary.find_skills(tailor.resume_text(resume.from_markdown(resume_text)))
    )
    return sum(s in on_paper or levels.get(s) == skillset.HAVE for s in wanted), len(wanted)


@st.cache_data(max_entries=20, ttl=3600, show_spinner="Reading the questions on the form")
def questions(job_id: str, url: str, source: str, feed: str, number: str) -> list[forms.Question] | None:
    """The form's own questions where they are published, else None."""
    place = forms.destination({"url": url, "source": source, "feed_id": feed, "source_job_id": number})
    return forms.greenhouse_questions(place) if place.system == "greenhouse" else None


def better_wording(key: Stamp, job_id: str, markdown: str) -> wording.Result | str:
    """Ask the AI about my bullets for this job, or say why there is no answer. Only for the button."""
    _refuse_public(key.public)
    llm = wording.helper()
    if llm is None:
        return "AI help is switched off."
    title = job(key, job_id).job["title"]
    result = wording.improve(resume.from_markdown(markdown), title, description(key, job_id), llm)
    return result or llm.problem or "There was no answer."


def approve_and_start(
    wanted: dict, made: Draft, asked: list[forms.Question], answers: dict[str, str], keep: bool
) -> None:
    """My approval: from here the helper opens the browser and works on this one application."""
    _refuse_public(config.is_public_mode())
    package.approve(wanted, made.printed.pdf, made.markdown, asked, answers, forms.details().get("name", ""))
    if keep:
        for question in asked:
            if not forms.known_answer(question, forms.details(), {}):
                forms.remember(question, answers.get(question.key, ""))
    package.start(wanted["job_id"])


def mark_applied(wanted: dict) -> None:
    """I pressed send myself on a site that the helper could not confirm."""
    status = next((r for r in applications.latest(Store()) if r["job_id"] == wanted["job_id"]), None)
    if status:
        update_application(status["app_id"], status="applied")
    else:
        add_application(
            job_id=wanted["job_id"],
            company=None,
            title=None,
            url=None,
            status="applied",
            notes=None,
            follow_up_on=None,
        )
    package.report(wanted["job_id"], "sent", "You sent this application yourself.")


# --- Data health ---------------------------------------------------------------------------------


class _RunLog:
    """Lets `doctor.check` read the runs we already filtered instead of the files."""

    def __init__(self, runs: list[dict]):
        self.runs = runs

    def read(self, table: str) -> list[dict]:
        return self.runs


@st.cache_data(max_entries=2, show_spinner=False)
def health(key: Stamp) -> dict[str, Any]:
    with db(key) as connection:
        runs = common.rows(connection, "SELECT * FROM runs ORDER BY started_at, run_id")
        counts = rebuild.table_counts(connection)
    latest = {run["source"]: run for run in runs}
    return {
        "findings": doctor.check(_RunLog(runs)),
        "latest": [latest[source] for source in sorted(latest)],
        "counts": counts,
    }
