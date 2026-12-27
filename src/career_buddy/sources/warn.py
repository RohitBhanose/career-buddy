"""US layoff notices from the CanaryWhistle WARN dataset on Hugging Face (CC BY 4.0).

Credit: CanaryWhistle, https://huggingface.co/datasets/CanaryWhistle/us-warn-layoffs.
The dataset covers the United States only, lags behind, and does not include every state.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from datetime import date, timedelta
from typing import Any

from career_buddy import config, runlog
from career_buddy.companies.events import WARN_PARTITION, apply_corrections, load_corrections
from career_buddy.http import PoliteClient
from career_buddy.storage.store import Store
from career_buddy.text import fold, safe_url, short_hash

REPO = "CanaryWhistle/us-warn-layoffs"
API_URL = f"https://huggingface.co/api/datasets/{REPO}"
DATASET_PAGE = f"https://huggingface.co/datasets/{REPO}"
HISTORY_DAYS = 730
MERGE_DAYS = 14

_LEGAL_SUFFIX = re.compile(
    r"[,.]?\s+(?:inc|llc|l\.l\.c|ltd|limited|corp|corporation|company|co|plc|lp|pbc)\.?$", re.I
)
# Sites are written as "Amazon (SAN 13)", "Amazon - MAB1" or "Amazon LAX10".
_SITE_CODE = re.compile(
    r"\s*\([^)]*\)|\s*-\s*(?:\d[\w ]*|[A-Z]{3}\s?\d{0,3}(?: facility)?)$|\s+[A-Z]{3}\s?\d{1,3}$"
)


def employer_key(name: str) -> str:
    """Employer name without site codes and legal endings, for an exact comparison."""
    text = _SITE_CODE.sub("", " ".join(name.split()))
    while (shorter := _LEGAL_SUFFIX.sub("", text).rstrip(" ,.")) != text:
        text = shorter
    return fold(text)


def employer_index(companies: list[dict[str, Any]], extra: dict[str, list[str]]) -> dict[str, dict[str, Any]]:
    """Employer key to company. `extra` lists legal names that differ from the everyday name."""
    index: dict[str, dict[str, Any]] = {}
    for company in companies:
        names = [company["name"], *(company.get("aliases") or []), *extra.get(company["id"], [])]
        for name in names:
            index[employer_key(str(name))] = company
    return index


def parse_notices(text: str, index: dict[str, dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Recent notices whose employer is exactly a watchlist company. Identical rows count once."""
    oldest = today - timedelta(days=HISTORY_DAYS)
    notices: dict[tuple, dict[str, Any]] = {}
    for row in csv.DictReader(io.StringIO(text)):
        company = index.get(employer_key(row["employer"]))
        try:
            noticed = date.fromisoformat(row["notice_date"])
            workers = int(row["employees"])
        except ValueError:
            continue
        if not company or not oldest <= noticed <= today or workers <= 0:
            continue
        key = (row["employer"], row["state"], row["city"], noticed, row["effective_date"], workers)
        url = safe_url(row.get("official_filing_url"))
        notices[key] = {
            "company": company, "date": noticed, "people": workers, "state": row["state"],
            "url": None if url and "canarywhistle.com" in url else url,
        }  # fmt: skip
    return list(notices.values())


def _cluster(notices: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """One company's notices filed within 14 days of the first are one round of layoffs."""
    clusters: list[list[dict[str, Any]]] = []
    for notice in sorted(notices, key=lambda n: (n["company"]["id"], n["date"], n["state"], n["people"])):
        current = clusters[-1] if clusters else None
        if (
            current
            and current[0]["company"]["id"] == notice["company"]["id"]
            and (notice["date"] - current[0]["date"]).days <= MERGE_DAYS
        ):
            current.append(notice)
        else:
            clusters.append([notice])
    return clusters


def to_event(cluster: list[dict[str, Any]]) -> dict[str, Any]:
    """Workers are summed: each notice is a separate filing for its own site or group of staff."""
    company, first = cluster[0]["company"], cluster[0]["date"]
    total = sum(n["people"] for n in cluster)
    states = Counter()
    for notice in cluster:
        states[notice["state"]] += notice["people"]
    by_size = [state for state, _ in states.most_common()]
    state_pages = [
        n["url"] for state in by_size for n in cluster if n["state"] == state and n["url"] is not None
    ]
    urls = list(dict.fromkeys([*state_pages, DATASET_PAGE]))
    domains = list(dict.fromkeys(url.split("/")[2].removeprefix("www.") for url in urls))
    filings = f"{len(cluster)} filing{'s' if len(cluster) > 1 else ''}"
    return {
        "event_id": short_hash("warn", company["id"], first.isoformat()),
        "company_id": company["id"], "company_name": company["name"], "type": "layoff", "date": first,
        "people": total, "people_low": total, "people_high": total, "percent": None, "team": None,
        "country": "US", "stated_reason": None,
        "headline": f"US WARN notices: {company['name']}, {total:,} workers, {filings} in {', '.join(by_size)}",
        "source_url": urls[0], "source_domain": domains[0], "source_urls": urls, "source_domains": domains,
        "confidence": "confirmed", "method": "warn",
    }  # fmt: skip


def build_rows(text: str, companies: list[dict], extra: dict, today: date) -> list[dict[str, Any]]:
    notices = parse_notices(text, employer_index(companies, extra), today)
    return [to_event(cluster) for cluster in _cluster(notices)]


def csv_url(client: PoliteClient) -> str:
    """The current data file, read from the repository listing."""
    files = [item["rfilename"] for item in client.get_json(API_URL)["siblings"]]
    name = next(name for name in files if name.endswith(".csv"))
    return f"{DATASET_PAGE}/resolve/main/{name}"


def collect(store: Store, client: PoliteClient, today: date) -> int:
    """Download the notices and rewrite the `warn` partition. Returns the number of events."""
    count = 0
    with runlog.record("warn", store) as run:
        text = client.get(csv_url(client)).content.decode("utf-8", errors="replace")
        extra = config.load_yaml("news").get("warn_names", {})
        rows = build_rows(text, config.companies(), extra, today)
        fixes = [entry for entry in load_corrections() if entry["action"] != "add"]
        rows = apply_corrections(rows, fixes)
        count = run.rows = store.write("company_events", WARN_PARTITION, rows)
    return count
