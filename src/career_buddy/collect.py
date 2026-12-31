"""Fetch every company job board and save what came back.

Boards are fetched in parallel (the shared client still spaces out requests to each host) and
saved one at a time, because Parquet files must not be written from several threads.
"""

from __future__ import annotations

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from career_buddy import directory, runlog
from career_buddy.http import PoliteClient
from career_buddy.ingest import Ingest, Saved
from career_buddy.models import FetchResult
from career_buddy.sources.boards import adapters, feed_of, iter_board_companies
from career_buddy.storage.store import Store

WORKERS = 6
QUICK = ("keka",)  # the providers of `directory` that are read before the first jobs are shown


def collect_boards(
    store: Store | None = None,
    client: PoliteClient | None = None,
    now: datetime | None = None,
    only: list[str] | None = None,
) -> list[Saved]:
    """Collect all boards, or just the company ids in `only`. Each company is logged in `runs`."""
    store = store or Store()
    companies = [c for c in iter_board_companies() if only is None or c["id"] in only]
    providers = adapters()
    own_client = client is None
    client = client or PoliteClient()
    saved: list[Saved] = []
    try:
        with Ingest(store, now) as ingest, ThreadPoolExecutor(WORKERS) as pool:
            futures = {}
            for company in companies:
                adapter = providers.get(company["board"]["provider"])
                if adapter:
                    future = pool.submit(adapter.fetch, company, client, ingest.known_ids(company["id"]))
                else:
                    future = pool.submit(_unknown_provider, company)
                futures[future] = company
            for future in as_completed(futures):
                company = futures[future]
                with runlog.record(f"board:{company['id']}", store) as run:
                    result = future.result()
                    outcome = ingest.save(company["id"], company["board"]["provider"], result)
                    saved.append(outcome)
                    run.rows = outcome.open_jobs
                    if not outcome.fetch_ok:
                        run.status, run.error = "failed", outcome.note
                    elif result.rejected:
                        run.status, run.error = "partial", f"{result.rejected} rows could not be read"
    finally:
        if own_client:
            client.close()
    return sorted(saved, key=lambda s: s.feed_id)


def _unknown_provider(company: dict):
    raise ValueError(f"no adapter for provider {company['board']['provider']!r}")


def _in_india(company: dict, client: PoliteClient, known_ids: set[str], now: datetime) -> FetchResult:
    """The posts of one board outside the watchlist that are in India and not older than a year."""
    company = company | {"board": company["board"] | {"since": now - directory.OLDEST}}
    result = adapters()[company["board"]["provider"]].fetch(company, client, known_ids)
    if not result.ok and result.status in directory.GONE:
        # The company closed its board. Like any empty list, it closes a job only when the next day agrees.
        return FetchResult(ok=True)
    result.jobs = [
        job for job in result.jobs if job.country == "IN" and directory.is_current(job.posted_at, now)
    ]
    return result


def collect_directory(
    store: Store, client: PoliteClient, now: datetime, name: str, providers: Iterable[str]
) -> list[Saved]:
    """Collect the boards of `config/boards_india.csv` for some providers.

    There are hundreds, so they share one line in `runs`; each still has its own snapshot.
    """
    saved: list[Saved] = []
    failures: list[str] = []
    rejected = 0
    with runlog.record(name, store) as run, Ingest(store, now) as ingest:
        # Each provider has its own workers, because each has its own waiting time between calls.
        groups: dict[str, list[dict]] = {}
        for company in directory.companies(providers):
            groups.setdefault(company["board"]["provider"], []).append(company)
        pools = [ThreadPoolExecutor(WORKERS) for _ in groups]
        try:
            futures = {
                pool.submit(_in_india, company, client, ingest.known_ids(feed_of(company)), now): company
                for pool, group in zip(pools, groups.values(), strict=True)
                for company in group
            }
            for future in as_completed(futures):
                company = futures[future]
                result = future.result()
                outcome = ingest.save(feed_of(company), company["board"]["provider"], result)
                saved.append(outcome)
                rejected += result.rejected
                if not outcome.fetch_ok:
                    failures.append(f"{feed_of(company)}: {outcome.note}")
        finally:
            for pool in pools:
                pool.shutdown(cancel_futures=True)
        run.rows = sum(outcome.open_jobs for outcome in saved)
        if not saved:
            run.status, run.error = "skipped", "no boards of this kind in config/boards_india.csv"
        elif failures or rejected:
            run.status = "failed" if len(failures) == len(saved) else "partial"
            run.error = f"{len(failures)} of {len(saved)} boards failed, {rejected} rows unreadable"
            run.error += f"; first: {failures[0]}"[:300] if failures else ""
    return saved
