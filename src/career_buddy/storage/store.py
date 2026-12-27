"""Read and write the Parquet files in `data/`."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

from career_buddy import clock, config
from career_buddy.storage.schema import TABLES

log = logging.getLogger(__name__)
_PARTITION_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


@retry(
    retry=retry_if_exception_type(PermissionError),
    stop=stop_after_attempt(8),
    wait=wait_fixed(0.25),
    reraise=True,
)
def replace_file(temporary: Path, path: Path) -> None:
    """Windows refuses to replace a file while another program is reading it, so try for two seconds."""
    os.replace(temporary, path)


class FrozenPartitionError(Exception):
    """Raised when code tries to rewrite history that cannot be recreated."""


class Store:
    """All Parquet access goes through here so that keys and frozen dates are enforced."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else config.data_dir()

    def folder(self, table: str) -> Path:
        return self.root / TABLES[table].name

    def path(self, table: str, partition: str | date) -> Path:
        name = partition.isoformat() if isinstance(partition, date) else partition
        if not _PARTITION_NAME.match(name):
            raise ValueError(f"bad partition name {name!r}")
        return self.folder(table) / f"{name}.parquet"

    def partitions(self, table: str) -> list[str]:
        return sorted(p.stem for p in self.folder(table).glob("*.parquet"))

    def read(self, table: str, partition: str | date | None = None) -> list[dict[str, Any]]:
        """Rows of one partition, or of the whole table when `partition` is None."""
        names = [partition] if partition is not None else self.partitions(table)
        rows: list[dict[str, Any]] = []
        for name in names:
            path = self.path(table, name)
            if path.exists():
                rows.extend(pq.read_table(path, schema=TABLES[table].schema).to_pylist())
        return rows

    def write(self, table: str, partition: str | date, rows: Iterable[dict[str, Any]]) -> int:
        """Replace one partition. Rows are de-duplicated by key (last wins) and sorted.

        Unknown columns raise an error rather than being dropped silently.
        """
        spec = TABLES[table]
        self._check_not_frozen(table, partition)
        unique: dict[tuple, dict[str, Any]] = {}
        for row in rows:
            extra = set(row) - set(spec.schema.names)
            if extra:
                raise ValueError(f"{table}: unknown columns {sorted(extra)}")
            key = tuple(row.get(k) for k in spec.key)
            if any(part is None for part in key):
                raise ValueError(f"{table}: key {spec.key} has an empty part in {key}")
            unique[key] = row
        ordered = [unique[key] for key in sorted(unique, key=lambda k: tuple(str(part) for part in k))]
        arrow = pa.Table.from_pylist(ordered, schema=spec.schema)
        path = self.path(table, partition)
        if path.exists() and pq.read_table(path, schema=spec.schema).equals(arrow):
            return len(ordered)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")  # unique, so two processes never share it
        pq.write_table(arrow, temporary, compression="zstd", compression_level=12)
        replace_file(temporary, path)
        return len(ordered)

    def upsert(self, table: str, partition: str | date, rows: Iterable[dict[str, Any]]) -> int:
        """Merge rows into one partition by key and return how many keys were new."""
        spec = TABLES[table]
        existing = self.read(table, partition)
        have = {tuple(row[k] for k in spec.key) for row in existing}
        incoming = list(rows)
        self.write(table, partition, existing + incoming)
        return len({tuple(row.get(k) for k in spec.key) for row in incoming} - have)

    def is_frozen(self, table: str, partition: str | date) -> bool:
        """True for a stored day that is over and must never be rewritten."""
        name = partition.isoformat() if isinstance(partition, date) else partition
        # Two "todays" exist around midnight (UTC and India); anything older than both is history.
        oldest_allowed = min(clock.today_utc(), clock.today_local()).isoformat()
        return TABLES[table].past_is_frozen and name < oldest_allowed and self.path(table, name).exists()

    def _check_not_frozen(self, table: str, partition: str | date) -> None:
        if self.is_frozen(table, partition):
            raise FrozenPartitionError(f"{table}/{partition} is history and cannot be overwritten")
