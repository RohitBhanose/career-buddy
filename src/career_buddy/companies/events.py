"""Merge candidate events from many articles, rate the evidence, and store `company_events`.

`build_events` recomputes every news event from the stored articles each time, so a better rule
also removes what the old rule got wrong. Hand-checked corrections are applied last, from
`data/curated/events.yaml`, and each of them carries a source URL.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date
from typing import Any
from urllib.parse import urlsplit

import yaml
from rapidfuzz import fuzz

from career_buddy import config, fields
from career_buddy.companies.extract import Candidate, Watchlist, extract
from career_buddy.models import EVENT_TYPES
from career_buddy.storage.store import Store
from career_buddy.text import normalise_title, safe_url, short_hash, slugify

MERGE_DAYS = 14
SIMILAR_PEOPLE_RATIO = 1.25
SIMILAR_PERCENT_POINTS = 2.0
SAME_TITLE_SCORE = 90.0
CORRECTION_DAYS = 3
WARN_PARTITION = "warn"  # written by sources/warn.py, never touched here

_WIRES = re.compile(r"\b(PTI|Reuters|IANS|Bloomberg|ANI|AFP)\b")
_WIRE_DOMAINS = {"reuters.com": "reuters", "bloomberg.com": "bloomberg", "ptinews.com": "pti"}


# --- Confidence -----------------------------------------------------------------------------------


def _wire(candidate: Candidate) -> str | None:
    match = _WIRES.search(candidate.headline)
    return match.group(1).lower() if match else _WIRE_DOMAINS.get(candidate.domain)


def independent_origins(candidates: list[Candidate]) -> int:
    """How many separate sources there are. Copies of one story or wire report count once."""
    origins: list[tuple[str, list[str]]] = []  # (domain or wire, headlines it published)
    for item in candidates:
        key = f"wire:{_wire(item)}" if _wire(item) else item.domain
        title = normalise_title(item.headline)
        for origin, titles in origins:
            if origin == key or any(fuzz.token_sort_ratio(title, t) >= SAME_TITLE_SCORE for t in titles):
                titles.append(title)
                break
        else:
            origins.append((key, [title]))
    return len(origins)


def is_official(candidate: Candidate, official_domains: dict[str, list[str]]) -> bool:
    """True when the article is the company's own statement."""
    if candidate.source == f"newsroom:{candidate.company_id}":
        return True
    return any(
        candidate.domain == domain or candidate.domain.endswith("." + domain)
        for domain in official_domains.get(candidate.company_id, [])
    )


def confidence(candidates: list[Candidate], official_domains: dict[str, list[str]] | None = None) -> str:
    """confirmed: the company itself. reported: two independent sources. Otherwise unconfirmed."""
    if any(is_official(c, official_domains or {}) for c in candidates):
        return "confirmed"
    return "reported" if independent_origins(candidates) >= 2 else "unconfirmed"


# --- Merging --------------------------------------------------------------------------------------


def _similar_numbers(cluster: list[Candidate], new: Candidate) -> bool:
    for old in cluster:
        if new.local != old.local and _is_share(new, old):
            continue  # "95 of them in Washington" is part of the total, not a disagreement
        if new.people_low and old.people_low:
            gap = max(new.people_low, old.people_low) / min(new.people_high, old.people_high)
            if gap > SIMILAR_PEOPLE_RATIO:
                return False
        if new.percent and old.percent and abs(new.percent - old.percent) > SIMILAR_PERCENT_POINTS:
            return False
    return True


def _is_share(a: Candidate, b: Candidate) -> bool:
    """Whether the state-only number of one fits inside the company-wide number of the other."""
    part, total = (a, b) if a.local else (b, a)
    return not part.people_low or not total.people_low or part.people_high <= total.people_high


def _belongs(cluster: list[Candidate], new: Candidate) -> bool:
    countries = {c.country for c in [*cluster, new] if c.country}
    close = (new.date - cluster[0].date).days <= MERGE_DAYS
    return close and len(countries) <= 1 and _similar_numbers(cluster, new)


