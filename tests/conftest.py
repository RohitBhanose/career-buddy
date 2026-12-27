"""Every test runs offline and against a temporary project folder."""

from __future__ import annotations

import shutil
import socket
from pathlib import Path

import pytest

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

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "getaddrinfo", no_dns)


@pytest.fixture
def buddy_home(tmp_path, monkeypatch) -> Path:
    """A throwaway project folder with the real config files and no data."""
    shutil.copytree(REPO / "config", tmp_path / "config")
    (tmp_path / "data").mkdir()
    (tmp_path / "reports").mkdir()
    monkeypatch.setenv("BUDDY_HOME", str(tmp_path))
    for name in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "ANTHROPIC_API_KEY", "PUBLIC_MODE"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.fixture
def store(buddy_home):
    from career_buddy.storage.store import Store

    return Store()
