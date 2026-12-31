"""AI services other than Claude. Nearly all of them understand the same kind of request, so one module is enough.

A question is sent without any tools. The key goes only to the address of the service it was entered for.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from career_buddy import config
from career_buddy.http import FetchError, PoliteClient
from career_buddy.llm_usage import KeyProblem

SECRET = "AI_API_KEY"  # noqa: S105 - the name of the line in `.env`, one service at a time
OTHER = "other"
MAX_TOKENS = 4000  # most services count what a model thinks as well
ANSWER_SECONDS = 90
NOT_FOR_TEXT = re.compile(
    r"embed|whisper|tts|audio|speech|transcri|image|imagen|veo|video|live|realtime|moderation|guard|ocr|rerank"
    r"|sora|dall|orpheus|lyria|robotics|computer-use",
    re.I,
)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    url: str = ""
    keys_page: str = ""
    suggested: str = ""  # a small, cheap model; offered first when the key may use it
    note: str = ""
    limit_name: str = "max_tokens"


# Addresses, models and notes were read on the services' own pages on 31 December 2026 (docs/SOURCES.md).
SERVICES = {
    service.id: service
    for service in (
        Service(
            "gemini",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "https://aistudio.google.com/api-keys",
            "gemini-3.5-flash-lite",
            "Some models can be used without paying. On that free level Google "
            "[may use what you send](https://ai.google.dev/gemini-api/terms) to improve its products.",
        ),
        Service(
            "openai",
            "OpenAI",
            "https://api.openai.com/v1",
            "https://platform.openai.com/api-keys",
            "gpt-6-luna",
            "A ChatGPT subscription does not include this. OpenAI bills the key separately.",
            limit_name="max_completion_tokens",
        ),
        Service(
            "groq",
            "Groq",
            "https://api.groq.com/openai/v1",
            "https://console.groq.com/keys",
            "openai/gpt-oss-20b",
        ),
        Service(
            "openrouter",
            "OpenRouter",
            "https://openrouter.ai/api/v1",
            "https://openrouter.ai/settings/keys",
            note="One key for the models of many companies. Models whose name ends in `:free` cost nothing.",
        ),
        Service(
            "mistral",
            "Mistral",
            "https://api.mistral.ai/v1",
            "https://console.mistral.ai/api-keys",
            "mistral-small-latest",
        ),
        Service(
            "deepseek",
            "DeepSeek",
            "https://api.deepseek.com",
            "https://platform.deepseek.com/api_keys",
            "deepseek-flash",
        ),
        Service(
            OTHER,
            "Another service",
            note="It must accept requests in the OpenAI format (chat completions). Programs on your own computer "
            "work too, for example Ollama at `http://localhost:11434/v1`, which needs no key.",
        ),
    )
}


def address(text: str) -> str:
    """The checked address of another service. A key must not travel unprotected over the internet."""
    text = text.strip().rstrip("/").removesuffix("/chat/completions")
    parts = urlsplit(text)
    if not parts.hostname or parts.username or parts.query or parts.fragment or re.search(r"\s", text):
        raise KeyProblem("That is not a web address. It looks like https://api.example.org/v1.")
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS):
        raise KeyProblem(
            "The address must start with https://. Only a program on this computer may use http://."
        )
    return text


def explain(status: int | None, name: str, model: str = "") -> str:
    """One sentence about a refused request. The service's own text is never shown: it could repeat the question."""
    if status is None:
        return f"{name} could not be reached. Check the address and your internet connection, then try again."
    if status == 401:
        return f"{name} does not accept this key. Copy it again, or make a new one."
    if status == 402:
        return f"Your {name} account has no credit left."
    if status in (403, 404):
        return (
            f"This key may not use {model}, or {name} does not know the model. Choose another one."
            if model
            else f"{name} does not let this key in, or the address is wrong."
        )
    if status == 429:
        return f"{name} is limiting this key right now, or the account has no credit left."
    if status >= 500:
        return f"{name} has a problem right now. Try again later."
    return f"{name} did not understand the question. Another model may work."


def _headers(key: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"} if key else {}


def models(service: Service, url: str, key: str | None) -> list[str]:
    """The models this key may use for text. Asking is free, and it shows whether the key is accepted."""
    options: dict[str, Any] = {
        "headers": _headers(key),
        "timeout": 20,
        "attempts": 1,
        "follow_redirects": False,
    }
    try:
        with PoliteClient() as client:
            if (
                service.id == "openrouter"
            ):  # its list of models is open to everybody, so ask about the key first
                client.get(f"{url}/key", **options)
            response = client.get(f"{url}/models", **options)
        rows = (response.json().get("data") or []) if response.status_code == 200 else None
        names = {str(row["id"]).removeprefix("models/") for row in rows}
    except FetchError as exc:
        # Google answers 400 to a key it does not know.
        status = 401 if exc.status == 400 else exc.status
        raise KeyProblem(explain(status, service.name)) from None
    except (AttributeError, KeyError, TypeError, ValueError):
        raise KeyProblem(explain(404, service.name)) from None
    found = sorted(name for name in names if not NOT_FOR_TEXT.search(name))
    if not found:
        raise KeyProblem(f"{service.name} lists no model for text that this key may use.")
    return found


def _ways(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """How to ask for a fixed form, the strictest first. Not every model knows every way."""
    fixed = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
    return [
        {"response_format": fixed, "reasoning_effort": "low"},
        {"response_format": fixed},
        {"response_format": {"type": "json_object"}},
        {},
    ]


_works: dict[tuple[str, str], int] = {}  # which way an address and model understood, for as long as we run


def _read(text: Any) -> Any:
    """The JSON object in an answer, also when the model wrote something around it."""
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None


def ask(
    service: Service, url: str, key: str | None, model: str, system: str, prompt: str, schema: dict[str, Any]
) -> tuple[Any, tuple[int, int]]:
    """The answer, unchecked, and the tokens (in, out) it took. Raises FetchError when the request is refused."""
    form = f"{system}\n\nAnswer only with JSON that fits this JSON schema:\n{json.dumps(schema)}"
    ways = _ways(schema)
    messages = [{"role": "system", "content": form}, {"role": "user", "content": prompt}]
    with PoliteClient() as client:
        for number in range(_works.get((url, model), 0), len(ways)):
            body = {"model": model, "messages": messages, service.limit_name: MAX_TOKENS} | ways[number]
            try:
                response = client.request(
                    "POST", f"{url}/chat/completions", json=body, headers=_headers(key),
                    timeout=ANSWER_SECONDS, attempts=1, follow_redirects=False,
                )  # fmt: skip
            except FetchError as exc:
                if exc.status in (400, 422) and number + 1 < len(ways):
                    continue  # this model does not know this way of asking
                raise
            break
    _works[url, model] = number
    try:
        reply = response.json()
        used = reply.get("usage") or {}
        tokens = (int(used.get("prompt_tokens") or 0), int(used.get("completion_tokens") or 0))
        choice = reply["choices"][0]
        cut_off = choice.get("finish_reason") in ("length", "content_filter")
        return None if cut_off else _read(choice["message"].get("content")), tokens
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return None, (0, 0)


def ask_with_my_key(options: dict[str, Any], system: str, prompt: str, schema: dict[str, Any]):
    """The same, with the service, model and key chosen in the app."""
    service = SERVICES[options["provider"]]
    url = service.url or address(options.get("url") or "")
    return ask(service, url, config.secret(SECRET), options["model"], system, prompt, schema)
