"""Fetch every company job board and save what came back.

Boards are fetched in parallel (the shared client still spaces out requests to each host) and
saved one at a time, because Parquet files must not be written from several threads.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from career_buddy import runlog
from career_buddy.http import PoliteClient
from career_buddy.ingest import Ingest, Saved
from career_buddy.sources.boards import adapters, iter_board_companies
from career_buddy.storage.store import Store

WORKERS = 6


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
