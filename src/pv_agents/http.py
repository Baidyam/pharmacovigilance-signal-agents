"""Shared HTTP client for the public APIs: caching, rate limiting and retries.

API keys are passed as ``secret_params``. They are sent with the request but
never become part of the cache key and are never logged.

Inside ``record_calls()``, every response served (from the network or the
cache) is recorded, so callers can report where and when their data came from.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from pv_agents import telemetry
from pv_agents.cache import ResponseCache, make_key

log = logging.getLogger(__name__)

# httpx logs each request's full URL at INFO, and API keys travel in the URL.
# Keep those loggers quiet so a key can never reach a log file.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

USER_AGENT = "pv-signal-agents/0.1 (research prototype)"
RETRY_STATUSES = {429, 500, 502, 503, 504}
_NOT_FOUND = {"__not_found__": True}


class ApiError(RuntimeError):
    pass


@dataclass(frozen=True)
class CallRecord:
    """One response served to a tool."""

    host: str
    from_cache: bool
    fetched_at: datetime  # when the response was originally fetched from the API
    data_as_of: str | None  # the source's own "last updated" date, when it reports one


_recorder: ContextVar[list[CallRecord] | None] = ContextVar("pv_http_calls", default=None)


@contextmanager
def record_calls() -> Iterator[list[CallRecord]]:
    """Collect a CallRecord for every response served inside this block."""
    calls: list[CallRecord] = []
    token = _recorder.set(calls)
    try:
        yield calls
    finally:
        _recorder.reset(token)


def _record(host: str, from_cache: bool, fetched_at: float, value: Any) -> None:
    calls = _recorder.get()
    if calls is None:
        return
    # openFDA reports its last refresh in meta.last_updated; the others do not
    meta = value.get("meta") if isinstance(value, dict) else None
    as_of = meta.get("last_updated") if isinstance(meta, dict) else None
    calls.append(CallRecord(host, from_cache, datetime.fromtimestamp(fetched_at, UTC), as_of))


class HttpClient:
    def __init__(
        self,
        cache: ResponseCache | None = None,
        client: httpx.Client | None = None,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
    ):
        self.cache = cache
        self.client = client or httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT})
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._last_call: dict[str, float] = {}
        self._lock = threading.Lock()

    def _wait_for_slot(self, host: str, min_interval: float) -> None:
        if min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            wait = self._last_call.get(host, 0.0) + min_interval - now
            self._last_call[host] = now + max(wait, 0.0)
        if wait > 0:
            telemetry.rate_limit_wait(host, wait)
            time.sleep(wait)

    def _fetch(self, url: str, params: dict[str, Any], min_interval: float) -> httpx.Response:
        host = urlparse(url).netloc
        for attempt in range(self.max_retries + 1):
            self._wait_for_slot(host, min_interval)
            try:
                response = self.client.get(url, params=params)
            except httpx.TransportError as exc:
                if attempt == self.max_retries:
                    raise ApiError(f"{host}: network error: {exc}") from exc
                telemetry.api_retry(host, "network")
            else:
                if response.status_code not in RETRY_STATUSES or attempt == self.max_retries:
                    return response
                telemetry.api_retry(host, str(response.status_code))
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    time.sleep(int(retry_after))
                    continue
            time.sleep(self.backoff_seconds * 2**attempt)
        raise AssertionError("unreachable")

    def _get(
        self,
        kind: str,
        namespace: str,
        url: str,
        params: dict[str, Any],
        secret_params: dict[str, Any] | None,
        min_interval: float,
        not_found_ok: bool,
    ) -> Any:
        key = make_key(f"{namespace}:{kind}", url, params)
        host = urlparse(url).netloc
        if self.cache is not None:
            entry = self.cache.get_entry(key)
            if entry is not None:
                stored_at, cached = entry
                value = None if cached == _NOT_FOUND else cached
                _record(host, True, stored_at, value)
                telemetry.api_request(host, "cache_hit")
                return value

        sent = {**params, **{k: v for k, v in (secret_params or {}).items() if v}}
        started = time.perf_counter()
        try:
            response = self._fetch(url, sent, min_interval)
        except ApiError:
            telemetry.api_request(host, "network_error", time.perf_counter() - started)
            raise
        fetched_at = time.time()
        seconds = time.perf_counter() - started

        if response.status_code == 404 and not_found_ok:
            telemetry.api_request(host, "not_found", seconds)
            value = None
        elif response.status_code >= 400:
            telemetry.api_request(host, "http_error", seconds)
            raise ApiError(f"{host} returned HTTP {response.status_code}: {response.text[:300]}")
        else:
            telemetry.api_request(host, "ok", seconds)
            value = response.json() if kind == "json" else response.text

        if self.cache is not None:
            self.cache.set(key, namespace, _NOT_FOUND if value is None else value, stored_at=fetched_at)
        _record(host, False, fetched_at, value)
        log.debug("fetched %s %s", host, urlparse(url).path)
        return value

    def get_json(
        self,
        namespace: str,
        url: str,
        params: dict[str, Any],
        *,
        secret_params: dict[str, Any] | None = None,
        min_interval: float = 0.0,
        not_found_ok: bool = False,
    ) -> Any:
        """GET a JSON response. Returns None for a 404 when ``not_found_ok`` is set."""
        return self._get("json", namespace, url, params, secret_params, min_interval, not_found_ok)

    def get_text(
        self,
        namespace: str,
        url: str,
        params: dict[str, Any],
        *,
        secret_params: dict[str, Any] | None = None,
        min_interval: float = 0.0,
    ) -> str:
        return self._get("text", namespace, url, params, secret_params, min_interval, False)


_default: HttpClient | None = None


def default_client() -> HttpClient:
    """The process-wide client, with the on-disk cache."""
    global _default
    if _default is None:
        _default = HttpClient(cache=ResponseCache())
    return _default
