"""Fields of study. Everything about one field is a pack: one folder in `config/fields/`.

A pack holds `field.yaml` (studies, role names, words and searches), `roles.yaml`, `skills.yaml`,
`companies.yaml`, `learning.yaml` and `news.yaml`. My profile names my field, and that chooses the
pack. The code itself knows no field, so a new one needs no new code.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from career_buddy import config

DEFAULT = "computing"
# The role of every posting outside the field. The name is older than the packs and is in stored data.
OUTSIDE = "not_tech"


def _root() -> Path:
    return config.home() / "config" / "fields"


@lru_cache(maxsize=64)
def _read(path: str, changed: int) -> Any:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _fresh(path: Path) -> Any:
    """A YAML file, read again only when it changed."""
    return _read(str(path), path.stat().st_mtime_ns)


def packs() -> dict[str, dict[str, Any]]:
    """Pack id -> its `field.yaml`, the default pack first."""
    names = sorted(
        (path.parent.name for path in _root().glob("*/field.yaml")), key=lambda n: (n != DEFAULT, n)
    )
    return {name: _fresh(_root() / name / "field.yaml") for name in names}


@lru_cache(maxsize=64)
def _pack_in(profile: str, changed: int) -> str:
    """Asked for every posting, so it is worked out once for each version of the profile."""
    return pack_of((_read(profile, changed) or {}).get("field"))


def pack_of(field: str | None) -> str:
    """The pack that covers a field of study. An unknown or missing one gets the default."""
    for name, about in packs().items():
        if field in about["fields"]:
            return name
    return DEFAULT


def active() -> str:
    """The pack of my own field."""
    path = config.home() / "config" / "profile.yaml"
    try:
        return _pack_in(str(path), path.stat().st_mtime_ns)
    except FileNotFoundError:  # before the setup, and in a public copy without a profile
        return DEFAULT


def path(name: str, pack: str | None = None) -> Path:
    return _root() / (pack or active()) / f"{name}.yaml"


def load(name: str, pack: str | None = None) -> Any:
    """One file of a pack, for example `load("roles")`. Treat it as read-only."""
    return _fresh(path(name, pack))


def about(pack: str | None = None) -> dict[str, Any]:
    return load("field", pack)


def companies(pack: str | None = None) -> list[dict[str, Any]]:
    return load("companies", pack)["companies"]


def own_companies(pack: str | None = None) -> frozenset[str]:
    """Companies that do nothing but my field, such as a drug maker, so that a general title is clear there."""
    return frozenset(company["id"] for company in companies(pack) if company.get("own_field"))


def roles(pack: str | None = None) -> list[str]:
    """The roles of a field, without `OUTSIDE`."""
    return list(about(pack)["roles"])


def role_name(role: str | None) -> str:
    """For people. A role of another pack can still be in data from before my field changed."""
    known = about()["roles"]
    return known.get(role) or (role or "unknown").replace("_", " ")


def word() -> str:
    """The word before "jobs" and "roles", such as `tech`."""
    return about()["word"]


def is_experimental(pack: str | None = None) -> bool:
    return bool(about(pack).get("experimental"))
