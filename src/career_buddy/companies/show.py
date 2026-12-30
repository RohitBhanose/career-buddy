"""Plain-text view of one company for `buddy company <name>`."""

from __future__ import annotations

from datetime import date

import duckdb

from career_buddy import fields
from career_buddy.companies.labels import CompanyLabel, company_label
from career_buddy.text import fold


def find_company(name: str) -> str | None:
    """Company id for a name, alias or id. An exact match wins over a partial one."""
    wanted = fold(name)
    names = {
        c["id"]: [fold(c["id"]), fold(c["name"]), *map(fold, c.get("aliases") or [])]
        for c in fields.companies()
    }
    exact = [key for key, options in names.items() if wanted in options]
    partial = [key for key, options in names.items() if any(option.startswith(wanted) for option in options)]
    return next(iter(exact or partial), None)


def _headcount_lines(label: CompanyLabel) -> list[str]:
    """Each number with the page that states it."""
    item = label.headcount
    if item is None:
        return ["  Not collected for this company."]
    total = f"{item.headcount:,} people" if item.headcount is not None else "Total not stated"
    lines = [f"  {total} on {item.period_end}", f"    {item.source_url}"]
    if item.net_change is None:
        lines.append("  Net change not stated")
    else:
        lines += [f"  Net change in the quarter: {item.net_change:+,}", f"    {item.net_change_source_url}"]
    if item.freshers_hired is not None:
        lines += [f"  Freshers hired: {item.freshers_hired:,}", f"    {item.freshers_hired_source_url}"]
    if item.conflict:
        lines.append("  Sources disagree; the company's own document is preferred where there is one.")
    return lines


def _openings_line(label: CompanyLabel) -> str:
    if label.open_roles_now is not None:
        return f"Open {fields.word()} roles: {label.open_roles_now} on {label.open_roles_date}"
    if label.coverage != "board":
        return f"Open {fields.word()} roles: not visible to us (no public job board found)"
    return f"Open {fields.word()} roles: not known yet (see Why)"


def company_text(connection: duckdb.DuckDBPyConnection, name: str, today: date) -> str | None:
    """Everything known about one company, with sources. None when it is not on the watchlist."""
    company_id = find_company(name)
    if company_id is None:
        return None
    label = company_label(connection, company_id, today)
    lines = [label.name, f"Label: {label.label}", f"Why: {label.reason}", _openings_line(label)]
    if label.roles_opening:
        lines.append("Opening: " + ", ".join(f"{role} ({count})" for role, count in label.roles_opening))
    if label.teams_cut:
        lines.append("Teams cut: " + ", ".join(label.teams_cut))
    lines += ["Headcount:", *_headcount_lines(label), "Recent events:"]
    for event in label.evidence:
        headline = event.headline or event.type.replace("_", " ")
        lines.append(
            f"  {event.date}  {event.type.replace('_', ' ')} [{event.confidence}] {headline}\n    {event.source_url}"
        )
    if not label.evidence:
        lines.append("  None found in the last 90 days.")
    return "\n".join(lines)