def cluster_candidates(candidates: Iterable[Candidate]) -> list[list[Candidate]]:
    """Group articles about the same event: same company and type, close dates, similar numbers."""
    clusters: dict[tuple[str, str], list[list[Candidate]]] = defaultdict(list)
    for item in sorted(candidates, key=lambda c: (c.company_id, c.type, c.date, c.url)):
        existing = clusters[(item.company_id, item.type)]
        for cluster in existing:
            if _belongs(cluster, item):
                cluster.append(item)
                break
        else:
            existing.append([item])
    return [cluster for group in clusters.values() for cluster in group]


def _best_supported(candidates: list[Candidate], value) -> Any:
    """The value the most independent sources state, or None on a tie. Never an average."""
    stated: dict[Any, list[Candidate]] = defaultdict(list)
    for item in candidates:
        if value(item) is not None:
            stated[value(item)].append(item)
    support = Counter({key: independent_origins(items) for key, items in stated.items()})
    top = support.most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _event_row(cluster: list[Candidate], official_domains: dict[str, list[str]]) -> dict[str, Any]:
    first = cluster[0]  # earliest, so the id does not change when later articles arrive
    best = min(
        cluster,
        key=lambda c: (not is_official(c, official_domains), c.people_low is None, c.date, c.url),
    )
    # Company-wide figures beat one state's share of them.
    counted = [c for c in cluster if c.people_low and not c.local] or [c for c in cluster if c.people_low]
    lows = [c.people_low for c in counted]
    highs = [c.people_high for c in counted]
    return {
        "event_id": short_hash(first.company_id, first.type, first.date.isoformat(), first.url),
        "company_id": first.company_id,
        "company_name": first.company_name,
        "type": first.type,
        "date": first.date,
        "people": _best_supported(counted, lambda c: c.people),
        "people_low": min(lows, default=None),
        "people_high": max(highs, default=None),
        "percent": _best_supported(cluster, lambda c: c.percent),
        "team": None,
        "country": next((c.country for c in cluster if c.country), None),
        "stated_reason": next((c.stated_reason for c in [best, *cluster] if c.stated_reason), None),
        "headline": best.headline,
        "source_url": best.url,
        "source_domain": best.domain,
        "source_urls": _unique(c.url for c in cluster),
        "source_domains": _unique(c.domain for c in cluster),
        "confidence": confidence(cluster, official_domains),
        "method": "rules",
    }


def merge(
    candidates: Iterable[Candidate], official_domains: dict[str, list[str]] | None = None
) -> list[dict[str, Any]]:
    """One `company_events` row per event."""
    rows = [_event_row(c, official_domains or {}) for c in cluster_candidates(candidates)]
    return sorted(rows, key=lambda r: (r["date"], r["company_id"], r["type"], r["event_id"]))


# --- Hand-checked corrections ---------------------------------------------------------------------


def load_corrections() -> list[dict[str, Any]]:
    path = config.data_dir() / "curated" / "events.yaml"
    if not path.exists():
        return []
    entries = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("corrections", [])
    entries = [entry for entry in entries if entry.get("pack", fields.DEFAULT) == fields.active()]
    for entry in entries:
        if entry.get("action") not in {"add", "fix", "drop"} or not safe_url(entry.get("source_url")):
            raise ValueError(f"curated correction needs an action and a source_url: {entry}")
        if entry["action"] == "add" and entry.get("type") not in EVENT_TYPES:
            raise ValueError(f"curated event has unknown type: {entry}")
    return entries


def _matches(row: dict[str, Any], entry: dict[str, Any]) -> bool:
    if entry.get("event_id"):
        return row["event_id"] == entry["event_id"]
    return (
        row["company_id"] == entry["company_id"]
        and row["type"] == entry["type"]
        and abs((row["date"] - entry["date"]).days) <= CORRECTION_DAYS
    )


