"""Standard-library HTTPS client: bounded retries, jittered exponential backoff,
``Retry-After`` support and per-host rate limiting.

The raw response bytes are returned unchanged so that they can be archived
exactly as received (see :mod:`gbgrid.io`).
"""
from __future__ import annotations

import email.utils
import json
import logging
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlsplit

from . import __version__

log = logging.getLogger(__name__)

USER_AGENT = f"gb-grid-risk-data/{__version__} (open research dataset; python-urllib)"
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
#: Conservative default spacing between requests to the same host (seconds).
DEFAULT_MIN_INTERVAL = {"data.elexon.co.uk": 0.5, "api.neso.energy": 1.0}
KEPT_HEADERS = ("content-type", "date", "etag", "last-modified", "cache-control", "x-request-id")


@dataclass(frozen=True)
class HttpResult:
    url: str
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)

    def json(self):
        return json.loads(self.body)


class RateLimiter:
    """Enforce a minimum interval between successive requests to each host."""

    def __init__(self, min_interval: dict[str, float] | float | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        env = os.environ.get("GBGRID_MIN_REQUEST_INTERVAL")
        if env:
            min_interval = float(env)
        self._interval = DEFAULT_MIN_INTERVAL if min_interval is None else min_interval
        self._last: dict[str, float] = {}
        self._clock, self._sleep = clock, sleep

    def interval(self, host: str) -> float:
        if isinstance(self._interval, (int, float)):
            return float(self._interval)
        return float(self._interval.get(host, 1.0))

    def wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            remaining = self.interval(host) - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        self._last[host] = self._clock()


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        parsed = email.utils.parsedate_to_datetime(value)
        return max(0.0, parsed.timestamp() - time.time()) if parsed else None


class HttpClient:
    """GET-only HTTPS client used by every source connector."""

    def __init__(self, retries: int = 5, timeout: float = 60, backoff_base: float = 1.0,
                 backoff_cap: float = 60.0, rate_limiter: RateLimiter | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 opener: Callable = urllib.request.urlopen, expect_json: bool = True):
        if retries < 1:
            raise ValueError("retries must be >= 1")
        self.retries, self.timeout = retries, timeout
        self.backoff_base, self.backoff_cap = backoff_base, backoff_cap
        self.sleep, self.opener, self.expect_json = sleep, opener, expect_json
        self.rate_limiter = rate_limiter or RateLimiter(sleep=sleep)
        self.request_count = 0

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        jittered = random.uniform(0, min(self.backoff_cap, self.backoff_base * 2 ** attempt))
        return max(jittered, retry_after or 0.0)

    def get(self, url: str) -> HttpResult:
        if not url.startswith("https://"):
            raise ValueError("Only HTTPS sources are supported")
        host = urlsplit(url).hostname or ""
        last_error: Exception | None = None
        for attempt in range(self.retries):
            retry_after = None
            self.rate_limiter.wait(host)
            self.request_count += 1
            try:
                request = urllib.request.Request(
                    url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
                with self.opener(request, timeout=self.timeout) as response:
                    body = response.read()
                    headers = {k.lower(): v for k, v in response.headers.items()
                               if k.lower() in KEPT_HEADERS}
                    status = getattr(response, "status", 200)
                if self.expect_json:
                    json.loads(body)  # malformed or truncated JSON is retried
                return HttpResult(url=url, status=status, body=body, headers=headers)
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code not in RETRYABLE_STATUS:
                    raise
                retry_after = _retry_after_seconds(exc.headers.get("Retry-After") if exc.headers else None)
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as exc:
                # ValueError covers json.JSONDecodeError and http.client.IncompleteRead
                last_error = exc
            if attempt < self.retries - 1:
                delay = self._backoff(attempt, retry_after)
                log.warning("retrying request", extra={"fields": {
                    "url": url, "attempt": attempt + 1, "delay_s": round(delay, 2), "error": repr(last_error)}})
                self.sleep(delay)
        raise RuntimeError(f"Unable to fetch {url} after {self.retries} attempts: {last_error!r}")


def get_json(url: str, retries: int = 4, timeout: float = 35):
    """Backward-compatible helper returning parsed JSON."""
    return HttpClient(retries=retries, timeout=timeout).get(url).json()
