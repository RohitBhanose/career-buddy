"""One polite HTTP client for the whole project.

It identifies itself honestly, spaces out requests to each host, retries three times with
increasing waits, and obeys `Retry-After`. It never uses proxies or fake browser identities.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from tenacity import RetryCallState, Retrying, retry_if_exception, stop_after_attempt

from career_buddy import config

log = logging.getLogger(__name__)

RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504}
MAX_WAIT_SECONDS = 120.0


class FetchError(Exception):
    """A request that failed for good. `status` is None when no response arrived."""

    def __init__(self, url: str, status: int | None, detail: str, retry_after: float | None = None):
        self.url, self.status, self.detail, self.retry_after = url, status, detail, retry_after
        super().__init__(f"{urlsplit(url).netloc} status={status} {detail}")


def _retry_after(header: str) -> float | None:
    """Seconds the server asked us to wait. The header holds a number of seconds or a date."""
    if header.strip().isdigit():
        return float(header)
    try:
        when = parsedate_to_datetime(header)
    except ValueError:
        return None
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _is_retryable(error: BaseException) -> bool:
    if not isinstance(error, FetchError):
        return False
    if (error.retry_after or 0) > MAX_WAIT_SECONDS:
        return False  # too long to sit and wait, and asking earlier would ignore the server
    return error.status is None or error.status in RETRY_STATUSES


def _wait(state: RetryCallState) -> float:
    """5s, 15s, 45s ... unless the server told us how long to wait."""
    error = state.outcome.exception() if state.outcome else None
    asked = error.retry_after if isinstance(error, FetchError) else None
    backoff = 5.0 * 3 ** (state.attempt_number - 1)
    return min(max(asked or 0.0, backoff), MAX_WAIT_SECONDS)


class PoliteClient:
    """Thread-safe wrapper round httpx with per-host spacing."""

    def __init__(self, transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        http = config.settings()["http"]
        self._attempts = http["attempts"]
        self._default_interval = http["default_interval_seconds"]
        self._intervals: dict[str, float] = http["host_intervals"]
        self._sleep = sleep
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()
        self._client = httpx.Client(
            headers={"User-Agent": http["user_agent"]},
            timeout=http["timeout_seconds"],
            follow_redirects=True,
            transport=transport,
        )

    def _queue(self, host: str) -> str:
        """Hosts of one service wait in one line: the setting ".keka.com" covers every `<company>.keka.com`."""
        return next((name for name in self._intervals if name[0] == "." and host.endswith(name)), host)

    def _take_turn(self, host: str) -> None:
        host = self._queue(host)
        interval = self._intervals.get(host, self._default_interval)
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot.get(host, 0.0))
            self._next_slot[host] = slot + interval
        if slot > now:
            self._sleep(slot - now)

    def _hold(self, host: str, seconds: float) -> None:
        """Keep every thread away from a host that asked for a pause, for at most two minutes."""
        host = self._queue(host)
        with self._lock:
            until = time.monotonic() + min(seconds, MAX_WAIT_SECONDS)
            self._next_slot[host] = max(until, self._next_slot.get(host, 0.0))

    def _once(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self._take_turn(urlsplit(url).netloc)
        try:
            response = self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise FetchError(url, None, type(exc).__name__) from exc
        if response.status_code >= 400:
            pause = _retry_after(response.headers.get("Retry-After", ""))
            if pause:
                self._hold(urlsplit(url).netloc, pause)
            raise FetchError(url, response.status_code, response.reason_phrase or "error", pause)
        return response

    def request(self, method: str, url: str, *, attempts: int | None = None, **kwargs: Any) -> httpx.Response:
        """Send a request; raise FetchError after the last attempt fails."""
        retrying = Retrying(
            stop=stop_after_attempt(attempts or self._attempts),
            wait=_wait,
            retry=retry_if_exception(_is_retryable),
            sleep=self._sleep,
            reraise=True,
        )
        return retrying(self._once, method, url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        response = self.get(url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise FetchError(url, response.status_code, "response was not JSON") from exc

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
