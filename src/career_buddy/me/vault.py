"""The `private/` folder: my resume, contact details, skill evidence and application files.

It is git-ignored and is never read in public mode. Nothing here goes into `data/` or `reports/`,
because those two are committed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from career_buddy import config
from career_buddy.storage.store import replace_file


def folder() -> Path:
    """The private folder. Every private read and write passes through here, so public mode stops here."""
    if config.is_public_mode():
        raise PermissionError("private files are not available in public mode")
    return config.home() / "private"


def write_bytes(name: str, content: bytes) -> Path:
    """Write a file in one step, so a reader never sees half of it."""
    path = folder() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(content)
    replace_file(temporary, path)
    return path


def write_text(name: str, text: str) -> Path:
    return write_bytes(name, text.encode("utf-8"))


def read_text(name: str) -> str | None:
    path = folder() / name
    return path.read_text(encoding="utf-8") if path.exists() else None


def write_json(name: str, value: Any) -> Path:
    return write_text(name, json.dumps(value, ensure_ascii=False, indent=1))


def read_json(name: str, default: Any = None) -> Any:
    text = read_text(name)
    return default if text is None else json.loads(text)
