"""Final checks from BUILD_PROMPT.md, section 6. One line each: PASS, FAIL or SKIP with the measured value.

    uv run python scripts/verify.py

Exits 0 only when nothing fails. SKIP is allowed only for Adzuna without a key, or for a check that
needs an outside site whose failures (three or more, at least ten minutes apart) are logged in
docs/SOURCES.md.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
# Pages opened without a browser make Streamlit log a harmless notice each. Page errors are not logged
# but caught by the dashboard check, so this hides none of them.
os.environ["STREAMLIT_LOGGER_LEVEL"] = "error"  # for loggers made after the settings are read

from streamlit.logger import set_log_level  # noqa: E402

from career_buddy import clock, config  # noqa: E402
from career_buddy.storage.rebuild import connect, rebuild  # noqa: E402
from career_buddy.storage.schema import TABLES  # noqa: E402
from career_buddy.storage.store import Store  # noqa: E402

Outcome = tuple[str, str]
INDIAN_IT = ("tcs", "infosys", "hcltech", "wipro", "techmahindra")
PLACEHOLDERS = re.compile(
    r"\b(TODO|TBD|FIXME|XXX|lorem ipsum|placeholder|changeme)\b|example\.(com|org)|\{\{|\bNaN\b|\bNone\b",
    re.I,
)
SECRET_SHAPES = re.compile(
    r"sk-ant-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}"
    r"|hf_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?:ADZUNA_APP_KEY|ADZUNA_APP_ID|ANTHROPIC_API_KEY)[ \t]*=[ \t]*['\"]?[A-Za-z0-9_-]{6,}"
)


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def _passed(ok: bool, value: str) -> Outcome:
    return ("PASS" if ok else "FAIL"), value


def logged_outage(source: str) -> str | None:
    """Describe a properly logged outage of `source`, or None if the log does not justify a SKIP."""
    text = (ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    times = [
        datetime.strptime(when, "%Y-%m-%d %H:%M")
        for when, name in re.findall(r"^\|\s*(\d{4}-\d\d-\d\d \d\d:\d\d)\s*\|\s*([^|]+?)\s*\|", text, re.M)
        if source.lower() in name.lower()
    ]
    separate: list[datetime] = []
    for moment in sorted(times):
        if not separate or moment - separate[-1] >= timedelta(minutes=10):
            separate.append(moment)
    return f"{len(separate)} separate failures logged in docs/SOURCES.md" if len(separate) >= 3 else None


def check_tests() -> Outcome:
    """tests/conftest.py refuses every connection that is not to this computer."""
    done = _run(sys.executable, "-m", "pytest")
    summary = next(
        (line for line in reversed(done.stdout.splitlines()) if "passed" in line or "failed" in line),
        "no result",
    )
    blocked = "def no_network" in (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    return _passed(
        done.returncode == 0 and blocked,
        f"{summary.strip('= ')}, network {'blocked' if blocked else 'NOT blocked'}",
    )


def check_lint() -> Outcome:
    done = _run(sys.executable, "-m", "ruff", "check", ".")
    return _passed(
        done.returncode == 0, "clean" if done.returncode == 0 else done.stdout.strip().splitlines()[-1]
    )


def check_boards() -> Outcome:
    companies = {company["id"] for company in config.companies()}
    rows = [row for row in Store().read("job_snapshots", clock.today_utc()) if row["company_id"] in companies]
    good = sum(row["fetch_ok"] for row in rows)
    return _passed(good >= 25, f"{good} of {len(rows)} boards fetched on {clock.today_utc()} UTC (need 25)")


def check_watchlist() -> Outcome:
    found = Counter(company.get("coverage") for company in config.companies())
    valid = found["board"] + found["news_only"] == found.total()
    return _passed(
        found.total() >= 50 and valid,
        f"{found.total()} companies: {found['board']} board, {found['news_only']} news_only (need 50)",
    )


def check_postings() -> Outcome:
    with connect() as db:
        total, companies = db.execute("SELECT count(*), count(DISTINCT company_id) FROM jobs").fetchone()
    return _passed(total >= 1000, f"{total:,} postings from {companies} companies (need 1,000)")


def _duplicate_rows(store: Store) -> int:
    """Rows that repeat a key anywhere in a table, and postings stored again although nothing changed."""
    extra = 0
    for name, spec in TABLES.items():
        if name != "jobs":
            keys = Counter(tuple(row[k] for k in spec.key) for row in store.read(name))
            extra += keys.total() - len(keys)
    # A posting may have several versions, even the same text again after an edit was undone.
    newest: dict[str, tuple] = {}
    for row in sorted(store.read("jobs"), key=lambda row: row["fetched_at"]):
        version = (row["content_hash"], row["deadline"])
        extra += newest.get(row["job_id"]) == version
        newest[row["job_id"]] = version
    return extra


def check_repeat_run() -> Outcome:
    """Collect every job source again, for real, into a copy of data/ and look for duplicates."""
    from career_buddy.classify.pipeline import classify_all
    from career_buddy.collect import collect_boards
    from career_buddy.http import PoliteClient
    from career_buddy.sources import himalayas, student_list

    with tempfile.TemporaryDirectory() as folder, PoliteClient() as client:
        copy = Path(folder) / "data"
        shutil.copytree(ROOT / "data", copy)
        store = Store(copy)
        before = {row["job_id"] for row in store.read("jobs")}
        already = _duplicate_rows(store)
        saved = collect_boards(store, client)
        student_list.collect(store, client, clock.utcnow())
        himalayas.collect(store, client, clock.utcnow())
        classify_all(store)
        good = sum(item.fetch_ok for item in saved)
        new = len({row["job_id"] for row in store.read("jobs")} - before)
        extra = _duplicate_rows(store)
    if good < 25 and (outage := logged_outage("boards")):
        return "SKIP", outage
    return _passed(
        extra == 0 and already == 0 and good >= 25,
        f"{extra} duplicate rows after fetching {good} boards and 2 lists again "
        f"({new} postings were really new since the last run)",
    )


def check_eligibility() -> Outcome:
    """Recompute the newest held-out round from the saved labels and compare it with the saved score."""
    from career_buddy.classify.evaluate import evaluate

    rounds = json.loads((ROOT / "data/evaluations/eligibility.json").read_text(encoding="utf-8"))["rounds"]
    heldout = [item for item in rounds if item["split"].startswith("heldout")]
    if not heldout:
        return "FAIL", "no held-out evaluation saved"
    latest = heldout[-1]
    saved, again = latest["classes"]["eligible_now"], evaluate(latest["split"])["classes"]["eligible_now"]
    precision = saved["precision"] or 0.0
    return _passed(
        precision >= 0.85 and latest["size"] >= 60 and (again["precision"] or 0.0) >= 0.85,
        f"precision {precision:.1%} ({saved['correct']} of {saved['predicted']}), recall {saved['recall'] or 0:.1%}, "
        f"{latest['split']} with {latest['size']} postings; with today's rules {again['precision'] or 0:.1%} (need 85%)",
    )


def check_events() -> Outcome:
    events = Store().read("company_events")
    whole = [
        e
        for e in events
        if re.match(r"https?://", e["source_url"] or "")
        and e["confidence"] in {"confirmed", "reported", "unconfirmed"}
    ]
    words = ", ".join(
        f"{count} {name}" for name, count in Counter(e["confidence"] for e in events).most_common()
    )
    return _passed(
        len(events) >= 30 and len(whole) == len(events),
        f"{len(events)} events ({words}), {len(events) - len(whole)} without source or confidence (need 30)",
    )


def check_headcount() -> Outcome:
    rows = [row for row in Store().read("headcount") if row["company_id"] in INDIAN_IT and row["source_url"]]
    newest = max((row["period_end"] for row in rows), default=None)
    have = {row["company_id"] for row in rows if row["period_end"] == newest and row["headcount"]}
    return _passed(
        have == set(INDIAN_IT),
        f"{len(have)} of 5 companies for the quarter ending {newest}, all with sources",
    )


def check_history() -> Outcome:
    months = sorted({row["month"] for row in Store().read("mentions") if row["source"] == "hackernews"})
    span = f", {months[0]:%b %Y} to {months[-1]:%b %Y}" if months else ""
    return _passed(len(months) >= 30, f"{len(months)} months{span} (need 30)")


def check_backtest() -> Outcome:
    result = json.loads((ROOT / "data/evaluations/backtest.json").read_text(encoding="utf-8"))
    rule, baseline = result["brier_rule"], result["brier_baseline"]
    if rule is None or baseline is None:
        return "FAIL", "the backtest has no score"
    return _passed(
        True,
        f"Brier score {rule:.3f} against baseline {baseline:.3f} on {result['decisions']} calls: {result['verdict']}",
    )


def check_reports() -> Outcome:
    today = clock.today_local()
    year, week, _ = today.isocalendar()
    names = [f"daily/{today.isoformat()}.md", f"weekly/{year}-W{week:02}.md"]
    problems = []
    for name in names:
        path = ROOT / "reports" / name
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if len(text) < 500:
            problems.append(f"{name} is missing or almost empty")
        elif hit := PLACEHOLDERS.search(text):
            problems.append(f"{name} contains {hit.group()!r}")
    return _passed(not problems, "; ".join(problems) or f"{names[0]} and {names[1]}, no placeholders")


def check_dashboard() -> Outcome:
    from dashboard.check import load_every_page

    normal, public = load_every_page(public=False), load_every_page(public=True)
    broken = [f"{name}: {error}" for name, error in normal.items() if error]
    broken += [f"{name} in public mode: {error}" for name, error in public.items() if error]
    return _passed(
        bool(normal) and bool(public) and not broken,
        "; ".join(broken) or f"{len(normal)} pages loaded without an exception, {len(public)} in public mode",
    )


def _secrets_in_data(values: list[str]) -> int:
    """Text cells of the Parquet files that hold a key, which a text search of git would miss."""
    hits = 0
    for name in TABLES:
        for row in Store().read(name):
            text = " ".join(value for value in row.values() if isinstance(value, str))
            hits += bool(SECRET_SHAPES.search(text)) or any(value in text for value in values)
    return hits


def check_privacy() -> Outcome:
    from dashboard.check import leaks as find_leaks
    from dashboard.check import private_strings

    searched = private_strings()
    leaks = [f"{place}: {hits[0][:40]}" for place, hits in find_leaks(searched).items()]
    history = _run(
        "git", "log", "--all", "-p", "--no-color", "--text", "--", ".", ":(exclude)*.parquet"
    ).stdout
    values = [value for name in config.SECRET_NAMES if (value := config.secret(name))]
    in_data = _secrets_in_data(values)
    in_history = len(SECRET_SHAPES.findall(history)) + sum(value in history for value in values)
    env_files = _run("git", "log", "--all", "--format=", "--name-only", "--", ".env").stdout.split()
    return _passed(
        bool(searched) and not leaks and not in_history and not in_data and not env_files and bool(history),
        f"{len(leaks)} leaks in public mode{': ' + ', '.join(leaks[:3]) if leaks else ''} "
        f"({len(searched):,} private values searched for); {in_history} secrets in git history, "
        f"{in_data} in the data files",
    )


def check_handover() -> Outcome:
    needed = {
        "MORNING.md": ["what works", "does not work", "top three jobs", "findings", "do next", "labels"],
        "docs/METHODS.md": [
            "eligib",
            "match score",
            "company labels",
            "radar",
            "brier",
            "skill gap",
            "weakness",
        ],
        "docs/EXPLAIN.md": ["database design", "sql", "trend method", "interview questions", "exercises"],
    }
    problems = []
    for name, topics in needed.items():
        path = ROOT / name
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        absent = [topic for topic in topics if topic not in text.lower()]
        if absent or re.search(r"\b(TODO|TBD|FIXME)\b", text):
            problems.append(f"{name} lacks {', '.join(absent) or 'finished text'}")
    explain = (ROOT / "docs/EXPLAIN.md").read_text(encoding="utf-8")
    questions = len(re.findall(r"^\*\*\d+\. ", explain, re.M))
    exercises = len(re.findall(r"^\d+\. \*\*", explain, re.M))
    if questions < 15 or exercises < 5:
        problems.append(f"EXPLAIN.md has {questions} questions and {exercises} exercises")
    return _passed(
        not problems,
        "; ".join(problems) or f"3 documents complete, {questions} questions, {exercises} exercises",
    )


def adzuna_note() -> Outcome:
    if "ADZUNA_APP_ID" in config.secret_names_present() and "ADZUNA_APP_KEY" in config.secret_names_present():
        runs = [run for run in Store().read("runs") if run["source"] == "adzuna"]
        last = max(runs, key=lambda run: run["started_at"])["status"] if runs else "never"
        return _passed(last == "ok", f"key present, last run {last}")
    return "SKIP", "no key was provided"


CHECKS: list[tuple[str, str, Callable[[], Outcome]]] = [
    ("1", "Tests", check_tests),
    ("2", "Lint", check_lint),
    ("3", "Live boards", check_boards),
    ("4", "Watchlist", check_watchlist),
    ("5", "Postings", check_postings),
    ("6", "Repeat run", check_repeat_run),
    ("7", "Eligibility", check_eligibility),
    ("8", "Events", check_events),
    ("9", "Headcount", check_headcount),
    ("10", "History", check_history),
    ("11", "Backtest", check_backtest),
    ("12", "Reports", check_reports),
    ("13", "Dashboard", check_dashboard),
    ("14", "Privacy", check_privacy),
    ("15", "Handover", check_handover),
    ("-", "Adzuna", adzuna_note),
]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    set_log_level("ERROR")  # for loggers made before
    rebuild()
    results = Counter()
    for number, name, check in CHECKS:
        try:
            status, value = check()
        except Exception as exc:  # a check that cannot run has not passed
            status, value = "FAIL", f"{type(exc).__name__}: {exc}"[:300]
        results[status] += 1
        print(f"{status}  {number:>2} {name:<12} {value}", flush=True)
    print(f"\n{results['PASS']} passed, {results['FAIL']} failed, {results['SKIP']} skipped")
    return 1 if results["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
