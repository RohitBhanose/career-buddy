"""Paths, YAML config, secrets and public mode. The only module that knows where files live."""

from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path
from typing import Any

import yaml

# The same safe rules either way. The C one reads the skill dictionary ten times faster, when it is there.
_SAFE = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_ROOT = Path(__file__).resolve().parents[2]  # worked out once: `home` is asked for thousands of times a page
SECRET_NAMES = (
    "ADZUNA_APP_ID", "ADZUNA_APP_KEY", "ANTHROPIC_API_KEY", "AI_API_KEY", "MAIL_ADDRESS", "MAIL_PASSWORD",
)  # fmt: skip
_STEP_NS = 1_000_000  # a millisecond, which every usual file system can tell apart
LOCAL = "settings.local"  # choices made in the app, laid over settings.yaml and ignored by git


class NoProfile(FileNotFoundError):
    """Nobody has gone through the setup yet."""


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
    """`settings.yaml`, with what was chosen in the app on top."""
    shipped = load_yaml("settings")
    if not (home() / "config" / f"{LOCAL}.yaml").exists():
        return shipped
    chosen = load_yaml(LOCAL) or {}
    return shipped | {part: shipped.get(part, {}) | values for part, values in chosen.items()}


def replace_text(path: Path, text: str) -> None:
    """Write a file in one step, so that nothing ever reads half of it.

    Its time always moves on. A coarse clock gives two quick writes the same time, and then whoever keeps
    the content until the time changes would go on using the older one.
    """
    from career_buddy.storage.store import replace_file  # here, because the store needs this module first

    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    if path.exists() and temporary.stat().st_mtime_ns <= (before := path.stat().st_mtime_ns):
        os.utime(temporary, ns=(before + _STEP_NS, before + _STEP_NS))
    replace_file(temporary, path)


def choose_setting(part: str, **values: Any) -> None:
    """Keep a choice made in the app, for example `choose_setting("llm", provider="none")`."""
    path = home() / "config" / f"{LOCAL}.yaml"
    chosen = (load_yaml(LOCAL) or {}) if path.exists() else {}
    chosen = chosen | {part: chosen.get(part, {}) | values}
    replace_text(
        path, "# Written by the app. Delete this file to go back to settings.yaml.\n" + yaml.safe_dump(chosen)
    )


def profile() -> dict[str, Any]:
    try:
        return load_yaml("profile")
    except FileNotFoundError:
        raise NoProfile(
            "There is no profile yet. Open the app and answer the setup questions first."
        ) from None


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


def save_secret(name: str, value: str | None) -> None:
    """Put a key into `.env`, or take it out with None. Every other line stays as it is."""
    if name not in SECRET_NAMES:
        raise KeyError(f"unknown secret {name}")
    if value and not re.fullmatch(r"[A-Za-z0-9._~+/=:@-]+", value):
        raise ValueError("A key has no spaces, quotes or special letters. Copy it again.")
    path = home() / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [line for line in lines if line.partition("=")[0].strip() != name]
    replace_text(path, "".join(f"{line}\n" for line in [*lines, f"{name}={value or ''}"]))


def secret_names_present() -> list[str]:
    """Names only, never values."""
    return [name for name in SECRET_NAMES if secret(name)]


def is_public_mode() -> bool:
    return os.environ.get("PUBLIC_MODE", "").strip() == "1"
