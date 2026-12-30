"""Load every page without a browser, and look for private data in the public view.

Used by the tests and by `scripts/verify.py`. It runs the real app through Streamlit's test runner
against whatever project folder `config.home()` points at.
"""

from __future__ import annotations

import html
import json
import os
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from streamlit.testing.v1 import AppTest

from career_buddy import config
from career_buddy.apply import forms
from career_buddy.me import vault
from career_buddy.storage import rebuild
from dashboard import data, ui

APP = str(Path(__file__).with_name("app.py"))
TIMEOUT = 180
SAMPLED_DESCRIPTIONS = 500
SAMPLED_REASONS = 2000
OPENED_JOBS = 15  # the Jobs page shows the details of one posting at a time, so the scan opens these in turn


@contextmanager
def public_mode(public: bool) -> Iterator[None]:
    before = os.environ.get("PUBLIC_MODE")
    os.environ["PUBLIC_MODE"] = "1" if public else "0"
    try:
        yield
    finally:
        if before is None:
            del os.environ["PUBLIC_MODE"]
        else:
            os.environ["PUBLIC_MODE"] = before


def open_page(path: str, timeout: float = TIMEOUT) -> AppTest:
    """Run the app on one page. The caller sets the mode with `public_mode`."""
    app = AppTest.from_file(APP, default_timeout=timeout)
    app.run()
    if path != ui.PAGES[0][0]:
        app.switch_page(path).run()
    return app


def _error(app: AppTest) -> str | None:
    if not app.exception:
        return None
    return "; ".join(f"{e.proto.type}: {e.message}" for e in app.exception)


def load_every_page(public: bool = False, timeout: float = TIMEOUT) -> dict[str, str | None]:
    """Page title -> None when it loaded, else what went wrong."""
    found: dict[str, str | None] = {}
    with public_mode(public):
        for path, title, _, _ in ui.PAGES:
            try:
                found[title] = _error(open_page(path, timeout))
            except Exception as exc:  # a timeout or a crash of the runner is also a failed page
                found[title] = f"{type(exc).__name__}: {exc}"
    return found


# --- Looking for leaks ---------------------------------------------------------------------------


def _strings(value: Any) -> Iterator[str]:
    """Every piece of text inside a protobuf message, a chart's JSON or a plain container."""
    if isinstance(value, str):
        if value.startswith("{"):
            try:
                yield from _strings(json.loads(value))
                return
            except ValueError:
                pass
        yield value
    elif isinstance(value, bytes):
        yield value.decode("utf-8", errors="ignore")
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif hasattr(value, "ListFields"):
        for _, item in value.ListFields():
            yield from _strings(item)
    elif isinstance(value, Iterable):
        for item in value:
            yield from _strings(item)


def _nodes(node: Any) -> Iterator[Any]:
    yield node
    for child in getattr(node, "children", {}).values():
        yield from _nodes(child)


def normalise(text: str) -> str:
    """Undo Markdown and HTML escaping, so that escaped private text is still recognised."""
    plain = re.sub(r"\\([^\w\s])", r"\1", html.unescape(text))
    return " ".join(plain.split()).lower()


def rendered_text(app: AppTest) -> str:
    """Everything a page sent to the browser: text, options, links, chart data and tables."""
    pieces: list[str] = []
    for node in _nodes(app._tree):
        proto = getattr(node, "proto", None)
        if proto is not None:
            pieces.extend(_strings(proto))
    pieces.extend(frame.value.to_csv() for frame in app.dataframe)
    return normalise("\n".join(pieces))


def open_job(app: AppTest, job_id: str) -> AppTest:
    """Choose a posting in the list of the Jobs page, as a click does."""
    row = next(b for b in app.button if b.key.startswith("show_") and b.key.endswith(f"_jobs_{job_id}"))
    return row.click().run()


def _with_job_details(app: AppTest) -> str:
    """The Jobs page, once for each of the first postings opened."""
    listed = [b.key.partition("_jobs_")[2] for b in app.button if b.key and b.key.startswith("show_")]
    return "\n".join([rendered_text(app), *(rendered_text(open_job(app, i)) for i in listed[1:OPENED_JOBS])])


def page_texts(public: bool, timeout: float = TIMEOUT) -> dict[str, str]:
    with public_mode(public):
        return {
            title: _with_job_details(app) if address == "jobs" else rendered_text(app)
            for path, title, address, _ in ui.PAGES
            for app in [open_page(path, timeout)]
        }


