"""The weekly report: trends, company news, one skill to work on and three places to apply.

Every claim carries a source link, or says which query or sample it was counted from.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import duckdb

from career_buddy import config, fields
from career_buddy.coach import applications, gaps, match, recommend
from career_buddy.companies import headcount, labels
from career_buddy.radar import forecast
from career_buddy.radar import trends as radar
from career_buddy.reports import common
from career_buddy.storage.store import Store
from career_buddy.text import md_escape, md_link

TREND_ROWS, GAP_ROWS = 8, 10
# The two largest markets in the published series that write in English. India is not in the data.
SERIES_COUNTRIES = ("US", "GB")
EVENTS_WEEK, EVENTS_MONTH, FUNDING_ROWS, LATEST_EVENTS, OPENINGS_ROWS = 10, 15, 3, 3, 12
HN_SOURCE = md_link(
    'Hacker News "Who is hiring?" threads', "https://news.ycombinator.com/submitted?id=whoishiring"
)
INDEED_CREDIT = md_link("Indeed Hiring Lab", "https://github.com/hiring-lab")
WARN_CREDIT = md_link(
    "CanaryWhistle US WARN notices", "https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs"
)
TREND_RULE = (
    f"A call needs at least {radar.MIN_MENTIONS} mentions, a share change of 20% or more and a "
    f"corrected p below {radar.MAX_CORRECTED_P:.2f} (two-proportion test, Benjamini-Hochberg)."
)
HIDDEN = "Hidden in public mode, because it is based on your profile."


def _table(header: list[str], body: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(row) + " |" for row in body]


def _percent(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "new" if signed else "-"
    return f"{100 * value:+.0f}%" if signed else f"{100 * value:.1f}%"


# --- Radar ---------------------------------------------------------------------------------------


def _trend_table(trends: list[radar.Trend], call: str, before: str) -> list[str]:
    chosen = [t for t in trends if t.call == call]
    chosen.sort(key=lambda t: abs(t.change) if t.change is not None else float("inf"), reverse=True)
    if not chosen:
        return [f"No {call.lower()} call.", ""]
    named = match.skill_name if chosen[0].entity_type == "skill" else match.role_name
    body = [
        [
            md_escape(named(t.entity)),
            _percent(t.share),
            _percent(t.share_before),
            _percent(t.change, signed=True),
            _percent(t.change_vs_previous, signed=True) if t.posts_previous else "-",
            f"{t.mentions} of {t.posts} / {t.mentions_before} of {t.posts_before}",
        ]
        for t in chosen[:TREND_ROWS]
    ]
    more = [f"{len(chosen) - TREND_ROWS} more not shown."] if len(chosen) > TREND_ROWS else []
    header = [call, "Share now", f"Share {before}", "Change", "Change from the period just before",
              "Posts mentioning it (now / before)"]  # fmt: skip
    return [*_table(header, body), *more, ""]


def _hackernews_part(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    month = radar.last_complete_month(today)
    lines = ["### Hacker News history", ""]
    everything = []
    for entity_type in ("role", "skill"):
        found = radar.hackernews_trends(connection, month, entity_type)
        everything += found
        tested = [t for t in found if t.call != radar.TOO_LITTLE]
        if not tested:
            note = next(
                (t.note for t in found if t.note),
                f"no role or skill has {radar.MIN_MENTIONS} mentions in the months compared.",
            )
            lines += [f"{common.NOT_ENOUGH} for {entity_type}s: {md_escape(note)}", ""]
            continue
        counts = Counter(t.call for t in found)
        lines += [
            f"**{entity_type.title()}s**: {found[0].period} against {found[0].compared_with}. "
            f"{counts[radar.RISING]} rising, {counts[radar.FADING]} fading, {counts[radar.STEADY]} steady, "
            f"{counts[radar.TOO_LITTLE]} with too little data.",
            "",
        ]
        lines += _trend_table(found, radar.RISING, "a year before")
        lines += _trend_table(found, radar.FADING, "a year before")
    lines += [
        f"Source: {HN_SOURCE}, top-level posts. This leans towards US startups; it is not the Indian "
        f"market. {TREND_RULE}",
        "",
    ]
    return lines


def _board_part(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    lines = ["### New postings on the watchlist's job boards", ""]
    for entity_type in ("role", "skill"):
        board = radar.board_trends(connection, today, entity_type)
        if board.status != "ok":
            return [*lines, md_escape(board.message), ""]
        lines += [md_escape(board.message), ""]
        earlier = f"in the previous {radar.BOARD_PERIOD_DAYS} days"
        lines += _trend_table(board.trends, radar.RISING, earlier)
        lines += _trend_table(board.trends, radar.FADING, earlier)
    return [*lines, f"Only the companies on your watchlist, so it is not the whole market. {TREND_RULE}", ""]


def _openness_part(connection: duckdb.DuckDBPyConnection, profile: dict) -> list[str]:
    preferred = profile.get("preferred_roles") or []
    found = [o for o in radar.fresher_openness(connection) if o.role in preferred]
    lines = ["### How open each of your roles is to freshers", ""]
    if not found:
        return [*lines, f"{common.NOT_ENOUGH}: no open classified posting in your roles.", ""]
    body = [
        [
            match.role_name(o.role),
            str(o.open_postings),
            str(o.eligible_now),
            str(o.eligible_later),
            str(o.unclear),
            _percent(o.share),
        ]
        for o in found
    ]
    header = ["Role", "Open postings", "Apply now", "Apply later", "Unclear", "Now or later"]
    lines += _table(header, body)
    lines += [
        "",
        "Counted from open company-board postings (table `open_jobs`), sorted by rules. "
        "No source says how many people apply, so this is not a measure of competition.",
        "",
    ]
    return lines


def _series_part(connection: duckdb.DuckDBPyConnection) -> list[str]:
    summaries = radar.market_series_summary(connection)
    lines = ["### Published market series", ""]
    if not summaries:
        return [*lines, f"{common.NOT_ENOUGH}: no published series is loaded.", ""]
    wanted = [
        item for item in summaries if item.country in SERIES_COUNTRIES and "new postings" not in item.series
    ]
    body = [
        [
            md_escape(item.country),
            md_escape(common.short(item.series, 60)),
            f"{item.latest:.1f} ({common.day(item.latest_date)})",
            f"{item.year_ago:.1f} ({common.day(item.year_ago_date)})" if item.year_ago is not None else "-",
            md_escape(item.unit or ""),
        ]
        for item in wanted
    ]
    lines += _table(["Country", "Series", "Latest", "A year before", "Unit"], body)
    lines += [
        "",
        f"{len(wanted)} of {len(summaries)} stored series shown. Credit: {INDEED_CREDIT}, CC BY 4.0. "
        "Indeed postings only; India is not included.",
        "",
    ]
    return lines


def _backtest_part(store: Store) -> list[str]:
    lines = ["## Does the radar predict anything?", ""]
    path = store.root / "evaluations" / "backtest.json"
    result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not result.get("decisions"):
        return [*lines, f"{common.NOT_ENOUGH}: the backtest has no scored call yet.", ""]
    lines += [
        f"**Verdict: the radar {md_escape(result['verdict'])}.**",
        "",
        f"Brier score (lower is better): the rule {result['brier_rule']:.3f}; a coin flip for 'no change' "
        f"{result['brier_no_change']:.3f}; the base rate {result['brier_base_rate']:.3f}. The rule was right "
        f"{_percent(result['hit_rate'])} of the time over {result['decisions']} calls on "
        f"{result['distinct_entities']} roles and skills (months {result['first_month']} to "
        f"{result['last_month']}; file `data/evaluations/backtest.json`). Neighbouring months share data, "
        "so this overstates the evidence.",
        "",
    ]
    return lines


def _forecast_part(store: Store) -> list[str]:
    """The trained model's test, and its likeliest growers only where it passed."""
    result = forecast.load(store.root)
    lines = ["## Can a trained model predict growth?", ""]
    lines += [f"- {md_escape(line)}" for line in forecast.summary(result)]
    for source, item in forecast.shown(result)[:10]:
        lines.append(
            f"- {md_escape(item['entity'])}: {item['probability']:.0%} chance of growing, usually "
            f"{item['usual']:.0%}, known by {item['outcome_by']} ({md_escape(source)})"
        )
    return [*lines, ""]


