"""Rebuild the DuckDB cache from Parquet. Running it twice gives the same database."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from career_buddy import config
from career_buddy.storage.schema import TABLES
from career_buddy.storage.store import Store, replace_file

log = logging.getLogger(__name__)

# --- Derived tables -----------------------------------------------------------------------------
# These queries turn the append-only files into the current state. They are explained line by line
# in docs/EXPLAIN.md.

JOBS_SQL = """
CREATE TABLE jobs AS
WITH versions AS (             -- newest downloaded version of each posting
    SELECT *, row_number() OVER (PARTITION BY job_id ORDER BY fetched_at DESC, content_hash) AS newest,
           min(fetched_at) OVER (PARTITION BY job_id) AS first_fetched
    FROM raw_jobs
),
good AS (                      -- successful fetches only, numbered per feed; failures are ignored
    SELECT company_id AS feed_id, date, open_job_ids,
           row_number() OVER (PARTITION BY company_id ORDER BY date) AS fetch_no
    FROM job_snapshots WHERE fetch_ok
),
seen AS (                      -- one row per posting per successful fetch that contained it
    SELECT feed_id, date, fetch_no, unnest(open_job_ids) AS job_id FROM good
),
gaps AS (                      -- how many successful fetches were skipped since it was last there
    SELECT *, fetch_no - lag(fetch_no) OVER (PARTITION BY job_id ORDER BY fetch_no) - 1 AS missed FROM seen
),
span AS (
    SELECT job_id, any_value(feed_id) AS feed_id, min(date) AS first_day, max(date) AS last_day,
           max(fetch_no) AS last_no, count(*) FILTER (missed >= 2) AS came_back
    FROM gaps GROUP BY job_id
)
SELECT v.job_id, v.company_id, v.company_name, v.source, v.feed_id, v.source_job_id, v.title, v.location,
       v.country, v.remote, v.description, v.url, v.posted_at, v.deadline, v.employment_type, v.department,
       v.private_only,
       least(v.first_fetched, coalesce(s.first_day::TIMESTAMP, v.first_fetched)) AS first_seen,
       greatest(v.fetched_at, coalesce(s.last_day::TIMESTAMP, v.fetched_at)) AS last_seen,
       second_miss.date::TIMESTAMP AS closed_at,   -- closed only after two successful fetches without it
       v.content_hash,
       coalesce(s.came_back, 0)::BIGINT AS repost_count
FROM versions v
LEFT JOIN span s USING (job_id)
LEFT JOIN good second_miss ON second_miss.feed_id = s.feed_id AND second_miss.fetch_no = s.last_no + 2
WHERE v.newest = 1
ORDER BY v.job_id
"""

# Same company, title and location appearing again within N days of an earlier posting closing.
REPOSTS_SQL = """
UPDATE jobs SET repost_count = jobs.repost_count + r.n
FROM (
    SELECT later.job_id, count(DISTINCT earlier.closed_at) AS n   -- twins that closed together count once
    FROM jobs later JOIN jobs earlier
      ON  later.company_id = earlier.company_id
      AND norm_title(later.title) = norm_title(earlier.title)
      AND lower(coalesce(later.location, '')) = lower(coalesce(earlier.location, ''))
      AND later.job_id <> earlier.job_id
      AND earlier.closed_at IS NOT NULL
      AND later.first_seen > earlier.first_seen
      AND later.first_seen - earlier.last_seen > INTERVAL 0 DAY
      AND later.first_seen - earlier.closed_at <= to_days({window})
    GROUP BY later.job_id
) r WHERE jobs.job_id = r.job_id
"""

VIEWS_SQL = """
CREATE VIEW as_of AS   -- the day the database describes: the newest snapshot
    SELECT coalesce(max(date), DATE '1970-01-01') AS day FROM job_snapshots;

