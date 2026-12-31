"""Find the same job reported by two different sources."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import duckdb
from rapidfuzz import fuzz

from career_buddy.text import clean_url, fold, normalise_title

# Direct company boards are preferred over lists that point at them.
SOURCE_PRIORITY = {"greenhouse": 0, "lever": 0, "ashby": 0, "smartrecruiters": 0, "recruitee": 0,
                   "workable": 0, "jobfeed": 0, "keka": 0, "himalayas": 1, "student_list": 2, "hackernews_jobs": 2,
                   "adzuna": 3, "email": 4}  # fmt: skip
TITLE_MIN, LOCATION_MIN, DESCRIPTION_MIN = 90.0, 60.0, 70.0


def _location_matches(a: str | None, b: str | None) -> bool:
    """Missing locations count as compatible; otherwise most words of the shorter must match."""
    left, right = fold(a), fold(b)
    return not left or not right or fuzz.token_set_ratio(left, right) >= LOCATION_MIN


def similarity(a: dict[str, Any], b: dict[str, Any]) -> float | None:
    """Return a 0-100 score when two postings look like the same job, else None."""
    if a["title"] == b["title"] and clean_url(a["url"]).rstrip("/") == clean_url(b["url"]).rstrip("/"):
        return 100.0
    title = fuzz.token_sort_ratio(normalise_title(a["title"]), normalise_title(b["title"]))
    if title < TITLE_MIN or not _location_matches(a["location"], b["location"]):
        return None
    if a["description"] and b["description"]:
        body = fuzz.token_set_ratio(a["description"][:2000], b["description"][:2000])
        return None if body < DESCRIPTION_MIN else (title + body) / 2
    return title


def find_duplicates(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Pair postings of one company that came from different sources.

    Two postings from the same source are never merged: a company that lists one title three
    times on its own board really has three openings.
    """
    cursor = connection.execute(
        """SELECT job_id, company_id, source, title, location, description, url FROM jobs
           WHERE company_id IN (SELECT company_id FROM jobs GROUP BY company_id HAVING count(DISTINCT source) > 1)
             AND source <> 'manual'  -- what I add myself always stays in view
           ORDER BY job_id"""
    )
    names = [column[0] for column in cursor.description]
    by_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for values in cursor.fetchall():
        row = dict(zip(names, values, strict=True))
        by_company[row["company_id"]].append(row)

    found: list[dict[str, Any]] = []
    for rows in by_company.values():
        rows.sort(key=lambda r: (SOURCE_PRIORITY.get(r["source"], 9), r["job_id"]))
        used: set[str] = set()  # each original absorbs at most one copy per source
        for index, row in enumerate(rows):
            best: tuple[float, str] | None = None
            for original in rows[:index]:
                if original["source"] == row["source"] or f"{original['job_id']}|{row['source']}" in used:
                    continue
                score = similarity(original, row)
                if score is not None and (best is None or score > best[0]):
                    best = (score, original["job_id"])
            if best:
                used.add(f"{best[1]}|{row['source']}")
                found.append(
                    {"job_id": row["job_id"], "duplicate_of": best[1], "similarity": round(best[0], 1)}
                )
    return sorted(found, key=lambda r: r["job_id"])