def _domain(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def _curated_row(entry: dict[str, Any]) -> dict[str, Any]:
    urls = _unique([entry["source_url"], *entry.get("source_urls", [])])
    domains = _unique(_domain(url) for url in urls)
    company_id = entry.get("company_id") or slugify(entry["company_name"])
    people = entry.get("people")
    if entry.get("official"):
        level = "confirmed"
    else:
        level = "reported" if len(domains) >= 2 and not entry.get("same_wire") else "unconfirmed"
    return {
        "event_id": short_hash(company_id, entry["type"], entry["date"].isoformat(), urls[0]),
        "company_id": company_id,
        "company_name": entry["company_name"],
        "type": entry["type"],
        "date": entry["date"],
        "people": people,
        "people_low": entry.get("people_low", people),
        "people_high": entry.get("people_high", people),
        "percent": entry.get("percent"),
        "team": entry.get("team"),
        "country": entry.get("country"),
        "stated_reason": entry.get("stated_reason"),
        "headline": entry.get("headline"),
        "source_url": urls[0],
        "source_domain": domains[0],
        "source_urls": urls,
        "source_domains": domains,
        "confidence": level,
        "method": "curated",
    }


def _same_event(row: dict[str, Any], curated: dict[str, Any]) -> bool:
    """Whether a rule-made row reports the same event as a hand-written one."""
    if (row["company_id"], row["type"]) != (curated["company_id"], curated["type"]):
        return False
    if abs((row["date"] - curated["date"]).days) > MERGE_DAYS:
        return False
    if row["country"] and curated["country"] and row["country"] != curated["country"]:
        return False
    if row["people_low"] and curated["people_low"]:
        gap = max(row["people_low"], curated["people_low"]) / min(row["people_high"], curated["people_high"])
        return gap <= SIMILAR_PEOPLE_RATIO
    return True


def _add(rows: list[dict[str, Any]], entry: dict[str, Any]) -> list[dict[str, Any]]:
    new = _curated_row(entry)
    twins = [row for row in rows if _same_event(row, new)]
    for twin in twins:
        new["source_urls"] = _unique([*new["source_urls"], *twin["source_urls"]])
        new["source_domains"] = _unique([*new["source_domains"], *twin["source_domains"]])
        if twin["confidence"] == "confirmed":
            new["confidence"] = "confirmed"
        elif new["confidence"] == "unconfirmed" and twin["confidence"] == "reported":
            new["confidence"] = "reported"
    return [row for row in rows if row not in twins] + [new]


def apply_corrections(rows: list[dict[str, Any]], entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop, fix and add rows as the curated file says, in file order."""
    for entry in entries:
        if entry["action"] == "drop":
            rows = [row for row in rows if not _matches(row, entry)]
        elif entry["action"] == "fix":
            rows = [
                row | entry["set"] | {"method": f"{row['method']}+checked"} if _matches(row, entry) else row
                for row in rows
            ]
        else:
            rows = _add(rows, entry)
    return rows


# --- Building the table ---------------------------------------------------------------------------


def _news_config() -> dict[str, Any]:
    return fields.load("news")


def candidates_from_articles(articles: Iterable[dict[str, Any]], watchlist: Watchlist) -> list[Candidate]:
    """Run the rules over stored articles. Only sources about my field may name companies off the watchlist."""
    general = {feed["name"] for feed in _news_config()["feeds"] if not feed.get("in_field", True)}
    found: list[Candidate] = []
    for article in articles:
        query = article["query"] or ""
        found += extract(
            article["title"], article["domain"], article["seen_at"], article["url"],
            watchlist=watchlist, source=article["source"] or "",
            outsiders=query not in general and not query.startswith("watch_"),
        )  # fmt: skip
    return found


def build_events(store: Store, today: date) -> int:
    """Rebuild every news event from the articles and corrections. Safe to run any number of times."""
    articles = [a for a in store.read("articles") if a["seen_at"].date() <= today]
    candidates = candidates_from_articles(articles, Watchlist(fields.companies()))
    rows = merge(candidates, _news_config().get("official_domains", {}))
    rows = apply_corrections(rows, load_corrections())
    rows = [row for row in rows if row["date"] <= today]

    months: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        months[row["date"].strftime("%Y-%m")].append(row)
    stale = set(store.partitions("company_events")) - set(months) - {WARN_PARTITION}
    for name in sorted(stale):
        store.write("company_events", name, [])
    for name, month_rows in sorted(months.items()):
        store.write("company_events", name, month_rows)
    return len(rows)