CREATE VIEW open_jobs AS   -- one row per open posting, with its label and company, duplicates removed
SELECT j.*, l.* EXCLUDE (job_id, content_hash, deadline), coalesce(j.deadline, l.deadline) AS apply_by,
       c.type AS company_type, c.coverage,
       date_diff('day', coalesce(j.posted_at, j.first_seen)::DATE, a.day) AS days_open,
       (date_diff('day', coalesce(j.posted_at, j.first_seen)::DATE, a.day) > {inactive_days}
        OR j.repost_count >= {inactive_reposts}) AS possibly_inactive
FROM jobs j CROSS JOIN as_of a
LEFT JOIN job_labels l ON l.job_id = j.job_id AND l.content_hash = j.content_hash
LEFT JOIN companies c ON c.id = j.company_id
WHERE j.closed_at IS NULL AND j.job_id NOT IN (SELECT job_id FROM job_duplicates);

CREATE VIEW daily_openings AS   -- open roles per company per successful fetch
WITH listed AS (
    SELECT date, company_id, unnest(open_job_ids) AS job_id FROM job_snapshots WHERE fetch_ok
), roles AS (
    SELECT job_id, any_value(role) AS role FROM job_labels GROUP BY job_id
)
SELECT s.date, s.company_id, count(listed.job_id) AS open_total,
       count(listed.job_id) FILTER (roles.role IS NOT NULL AND roles.role <> 'not_tech') AS open_tech
FROM job_snapshots s
LEFT JOIN listed ON listed.date = s.date AND listed.company_id = s.company_id
LEFT JOIN roles ON roles.job_id = listed.job_id
WHERE s.fetch_ok GROUP BY s.date, s.company_id;

