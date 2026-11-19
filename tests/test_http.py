import io
import urllib.error

import pytest

from gbgrid.http import HttpClient, RateLimiter


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body, self.status = body, status
        self.headers = {"Content-Type": "application/json", "ETag": "abc"}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://x.test/", code, "err", headers, io.BytesIO(b""))


def make_client(outcomes, **kw):
    sleeps, calls = [], []

    def opener(request, timeout):
        calls.append(request.full_url)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return FakeResponse(outcome)

    client = HttpClient(opener=opener, sleep=sleeps.append,
                        rate_limiter=RateLimiter(0, sleep=lambda s: None), **kw)
    return client, sleeps, calls


def test_retries_transient_errors_then_succeeds():
    client, sleeps, calls = make_client([http_error(503), http_error(429, "7"), b'{"ok": true}'])
    result = client.get("https://x.test/a")
    assert result.json() == {"ok": True}
    assert len(calls) == 3 and len(sleeps) == 2
    assert sleeps[1] >= 7  # Retry-After honoured
    assert result.headers["etag"] == "abc"


def test_non_retryable_error_raises_immediately():
    client, sleeps, calls = make_client([http_error(404)])
    with pytest.raises(urllib.error.HTTPError):
        client.get("https://x.test/a")
    assert len(calls) == 1 and not sleeps


def test_malformed_json_is_retried_and_then_fails():
    client, sleeps, calls = make_client([b"{trunc", b"{trunc", b"{trunc"], retries=3)
    with pytest.raises(RuntimeError, match="after 3 attempts"):
        client.get("https://x.test/a")
    assert len(calls) == 3 and len(sleeps) == 2  # no pointless sleep after final attempt


def test_backoff_is_bounded():
    client, sleeps, _ = make_client([http_error(500)] * 4 + [b"{}"], retries=5, backoff_cap=3)
    client.get("https://x.test/a")
    assert all(0 <= s <= 3 for s in sleeps)


def test_plain_http_rejected():
    with pytest.raises(ValueError):
        HttpClient().get("http://insecure.test/")


def test_rate_limiter_spaces_requests_per_host():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    limiter = RateLimiter({"a.test": 1.0, "b.test": 0.5}, clock=lambda: now[0], sleep=sleep)
    limiter.wait("a.test")
    limiter.wait("b.test")
    now[0] += 0.25
    limiter.wait("a.test")
    assert slept == [pytest.approx(0.75)]
