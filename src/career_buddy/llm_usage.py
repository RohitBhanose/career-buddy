"""My own Claude key: is it accepted, and how much was used. Only numbers are kept, never a question."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from career_buddy import config

MOST_CALLS = 200  # the highest daily limit that can be chosen in the app
# US dollars per million tokens (what goes in, what comes out), read on the page below on PRICES_CHECKED.
# Questions are always far shorter than the 100,000 tokens above which Haiku 5.5 costs more.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}
PRICES_URL = "https://platform.claude.com/docs/en/about-claude/pricing"
PRICES_CHECKED = date(2026, 12, 31)

REFUSED_KEY = "Anthropic does not accept this key. Copy it again, or make a new one."
NO_CREDIT = "The Anthropic account of this key has no credit left. Add some at platform.claude.com."
NOT_ALLOWED = "This key may not use {model}. Allow the model for the key's workspace, or make another key."
TOO_MANY = "Anthropic is limiting this key right now, or its spending limit is reached. Try again later."
NO_CONNECTION = "Anthropic could not be reached. Check your internet connection, then try again."
THEIR_TROUBLE = "Anthropic has a problem right now. Try again later."
UNKNOWN = "Claude gave no usable answer."


class KeyProblem(ValueError):
    """Why a key cannot be used, in words for its owner."""


def explain(exc: Exception, model: str) -> str:
    """One sentence about a failed call. The error's own text is never shown: it could repeat the question."""
    import anthropic

    if isinstance(exc, anthropic.AuthenticationError):
        return REFUSED_KEY
    if isinstance(exc, anthropic.PaymentRequiredError):
        return NO_CREDIT
    if isinstance(exc, (anthropic.PermissionDeniedError, anthropic.NotFoundError)):
        return NOT_ALLOWED.format(model=model)
    if isinstance(exc, anthropic.RateLimitError):
        return TOO_MANY
    if isinstance(exc, anthropic.InternalServerError):
        return THEIR_TROUBLE
    if isinstance(exc, anthropic.APIConnectionError):
        return NO_CONNECTION
    return UNKNOWN


def check_key(key: str, model: str) -> None:
    """Ask Anthropic about the model with this key. That is free, so it cannot show whether there is credit."""
    import anthropic

    try:
        anthropic.Anthropic(api_key=key, timeout=20, max_retries=1).models.retrieve(model)
    except anthropic.RateLimitError:
        return  # only a key that was accepted is limited
    except anthropic.APIError as exc:
        raise KeyProblem(explain(exc, model)) from None


# --- What was used ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Used:
    calls: int
    tokens_in: int
    tokens_out: int
    dollars: float | None  # None when a model without a known price was asked
    problem: str | None  # why the newest call failed; None when it worked


def _file(month: str) -> Path:
    return config.cache_dir() / "llm" / f"used-{month}.jsonl"


def record(
    today: date, provider: str, model: str, tokens: tuple[int, int] = (0, 0), problem: str | None = None
) -> None:
    """Add one line for one call."""
    line = {
        "day": today.isoformat(), "provider": provider, "model": model,
        "in": tokens[0], "out": tokens[1], "problem": problem,
    }  # fmt: skip
    path = _file(today.isoformat()[:7])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(line) + "\n")


def _lines(today: date) -> list[dict[str, Any]]:
    path, found = _file(today.isoformat()[:7]), []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                found.append(json.loads(line))
            except ValueError:  # the computer went off while the line was written
                continue
    return found


def cost(model: str, tokens_in: int, tokens_out: int) -> float | None:
    if model not in PRICES:
        return None
    price_in, price_out = PRICES[model]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def this_month(today: date, provider: str) -> Used:
    """The calls of this calendar month (UTC, like the daily limit) that went through `provider`."""
    lines = [line for line in _lines(today) if line["provider"] == provider]
    costs = [cost(line["model"], line["in"], line["out"]) for line in lines]
    return Used(
        calls=len(lines),
        tokens_in=sum(line["in"] for line in lines),
        tokens_out=sum(line["out"] for line in lines),
        dollars=None if None in costs else sum(costs),
        problem=lines[-1]["problem"] if lines else None,
    )
