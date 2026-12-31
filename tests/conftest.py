"""Every test runs offline and against a temporary project folder."""

from __future__ import annotations

import shutil
import socket
from pathlib import Path

import pytest

from career_buddy import config

REPO = Path(__file__).resolve().parents[1]


class NetworkBlocked(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Refuse real connections. asyncio's own loopback socket pair still works."""
    real_connect = socket.socket.connect

    def guarded(self, address, *args):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise NetworkBlocked(f"tests must not use the network (tried {host})")
        return real_connect(self, address, *args)

    def no_dns(host, *args, **kwargs):
        if host in {"127.0.0.1", "::1", "localhost", None}:
            return real_getaddrinfo(host, *args, **kwargs)
        raise NetworkBlocked(f"tests must not use the network (looked up {host})")

    def no_claude(*_question):
        raise NetworkBlocked("tests must not start the claude program")

    def no_schedule():
        raise AssertionError("tests must not change the schedule of this computer")

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    # A separate program is not stopped by the two lines above, and the real settings switch it on.
    monkeypatch.setattr("career_buddy.llm._ask_cli", no_claude)
    monkeypatch.setattr("career_buddy.schedule._system", no_schedule)


@pytest.fixture(autouse=True)
def default_field(request, monkeypatch):
    """The rules are tested for computing, whatever the person running the tests studies."""
    if "buddy_home" not in request.fixturenames:
        monkeypatch.setattr("career_buddy.fields.active", lambda: "computing")


@pytest.fixture
def buddy_home(tmp_path, monkeypatch) -> Path:
    """A throwaway project folder with the real config files, a made-up profile and no data."""
    shutil.copytree(
        REPO / "config", tmp_path / "config", ignore=shutil.ignore_patterns("*.local.yaml", "*.tmp")
    )
    shutil.copy(REPO / "tests" / "fixtures" / "profile.yaml", tmp_path / "config" / "profile.yaml")
    (tmp_path / "data").mkdir()
    (tmp_path / "reports").mkdir()
    monkeypatch.setenv("BUDDY_HOME", str(tmp_path))
    for name in (*config.SECRET_NAMES, "PUBLIC_MODE"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.fixture
def store(buddy_home):
    from career_buddy.storage.store import Store

    return Store()
