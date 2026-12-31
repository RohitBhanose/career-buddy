"""Company boards beyond the watchlist: every public board I know of that had a posting in India.

`config/boards_india.csv` is written by `scan`. The addresses come from the StoreSignal ATS job boards
directory (https://github.com/storesignalhq/ats-job-boards, CC BY 4.0) and from a file of my own. Each one was
asked through the official posting API, and only boards that named India are kept. Only their posts in India
are collected, and none older than a year: some boards were left behind with thousands of posts from 2015 to 2017.
These companies are not on the watchlist: they get no label and are not searched in the news.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from collections import defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from career_buddy import clock, config
from career_buddy.geo import parse_location
from career_buddy.http import FetchError, PoliteClient

log = logging.getLogger(__name__)

LIST_URL = "https://raw.githubusercontent.com/storesignalhq/ats-job-boards/main/boards.csv"
CREDIT = "StoreSignal ATS job boards directory (https://github.com/storesignalhq/ats-job-boards), CC BY 4.0"
# Workable is left out: its API wants six seconds between calls and few of its boards name India.
# BambooHR and Breezy are left out because their terms do not allow reading by programs.
SCANNED = ("greenhouse", "lever", "ashby", "smartrecruiters")
COLUMNS = ("provider", "id", "name", "in_india", "checked")
GONE = {404, 410}
SAVE_EVERY = 100
OLDEST = timedelta(days=365)


@dataclass(frozen=True)
class Board:
    provider: str
    id: str
    name: str
    in_india: int  # postings in India of the last year, on the day it was checked
    checked: str


def path() -> Path:
    return config.home() / "config" / "boards_india.csv"


def read(file: Path | None = None) -> list[Board]:
    file = file or path()
    if not file.exists():
        return []
    lines = [line for line in file.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    return [Board(**row | {"in_india": int(row["in_india"])}) for row in csv.DictReader(lines)]


def write(boards: Iterable[Board], file: Path | None = None) -> None:
    text = io.StringIO()
    text.write(f"# Written by `buddy boards scan`. Addresses mostly from the {CREDIT}.\n")
    sheet = csv.DictWriter(text, COLUMNS, lineterminator="\n")
    sheet.writeheader()
    sheet.writerows(asdict(board) for board in sorted(boards, key=lambda b: (b.provider, b.id.lower())))
    config.replace_text(file or path(), text.getvalue())


def companies(providers: Iterable[str] | None = None) -> Iterator[dict[str, Any]]:
    """The boards in the shape the adapters take, without those already on my watchlist.

    `feed` is the board's own name, because two companies here can have the same company id.
    """
    from career_buddy import fields
    from career_buddy.sources.student_list import company_id_for, watchlist_names

    watched = fields.companies()
    known = {(c["board"]["provider"], str(c["board"]["id"]).lower()) for c in watched if c.get("board")}
    taken = {company["id"] for company in watched}
    names = watchlist_names()
    for board in read():
        if (board.provider, board.id.lower()) in known:
            continue
        feed = board.id if board.id not in taken else f"{board.id}-{board.provider}"
        taken.add(feed)
        if providers is not None and board.provider not in providers:
            continue
        place = {"filter": {"country": "in"}} if board.provider == "smartrecruiters" else {}
        yield {
            "id": company_id_for(board.name, names), "feed": feed, "name": board.name,
            "board": {"provider": board.provider, "id": board.id, **place},
        }  # fmt: skip


# --- Checking the boards ----------------------------------------------------------------------------


def is_current(posted: datetime | None, now: datetime) -> bool:
    """Whether a post is young enough to believe. One without a date gets the benefit of the doubt."""
    return posted is None or posted >= now - OLDEST


def count_in_india(provider: str, board: str, client: PoliteClient, now: datetime | None = None) -> int:
    """How many current postings of a board are in India. Raises when the board does not answer as expected."""
    from career_buddy.sources.boards import adapters
    from career_buddy.sources.smartrecruiters import SmartRecruiters

    now = now or clock.utcnow()

    if provider == "greenhouse":  # without the texts, which makes the answer ten times smaller
        rows = client.get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", attempts=2)["jobs"]
        return sum(
            parse_location((row.get("location") or {}).get("name"))[0] == "IN"
            and is_current(clock.to_utc_naive(row.get("first_published")), now)
            for row in rows
        )
    if provider == "smartrecruiters":
        url = f"https://api.smartrecruiters.com/v1/companies/{board}/postings"
        return len(SmartRecruiters().list_postings(url, {"country": "in"}, client, now - OLDEST))
    company = {"id": "scan", "name": "scan", "board": {"provider": provider, "id": board}}
    result = adapters()[provider].fetch(company, client, set())
    if not result.ok:
        raise FetchError(board, result.status, result.error or "no answer")
    return sum(job.country == "IN" and is_current(job.posted_at, now) for job in result.jobs)


def _progress(day: date) -> Path:
    return config.cache_dir() / "directory" / f"scan-{day:%Y-%m}.json"


def _name(board: str, given: str | None) -> str:
    """The company's name, or the board's own name in a readable form when the list has none."""
    return " ".join((given or "").split()) or board.replace("-", " ").replace("_", " ").title()


def scan(
    candidates: Iterable[tuple[str, str, str]],
    client: PoliteClient,
    today: date | None = None,
    workers: int = 4,
) -> dict[str, int]:
    """Ask every board that was not asked this month and add those with a posting in India.

    It can be stopped at any time and goes on where it was. No board is ever taken out: its last posts could then
    never be marked closed.
    """
    today = today or clock.today_utc()
    file = _progress(today)
    done: dict[str, Any] = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    names, waiting = {}, defaultdict(list)
    for provider, board, given in candidates:
        key = f"{provider}:{board}"
        names[key] = _name(board, given)
        if key not in done:
            waiting[provider].append(board)

    def ask(provider: str, board: str) -> int | str:
        try:
            return count_in_india(provider, board, client)
        except FetchError as error:
            return "gone" if error.status in GONE else f"failed: {error.detail}"[:120]
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            return f"failed: {type(error).__name__}"

    def save() -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        config.replace_text(file, json.dumps(done))
        boards = {(b.provider, b.id): b for b in read()}
        for key, answer in done.items():
            provider, _, board = key.partition(":")
            if isinstance(answer, int) and answer and key in names:
                boards[provider, board] = Board(provider, board, names[key], answer, today.isoformat())
        write(boards.values())

    # Every provider has its own workers, so a slow one never holds up the others.
    pools = {provider: ThreadPoolExecutor(workers) for provider in waiting}
    try:
        futures = {
            pools[provider].submit(ask, provider, board): f"{provider}:{board}"
            for provider, boards in waiting.items()
            for board in boards
        }
        for number, future in enumerate(as_completed(futures), 1):
            answer = future.result()
            if not str(answer).startswith("failed"):  # what failed is asked again next time
                done[futures[future]] = answer
            if number % SAVE_EVERY == 0:
                save()
                log.info("%s of %s boards asked", number, len(futures))
    finally:
        for pool in pools.values():
            pool.shutdown(cancel_futures=True)
        save()
    kept = read()
    return {"asked": len(done), "boards": len(kept), "in_india": sum(board.in_india for board in kept)}


def candidates(client: PoliteClient, extra: Path | None = None) -> list[tuple[str, str, str]]:
    """(provider, board, company name) of the open list and of my own file with the columns provider, id, name."""
    rows = csv.DictReader(io.StringIO(client.get(LIST_URL).text))
    found = [(row["ats"], row["slug"], row["company_name"]) for row in rows if row["ats"] in SCANNED]
    if extra:
        mine = csv.DictReader(io.StringIO(extra.read_text(encoding="utf-8")))
        found = [(row["provider"], row["id"], row.get("name") or "") for row in mine] + found
    return found