def _values(connection, sql: str) -> list[str]:
    return [str(value) for (value,) in connection.execute(sql).fetchall() if value]


def _about_me() -> list[str]:
    """What the private folder holds: my resume, contact details, kept answers and repositories."""
    with public_mode(False):
        lines = (vault.read_text(data.RESUME) or "").splitlines()
        code = vault.read_json(data.GITHUB, {})
        found = [line.lstrip("#- ") for line in lines if len(line) >= 20]
        found += forms.details().values()
        found += [row["answer"] for row in forms.saved_answers().values()]
        found += [repo["name"] for repo in code.get("repos", [])]
        return [*found, code.get("user", "")]


def private_strings() -> list[str]:
    """Real private values from the data that appear nowhere in the public rows."""
    data.ensure_current()
    sources = ", ".join(f"'{source}'" for source in data.PRIVATE_SOURCES)
    private = f"(source IN ({sources}) OR coalesce(private_only, false))"
    public_columns = (
        "SELECT concat_ws(' ', job_id, title, company_name, location, url, department, employment_type) "  # noqa: S608
        f"FROM jobs WHERE NOT {private}",
        "SELECT concat_ws(' ', name, array_to_string(aliases, ' ')) FROM companies",
        "SELECT concat_ws(' ', company_name, headline, team, source_url) FROM company_events",
        "SELECT concat_ws(' ', title, url) FROM articles",
    )
    with rebuild.connect() as connection:
        public_rows = [value for sql in public_columns for value in _values(connection, sql)]
        hidden = [
            value
            for column in ("job_id", "title", "company_name", "url")
            for value in _values(connection, f"SELECT DISTINCT {column} FROM jobs WHERE {private}")  # noqa: S608
        ]
        for column in ("notes", "company_name", "title", "url"):
            hidden += _values(connection, f"SELECT DISTINCT {column} FROM application_log")  # noqa: S608
        # Why I can or cannot apply to a public posting is a judgement about me.
        hidden += _values(
            connection,
            "SELECT DISTINCT reason FROM (SELECT unnest(l.reasons) AS reason FROM job_labels l "  # noqa: S608
            f"JOIN jobs USING (job_id) WHERE NOT {private}) WHERE length(reason) > 60 "
            f"ORDER BY reason LIMIT {SAMPLED_REASONS}",
        )
        descriptions = _values(
            connection,
            "SELECT substr(description, 200, 100) FROM jobs WHERE length(description) > 400 "  # noqa: S608
            f"ORDER BY {private} DESC, job_id LIMIT {SAMPLED_DESCRIPTIONS}",
        )
    mine = config.profile()
    if "name" not in (mine.get("defaults_to_confirm") or []):
        hidden.append(str(mine.get("name") or ""))
    hidden += [str(mine.get(field) or "") for field in ("degree", "expected_graduation")]
    hidden += _about_me()
    public = normalise("\n".join(public_rows))
    # Very short values ("AI", "Intern") would match ordinary words.
    wanted = {value for value in (normalise(v)[:80] for v in hidden + descriptions) if len(value) >= 8}
    return sorted(value for value in wanted if value not in public)


def public_database_text() -> str:
    """Everything the public copy of the database holds."""
    with public_mode(True):
        data.ensure_current()
        with data.db(data.stamp()) as connection:
            pieces = []
            for table in rebuild.table_names(connection):
                for row in connection.execute(f"SELECT * FROM {table}").fetchall():  # noqa: S608
                    pieces.extend(str(value) for value in row if value is not None)
    return normalise("\n".join(pieces))


def leaks(private: Iterable[str] | None = None, timeout: float = TIMEOUT) -> dict[str, list[str]]:
    """Where private text shows up in public mode. An empty dict means nothing was found.

    Looks in every rendered page and in the filtered database the pages read from. Long lists are
    drawn a page at a time, which is why the database is searched as well.
    """
    needles = [normalise(text) for text in (private_strings() if private is None else private)]
    places = page_texts(True, timeout)
    places["(public database)"] = public_database_text()
    found = {
        place: [needle for needle in needles if needle and needle in text] for place, text in places.items()
    }
    return {place: hits for place, hits in found.items() if hits}
