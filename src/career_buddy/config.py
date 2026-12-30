"""Paths, YAML config, secrets and public mode. The only module that knows where files live."""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path
from typing import Any

import yaml

# The same safe rules either way. The C one reads the skill dictionary ten times faster, when it is there.
_SAFE = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_ROOT = Path(__file__).resolve().parents[2]  # worked out once: `home` is asked for thousands of times a page
SECRET_NAMES = ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "ANTHROPIC_API_KEY")


def home() -> Path:
    """Project root. `BUDDY_HOME` lets tests point at a temporary folder."""
    override = os.environ.get("BUDDY_HOME")
    return Path(override) if override else _ROOT


def data_dir() -> Path:
    return home() / "data"


def reports_dir() -> Path:
    return home() / "reports"


def cache_dir() -> Path:
    return home() / ".cache"


def db_path() -> Path:
    return home() / "career_buddy.duckdb"


@cache
def _read_yaml(path: str, mtime_ns: int) -> Any:
    return yaml.load(Path(path).read_text(encoding="utf-8"), Loader=_SAFE)  # noqa: S506 - a safe loader


def load_yaml(name: str) -> Any:
    """Load `config/<name>.yaml` (cached until the file changes)."""
    path = home() / "config" / f"{name}.yaml"
    return _read_yaml(str(path), path.stat().st_mtime_ns)


def settings() -> dict[str, Any]:
    return load_yaml("settings")


def profile() -> dict[str, Any]:
    return load_yaml("profile")


def companies() -> list[dict[str, Any]]:
    return load_yaml("companies")["companies"]


def secret(name: str) -> str | None:
    """Return a key from the environment or `.env`. Callers must never print or log it."""
    if name not in SECRET_NAMES:
        raise KeyError(f"unknown secret {name}")
    value = os.environ.get(name)
    if value:
        return value.strip()
    env_file = home() / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, sep, val = line.partition("=")
            if sep and key.strip() == name:
                return val.strip().strip("'\"") or None
    return None


def secret_names_present() -> list[str]:
    """Names only, never values."""
    return [name for name in SECRET_NAMES if secret(name)]


def is_public_mode() -> bool:
    return os.environ.get("PUBLIC_MODE", "").strip() == "1"
