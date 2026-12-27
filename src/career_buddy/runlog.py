"""Record every attempt to use a source in the `runs` table, including failures."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from career_buddy import clock
from career_buddy.storage.store import Store


@dataclass
class Run:
    """Set `rows` (and `status`/`error` for partial results) inside a `record` block."""

    source: str
    rows: int = 0
    status: str = "ok"  # ok | partial | failed | skipped
    error: str | None = None


@contextmanager
def record(source: str, store: Store | None = None, *, swallow: bool = True) -> Iterator[Run]:
    """Log a run. With `swallow`, an exception is recorded as a failure instead of stopping the rest."""
    store, run, started = store or Store(), Run(source), clock.utcnow()
    try:
        yield run
    except Exception as exc:
        run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        if not swallow:
            raise
    finally:
        store.upsert("runs", started.date(), [{
            "run_id": uuid.uuid4().hex[:12], "source": source, "started_at": started,
            "finished_at": clock.utcnow(), "status": run.status, "rows": run.rows, "error": run.error,
        }])  # fmt: skip
