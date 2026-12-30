"""The collector: what gets stored, what gets logged, and reruns."""

from __future__ import annotations

import httpx
import yaml

from career_buddy import clock
from career_buddy.collect import collect_boards
from career_buddy.http import PoliteClient

NOW = clock.utcnow().replace(hour=3, minute=0)  # past snapshot files are frozen, so start today


def watchlist(home, *ids: str) -> None:
    companies = [
        {"id": i, "name": i.title(), "type": "product", "coverage": "board", "active": True,
         "board": {"provider": "greenhouse", "id": i}}
        for i in ids
    ]  # fmt: skip
    (home / "config" / "fields" / "computing" / "companies.yaml").write_text(
        yaml.safe_dump({"companies": companies}), "utf-8"
    )


def board_client(broken: tuple[str, ...] = ()) -> PoliteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        board = request.url.path.split("/")[3]
        if board in broken:
            return httpx.Response(500)
        job = {"id": 1, "title": "Intern", "absolute_url": f"https://example.com/{board}/1",
               "location": {"name": "Pune"}}  # fmt: skip
        return httpx.Response(200, json={"jobs": [job]})

    return PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)


def test_failure_is_logged_and_does_not_stop_the_others(buddy_home, store):
    watchlist(buddy_home, "good", "bad")
    saved = collect_boards(store, board_client(broken=("bad",)), NOW)

    assert [(s.feed_id, s.fetch_ok, s.open_jobs) for s in saved] == [("bad", False, 0), ("good", True, 1)]
    assert [row["job_id"] for row in store.read("jobs")] == ["greenhouse:good:1"]
    snapshots = {row["company_id"]: row for row in store.read("job_snapshots")}
    assert snapshots["bad"]["fetch_ok"] is False
    runs = {row["source"]: row for row in store.read("runs")}
    assert runs["board:good"]["status"] == "ok" and runs["board:good"]["rows"] == 1
    assert runs["board:bad"]["status"] == "failed" and "500" in runs["board:bad"]["error"]


def test_rerun_adds_no_rows(buddy_home, store):
    watchlist(buddy_home, "good")
    collect_boards(store, board_client(), NOW)
    again = collect_boards(store, board_client(), NOW.replace(hour=9))

    assert again[0].new_versions == 0
    assert len(store.read("jobs")) == 1
    assert len(store.read("job_snapshots")) == 1


def test_only_limits_the_companies(buddy_home, store):
    watchlist(buddy_home, "one", "two")
    assert [s.feed_id for s in collect_boards(store, board_client(), NOW, only=["two"])] == ["two"]


def test_unknown_provider_is_logged(buddy_home, store):
    watchlist(buddy_home, "good")
    path = buddy_home / "config" / "fields" / "computing" / "companies.yaml"
    path.write_text(path.read_text("utf-8").replace("greenhouse", "workday"), "utf-8")

    assert collect_boards(store, board_client(), NOW) == []
    (run,) = store.read("runs")
    assert run["status"] == "failed" and "workday" in run["error"]