CREATE VIEW applications AS   -- newest row per application
SELECT * EXCLUDE (n) FROM (
    SELECT *, row_number() OVER (PARTITION BY app_id ORDER BY updated_at DESC) AS n FROM application_log
) WHERE n = 1;
"""

PREDICTIONS_SQL = """
CREATE TABLE predictions AS
SELECT p.*, coalesce(o.outcome, 'pending') AS outcome, o.resolved_on, o.observed_share
FROM raw_predictions p LEFT JOIN prediction_outcomes o USING (id) ORDER BY p.id
"""


def _company_rows() -> pa.Table:
    schema = pa.schema([
        ("id", pa.string()), ("name", pa.string()), ("aliases", pa.list_(pa.string())), ("type", pa.string()),
        ("board_provider", pa.string()), ("board_id", pa.string()), ("coverage", pa.string()),
        ("active", pa.bool_()),
    ])  # fmt: skip
    rows: list[dict[str, Any]] = []
    if (config.home() / "config" / "companies.yaml").exists():
        for company in config.companies():
            board = company.get("board") or {}
            rows.append({
                "id": company["id"], "name": company["name"], "aliases": company.get("aliases") or [],
                "type": company["type"], "board_provider": board.get("provider"), "board_id": board.get("id"),
                "coverage": company["coverage"], "active": company.get("active", True),
            })  # fmt: skip
    return pa.Table.from_pylist(sorted(rows, key=lambda r: r["id"]), schema=schema)


def build(connection: duckdb.DuckDBPyConnection, store: Store) -> None:
    """Create every table and view inside an open, empty database."""
    from career_buddy.dedupe import find_duplicates
    from career_buddy.text import normalise_title

    connection.create_function("norm_title", normalise_title, [str], str, null_handling="special")
    renamed = {"jobs": "raw_jobs", "predictions": "raw_predictions"}
    for name, spec in TABLES.items():
        target = renamed.get(name, name)
        connection.register("empty_frame", spec.schema.empty_table())
        connection.execute(f"CREATE TABLE {target} AS SELECT * FROM empty_frame")  # noqa: S608 (fixed names)
        connection.unregister("empty_frame")
        files = [str(store.path(name, part)) for part in store.partitions(name)]
        if files:
            order = ", ".join(spec.key)
            connection.execute(
                f"INSERT INTO {target} BY NAME SELECT * FROM read_parquet(?) ORDER BY {order}",  # noqa: S608
                [files],
            )
    connection.register("company_frame", _company_rows())
    connection.execute("CREATE TABLE companies AS SELECT * FROM company_frame")
    connection.unregister("company_frame")

    jobs = config.settings()["jobs"]
    connection.execute(JOBS_SQL)
    connection.execute(REPOSTS_SQL.format(window=int(jobs["repost_window_days"])))
    connection.execute("DROP TABLE raw_jobs")

    duplicates = pa.Table.from_pylist(
        find_duplicates(connection),
        schema=pa.schema(
            [("job_id", pa.string()), ("duplicate_of", pa.string()), ("similarity", pa.float64())]
        ),
    )
    connection.register("duplicate_frame", duplicates)
    connection.execute("CREATE TABLE job_duplicates AS SELECT * FROM duplicate_frame ORDER BY job_id")
    connection.unregister("duplicate_frame")

    connection.execute(PREDICTIONS_SQL)
    connection.execute("DROP TABLE raw_predictions")
    connection.execute(
        VIEWS_SQL.format(
            inactive_days=int(jobs["inactive_after_days_open"]),
            inactive_reposts=int(jobs["inactive_after_reposts"]),
        )
    )


def rebuild(store: Store | None = None, path: Path | None = None) -> dict[str, int]:
    """Write a fresh DuckDB file and return row counts per table."""
    store, path = store or Store(), path or config.db_path()
    temporary = path.with_suffix(".building.duckdb")
    temporary.unlink(missing_ok=True)
    with duckdb.connect(str(temporary)) as connection:
        build(connection, store)
        counts = table_counts(connection)
    replace_file(temporary, path)
    return counts


def memory_db(store: Store | None = None) -> duckdb.DuckDBPyConnection:
    """The same database held in memory (used by tests)."""
    connection = duckdb.connect(":memory:")
    build(connection, store or Store())
    return connection


def _newest_input() -> int:
    """Modification time of the newest file the database is built from."""
    files = [*config.data_dir().glob("*/*.parquet"), config.home() / "config" / "companies.yaml"]
    return max((path.stat().st_mtime_ns for path in files if path.exists()), default=0)


def ensure_current(path: Path | None = None) -> str | None:
    """Rebuild the cache when `data/` is newer (for example after `git pull`).

    Returns a warning when the rebuild failed and an older database is used instead.
    """
    path = path or config.db_path()
    # Strictly newer: Windows can give two files written in a row the same time.
    if path.exists() and path.stat().st_mtime_ns > _newest_input():
        return None
    try:
        rebuild(path=path)
    except (duckdb.Error, OSError) as exc:
        if not path.exists():
            raise
        return (
            f"The database could not be refreshed ({type(exc).__name__}), so this shows the last good "
            "copy. Another command may be using it."
        )
    return None


def connect(path: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Open the cached database read-only, first bringing it up to date with the files."""
    path = path or config.db_path()
    if warning := ensure_current(path):
        log.warning(warning)
    return duckdb.connect(str(path), read_only=True)


def table_names(connection: duckdb.DuckDBPyConnection) -> list[str]:
    rows = connection.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE' ORDER BY 1"
    ).fetchall()
    return [row[0] for row in rows]


def table_counts(connection: duckdb.DuckDBPyConnection) -> dict[str, int]:
    return {
        name: connection.execute(f"SELECT count(*) FROM {name}").fetchone()[0]  # noqa: S608
        for name in table_names(connection)
    }


def fingerprint(connection: duckdb.DuckDBPyConnection) -> str:
    """Hash of every row of every table, used to prove two rebuilds are identical."""
    digest = hashlib.sha256()
    for name in table_names(connection):
        digest.update(name.encode())
        for row in connection.execute(f"SELECT * FROM {name} ORDER BY ALL").fetchall():  # noqa: S608
            digest.update(repr(row).encode())
    return digest.hexdigest()
