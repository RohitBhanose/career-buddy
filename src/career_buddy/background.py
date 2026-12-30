"""Long work started from the app: the first jobs, or sorting the stored ones again.

It runs in a process of its own, so it goes on when a page is changed or the window is closed. The
page reads how far it is from one small file.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from career_buddy import clock, config, pipeline
from career_buddy.http import PoliteClient
from career_buddy.speed import normal_speed
from career_buddy.storage.rebuild import rebuild
from career_buddy.storage.store import Store, replace_file

FIRST, SORT = "first", "sort"
AGAIN = "sort_again"  # this file exists while a sort is asked for but other work is still running
JOB_SOURCES = (
    "Company job boards", "Student list", "Himalayas remote jobs", "Adzuna", "Job-alert emails",
)  # fmt: skip
BEAT_SECONDS, SILENT_SECONDS = 2, 30  # a process that is silent this long was ended from outside

Step = tuple[str, Callable[[], Any]]


def _file(name: str) -> Path:
    folder = config.cache_dir() / "background"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name


def _write(state: dict[str, Any]) -> None:
    temporary = _file("state.tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    replace_file(temporary, _file("state.json"))


def state() -> dict[str, Any] | None:
    """`kind`, `ready` (the jobs can be shown), `finished` and `steps`; None when nothing ever ran."""
    try:
        return json.loads(_file("state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def is_running(found: dict[str, Any] | None = None) -> bool:
    found = found or state()
    if not found or found["finished"]:
        return False
    beat = _file("beat")
    return beat.exists() and time.time() - beat.stat().st_mtime < SILENT_SECONDS


def start(kind: str) -> bool:
    """Start the work. Returns False when some is running already: a wish to sort then waits for it."""
    if kind not in (FIRST, SORT):
        raise ValueError(f"unknown work {kind!r}")
    if is_running():
        if kind == SORT:
            _file(AGAIN).touch()
        return False
    _file(AGAIN).unlink(missing_ok=True)
    _write({"kind": kind, "ready": False, "finished": False, "steps": []})
    _file("beat").touch()
    flags = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if sys.platform == "win32"
        else {"start_new_session": True}
    )
    with _file("log.txt").open("wb") as output:
        subprocess.Popen(  # noqa: S603 - our own module, no shell
            [sys.executable, "-m", "career_buddy.background", kind],
            cwd=config.home(), stdin=subprocess.DEVNULL, stdout=output, stderr=output, **flags,
        )  # fmt: skip
    return True


def sort_is_waiting() -> bool:
    return _file(AGAIN).exists() and is_running()


def _sort_if_asked(store: Store, now: datetime) -> None:
    """My answers changed while this work was going on, so what was sorted before is out of date."""
    while _file(AGAIN).exists():
        _file(AGAIN).unlink()
        pipeline.run_step("Classify jobs", lambda: pipeline.classify(store), store, now)
        pipeline.run_step("Rebuild database", rebuild, store, now)


@contextmanager
def _beating() -> Iterator[None]:
    """Show that this process is alive, also while one step takes minutes."""
    done = threading.Event()

    def beat() -> None:
        while not done.wait(BEAT_SECONDS):
            _file("beat").touch()

    threading.Thread(target=beat, daemon=True).start()
    try:
        yield
    finally:
        done.set()


def plan(kind: str, store: Store, client: PoliteClient, now: datetime) -> tuple[list[Step], list[Step]]:
    """(what must be done before the jobs can be shown, what may follow while the app is in use)."""
    sort: list[Step] = [("Classify jobs", lambda: pipeline.classify(store)), ("Rebuild database", rebuild)]
    if kind == SORT:
        digest = ("Daily digest", lambda: pipeline.write_digest(store))
        return sort, [digest, ("Rebuild after digest", rebuild)]
    sources = pipeline.collect_steps(store, client, now)
    jobs = [step for step in sources if step[0] in JOB_SOURCES]
    others = [step for step in sources if step[0] not in JOB_SOURCES]
    return [*jobs, *sort], [*others, *pipeline.finish_steps(store)]


def run(kind: str) -> dict[str, Any]:
    """Do the work, writing down every step as it starts and ends."""
    store, now = Store(), clock.utcnow()
    with _beating(), PoliteClient() as client:
        first, then = plan(kind, store, client, now)
        steps = [
            {"name": name, "status": "waiting", "detail": "", "needed": place < len(first)}
            for place, (name, _) in enumerate([*first, *then])
        ]
        found = {"kind": kind, "ready": False, "finished": False, "steps": steps}
        for place, (name, action) in enumerate([*first, *then]):
            found["ready"] = place >= len(first)
            steps[place]["status"] = "running"
            _write(found)
            result = pipeline.run_step(name, action, store, now)
            steps[place] |= {"status": result.status, "detail": result.detail}
            if place >= len(first) - 1:
                _sort_if_asked(store, now)
        found |= {"ready": True, "finished": True}
        _write(found)
    return found


if __name__ == "__main__":
    normal_speed()  # somebody is looking at the progress
    run(sys.argv[1])