# --- Companies -----------------------------------------------------------------------------------


def _evidence_links(item: labels.CompanyLabel) -> str:
    # The cuts decide the label, so their sources come before newer but unrelated news.
    cuts_first = sorted(item.evidence, key=lambda e: e.type != "layoff" or e.confidence == "unconfirmed")
    links = [
        md_link(f"{e.type.replace('_', ' ')} {common.day(e.date)} ({e.confidence})", e.source_url)
        for e in cuts_first[:3]
    ]
    return ", ".join(links)


def _company_section(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    found = labels.all_labels(connection, today)
    lines = ["## Company changes", ""]
    if not found:
        return [*lines, f"{common.NOT_ENOUGH}: the watchlist is empty.", ""]
    counts = Counter(str(item.label) for item in found)
    lines.append(
        f"{len(found)} companies on the watchlist. Labels: "
        + ", ".join(f"{number} {label.lower()}" for label, number in counts.most_common())
        + ". Rules: `companies/labels.py`."
    )
    waiting = [item.days_to_go for item in found if item.days_to_go]
    if waiting:
        lines.append(
            f"Company trends start after {labels.HISTORY_NEEDED_DAYS} days of data. {min(waiting)} to go."
        )
    lines.append("")
    unknown = (labels.Label.NOT_ENOUGH, labels.Label.CUTS_TREND_UNKNOWN)
    for item in found:
        if item.label not in unknown:
            evidence = f" Evidence: {_evidence_links(item)}." if item.evidence else ""
            lines.append(f"- **{md_escape(item.name)}: {item.label}.** {md_escape(item.reason)}{evidence}")
    if lines[-1]:
        lines.append("")
    cuts = [item for item in found if item.label == labels.Label.CUTS_TREND_UNKNOWN]
    if cuts:
        lines.append("Cuts reported, hiring trend not known yet:")
        for item in cuts:
            layoffs = [e for e in item.evidence if e.type == "layoff" and e.confidence != "unconfirmed"]
            latest = layoffs[0]
            source = md_link(f"{common.day(latest.date)}, {latest.confidence}", latest.source_url)
            lines.append(f"- {md_escape(item.name)}: {source}")
        lines.append("")
    return [*lines, *_openings_table(found)]


def _openings_table(found: list[labels.CompanyLabel]) -> list[str]:
    counted = sorted(
        (item for item in found if item.open_roles_now),
        key=lambda item: (-item.open_roles_now, item.name),
    )
    if not counted:
        return []
    body = [
        [md_escape(item.name), str(item.open_roles_now), common.day(item.open_roles_date)]
        for item in counted[:OPENINGS_ROWS]
    ]
    return [
        f"Open {fields.word()} roles now (facts, not a trend):",
        "",
        *_table(["Company", f"Open {fields.word()} roles", "Fetched on"], body),
        "",
        f"Counted from each company's public job board (view `daily_openings`); "
        f"{len(counted)} companies have a count, the {len(body)} largest are shown.",
        "",
    ]


def _events_block(title: str, events: list[dict], limit: int) -> list[str]:
    """Layoffs, hiring and offices first; funding rounds are counted apart and only sampled."""
    moves = sorted((e for e in events if e["type"] != "funding"), key=common.event_priority)
    funding = sorted((e for e in events if e["type"] == "funding"), key=common.event_priority)
    lines = [f"### {title}: {len(moves)} layoff, hiring and office events", ""]
    lines += [common.event_line(event) for event in moves[:limit]]
    if len(moves) > limit:
        lines.append(f"- and {len(moves) - limit} more in table `company_events`.")
    if not moves:
        lines.append("Nothing recorded in this window.")
    if funding:
        shown = min(len(funding), FUNDING_ROWS)
        lines += ["", f"Funding rounds in the same window: {len(funding)}, of which {shown} shown.", ""]
        lines += [common.event_line(event) for event in funding[:FUNDING_ROWS]]
    return [*lines, ""]


def _event_section(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    events = common.rows(
        connection,
        """SELECT e.*, c.id IS NOT NULL AS watched FROM company_events e
           LEFT JOIN companies c ON c.id = e.company_id
           WHERE e.date BETWEEN ? AND ? ORDER BY e.date DESC, e.event_id""",
        today - timedelta(days=29),
        today,
    )
    lines = ["## Layoffs and hiring", "", "Watchlist companies are listed first.", ""]
    week = [e for e in events if e["date"] > today - timedelta(days=7)]
    lines += _events_block("Last 7 days", week, EVENTS_WEEK)
    older = [e for e in events if e not in week]
    lines += _events_block("8 to 30 days ago", older, EVENTS_MONTH)
    if all(e["type"] == "funding" for e in events):
        lines += _latest_on_record(connection, today)
    return lines


def _latest_on_record(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    """When nothing happened lately, show the newest layoffs or hiring we do have, with their dates."""
    events = common.rows(
        connection,
        "SELECT * FROM company_events WHERE date <= ? AND type <> 'funding' "
        "ORDER BY date DESC, event_id LIMIT ?",
        today,
        LATEST_EVENTS,
    )
    if not events:
        return []
    return ["### Most recent on record", "", *[common.event_line(e) for e in events], ""]


# --- Headcount -----------------------------------------------------------------------------------


def _sourced(row: dict, column: str, pattern: str, url_column: str) -> str:
    """A figure linked to the page that states it."""
    if row[column] is None:
        return "not stated"
    return md_link(pattern.format(row[column]), row[url_column])


def _disagreement(name: str, row: dict) -> str:
    """What each source said, when they do not agree."""
    said = []
    for source in row["rows"]:
        figures = [
            pattern.format(source[column])
            for column, pattern in (
                ("headcount", "headcount {:,}"),
                ("net_change", "net change {:+,}"),
                ("freshers_hired", "{:,} freshers"),
            )
            if source[column] is not None
        ]
        host = urlsplit(source["source_url"]).netloc.removeprefix("www.")
        said.append(f"{md_link(host, source['source_url'])}: {', '.join(figures)}")
    return f"- {md_escape(name)}, sources disagree. {'; '.join(said)}."


def _headcount_section(connection: duckdb.DuckDBPyConnection) -> list[str]:
    wanted = dict(
        connection.execute("SELECT id, name FROM companies WHERE type = 'indian_it' ORDER BY name").fetchall()
    )
    found = {row["company_id"]: row for row in headcount.latest(connection)}
    lines = ["## Headcount at the large Indian IT companies", ""]
    listed = [(name, found[company_id]) for company_id, name in wanted.items() if company_id in found]
    if not listed:
        return [*lines, f"{common.NOT_ENOUGH}: no headcount figure is stored.", ""]
    body = [
        [
            md_escape(name),
            common.day(row["period_end"]),
            _sourced(row, "headcount", "{:,}", "source_url"),
            _sourced(row, "net_change", "{:+,}", "net_change_source_url"),
            _sourced(row, "freshers_hired", "{:,}", "freshers_hired_source_url"),
        ]
        for name, row in listed
    ]
    lines += _table(["Company", "Quarter ending", "Headcount", "Net change", "Freshers hired"], body)
    lines += ["", "Each figure links to the page that states it."]
    lines += [_disagreement(name, row) for name, row in listed if row["conflict"]]
    missing = [name for company_id, name in wanted.items() if company_id not in found]
    if missing:
        lines.append(f"{common.NOT_ENOUGH} for: {md_escape(', '.join(missing))}.")
    return [*lines, ""]


# --- Coach ---------------------------------------------------------------------------------------


def _gap_section(found: list[gaps.Gap], postings: int) -> list[str]:
    lines = ["## Skill gaps", ""]
    if not found:
        if postings < gaps.MIN_POSTINGS:
            return [
                *lines,
                f"{common.NOT_ENOUGH}: {postings} of {gaps.MIN_POSTINGS} postings needed (open now or later "
                "to you, in your roles, naming at least one skill).",
                "",
            ]
        return [*lines, f"No gap found in {postings} postings.", ""]
    body = [
        [
            md_escape(g.name),
            f"{g.postings} of {g.total}",
            "learning" if g.distance == 0.5 else "missing",
            "yes" if g.rising else "-",
            f"{g.score:.2f}",
            ", ".join(md_link(str(n), url) for n, (_, _, url) in enumerate(g.examples, start=1)),
        ]
        for g in found[:GAP_ROWS]
    ]
    lines += _table(["Skill", "Postings asking", "You", "Rising", "Gap score", "Examples"], body)
    lines += [
        "",
        f"Based on {postings} open postings in your roles that you can apply for now or later (one title per "
        "company counted once). Score = share asking x distance (learning 0.5, missing 1) x "
        f"{gaps.RISING_BOOST} if rising on Hacker News.",
        "",
    ]
    return lines


def _skill_section(plan: recommend.Recommendation | None) -> list[str]:
    lines = ["## This week's skill", ""]
    if not plan:
        return [
            *lines,
            f"{common.NOT_ENOUGH}: no skill gap with a checked documentation link to recommend.",
            "",
        ]
    gap = plan.gap
    return [
        *lines,
        f"**{md_escape(gap.name)}**: asked for by {gap.postings} of {gap.total} postings open to you now "
        "or later (see the table above).",
        "",
        f"- Time: about {plan.hours} hours ({plan.reading_hours} reading, {plan.building_hours} building, "
        f"{plan.checking_hours} checking).",
        f"- Learn: {md_escape(plan.learn)}",
        f"- Build: {md_escape(plan.build)}",
        f"- Done when: {md_escape(plan.done)}",
        f"- Official documentation: {md_link(plan.docs_url, plan.docs_url)} (link checked "
        f"{common.day(plan.checked_at)})",
        "",
    ]


def _jobs_section(picks: list, total: int, unclear: int) -> list[str]:
    lines = ["## Three jobs to apply to", ""]
    check = f"{unclear} open postings in your roles do not say who can apply; the daily digest lists some to check."
    if not picks:
        empty = f"{common.NOT_ENOUGH}: no open job is marked as one you can apply for now."
        return [*lines, empty, *([check] if unclear else []), ""]
    for number, (item, reason) in enumerate(picks, start=1):
        job = item.job
        lines.append(
            f"{number}. **{common.title_link(job)}**, {common.company_and_place(job)}"
            f"{common.source_note(job)}\n   Why: {md_escape(reason)}."
        )
    note = f"Chosen from {total} open postings you can apply for now. You apply yourself; nothing is sent for you."
    return [*lines, "", note, ""]


# --- Predictions and limits ----------------------------------------------------------------------


def _prediction_section(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    found = common.rows(connection, "SELECT * FROM predictions ORDER BY resolves_on, id")
    lines = ["## Predictions that came due", ""]
    recent = [p for p in found if p["resolved_on"] and p["resolved_on"] > today - timedelta(days=7)]
    for p in recent:
        observed = f", observed share {_percent(p['observed_share'])}" if p["observed_share"] else ""
        lines.append(
            f"- **{p['outcome']}**: {md_escape(p['entity'])}, made {common.day(p['made_on'])}. "
            f"{md_escape(p['claim'])}{observed}."
        )
    if not recent:
        lines.append("No prediction came due in the last 7 days.")
    pending = [p for p in found if p["outcome"] == "pending"]
    done = [p for p in found if p["outcome"] != "pending"]
    if pending:
        lines.append(
            f"{len(pending)} predictions are waiting; the next falls due on "
            f"{common.day(pending[0]['resolves_on'])}."
        )
    if done:
        right = sum(p["outcome"] == "correct" for p in done)
        lines.append(f"So far {right} of {len(done)} resolved predictions were correct.")
    lines.append("Source: tables `predictions` and `prediction_outcomes`.")
    return [*lines, ""]


def _application_section(connection: duckdb.DuckDBPyConnection, today: date) -> list[str]:
    tracked = applications.list_applications(connection)
    if not tracked:
        return []
    counts = Counter(row["status"] for row in tracked)
    lines = [
        "## Your applications",
        "",
        ", ".join(f"{counts[s]} {s}" for s in applications.STATUSES if counts[s])
        + f" ({len(tracked)} tracked).",
    ]
    for row in applications.due_follow_ups(connection, today):
        lines.append(
            f"- Follow up: {md_link(common.short(row['title']), row['url'])} at "
            f"{md_escape(row['company_name'])} (due {common.day(row['follow_up_on'])})"
        )
    return [*lines, ""]


def _limits_section(connection: duckdb.DuckDBPyConnection) -> list[str]:
    def count(sql: str) -> int:
        return connection.execute(sql).fetchone()[0]

    months = count("SELECT count(DISTINCT month) FROM mentions WHERE source = 'hackernews'")
    news_only = count("SELECT count(*) FROM companies WHERE coverage = 'news_only'")
    stored = count("SELECT count(*) FROM open_jobs")
    unsorted = count("SELECT count(*) FROM open_jobs WHERE role IS NULL")
    events = count("SELECT count(*) FROM company_events")
    internships = count("SELECT count(*) FROM open_jobs WHERE internship AND role <> 'not_tech'")
    days = count("SELECT count(DISTINCT date) FROM job_snapshots WHERE fetch_ok")
    return [
        "## Data limits",
        "",
        f"- {stored:,} open postings stored; {unsorted:,} not classified yet; {internships:,} are {fields.word()} "
        "internships.",
        f"- {days} day(s) of job board history; {months} months of Hacker News history.",
        f"- {news_only} watchlist companies have no public job board, so their openings are not counted.",
        "- Roles, skills and eligibility come from rules that read the post and can be wrong. "
        "Read the post before applying.",
        f"- Company events are pulled from news by rules; `unconfirmed` means one source only. "
        f"{events:,} stored.",
        f"- Credits: {INDEED_CREDIT} (CC BY 4.0); {WARN_CREDIT} (CC BY 4.0, US only); "
        f"{md_link('Himalayas', common.HIMALAYAS_URL)}; "
        f"{md_link('speedyapply student list', common.STUDENT_LIST_URL)}.",
    ]


def write_weekly(connection: duckdb.DuckDBPyConnection, store: Store, today: date) -> Path:
    """Write reports/weekly/<year>-W<week>.md for the ISO week that contains `today`."""
    year, week, _ = today.isocalendar()
    monday = today - timedelta(days=today.weekday())
    public = config.is_public_mode()
    profile = config.profile()

    hn_skills = radar.hackernews_trends(connection, radar.last_complete_month(today), "skill")
    found = [] if public else gaps.skill_gaps(connection, profile, hn_skills)
    plan = None if public else recommend.weekly_skill(found, profile)
    scored = match.rank(connection, today, profile, ("eligible_now", "unclear"))
    ranked = [item for item in scored if item.job["eligibility"] == "eligible_now"]
    picks = [] if public else recommend.three_jobs(ranked, applications.list_applications(connection))

    lines = [
        f"# Career Buddy, week {year}-W{week:02d}",
        "",
        f"{common.day(monday)} to {common.day(monday + timedelta(days=6))}. "
        f"Job boards last collected: {common.data_as_of(connection)}.",
        "",
    ]
    if not public:
        lines += _summary(plan, picks)
    lines += ["## Rising and fading", ""]
    lines += _hackernews_part(connection, today) + _board_part(connection, today)
    lines += _openness_part(connection, profile) if not public else []
    lines += _series_part(connection)
    lines += _backtest_part(store) + _forecast_part(store)
    lines += _company_section(connection, today)
    lines += _event_section(connection, today)
    lines += _headcount_section(connection)
    if public:
        lines += ["## Skill gaps, weekly skill and jobs", "", HIDDEN, ""]
    else:
        lines += _gap_section(found, len(gaps.gap_postings(connection, profile)))
        lines += _skill_section(plan)
        preferred = profile.get("preferred_roles") or []
        unclear = sum(s.job["eligibility"] == "unclear" and s.job["role"] in preferred for s in scored)
        lines += _jobs_section(picks, len(ranked), unclear)
        lines += _application_section(connection, today)
    lines += _prediction_section(connection, today)
    lines += _limits_section(connection)
    return common.save("weekly", f"{year}-W{week:02d}", lines)


def _summary(plan: recommend.Recommendation | None, picks: list) -> list[str]:
    """The two things to do this week, before any of the evidence."""
    skill = md_escape(plan.gap.name) if plan else f"{common.NOT_ENOUGH} to pick a skill"
    jobs = "; ".join(
        f"{common.title_link(item.job)} ({md_escape(common.short(item.job['company_name'], 40))})"
        for item, _ in picks
    )
    return [
        "## In short",
        "",
        f"- Work on: **{skill}**" + (f" (about {plan.hours} hours, details below)" if plan else ""),
        f"- Apply to: {jobs or f'{common.NOT_ENOUGH}: no job qualifies yet'}",
        "",
    ]
