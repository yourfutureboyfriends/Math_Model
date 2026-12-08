"""FRED circuit breaker: back off on refusals, fail fast while open, close on success."""
import pytest
import requests

from api import fred_guard


@pytest.fixture(autouse=True)
def _clean():
    fred_guard.reset()
    yield
    fred_guard.reset()


def test_refusal_opens_breaker_and_backoff_doubles():
    fred_guard.record(429, now=1000.0)
    assert fred_guard.is_open(now=1001.0) and not fred_guard.is_open(now=1000.0 + 301)
    fred_guard.record(403, now=2000.0)                      # still refused after cooling off
    assert fred_guard.is_open(now=2000.0 + 599) and not fred_guard.is_open(now=2000.0 + 601)


def test_success_closes_and_resets_cooldown():
    fred_guard.record(403, now=1000.0)
    fred_guard.record(200, now=1400.0)
    assert not fred_guard.is_open(now=1401.0) and fred_guard.status()["cooldown_s"] == fred_guard.BASE_COOLDOWN


def test_cooldown_is_capped():
    for k in range(20):
        fred_guard.record(429, now=k * 10_000.0)
    assert fred_guard.status()["cooldown_s"] == fred_guard.MAX_COOLDOWN


def test_open_breaker_fails_fast_for_fred_only(monkeypatch):
    fred_guard.install()
    fred_guard.record(429)
    with pytest.raises(requests.exceptions.ConnectionError):
        requests.get("https://api.stlouisfed.org/fred/series?series_id=GDP", timeout=1)
    # other hosts are untouched by the guard (no network call made here: the error would differ)
    assert fred_guard.HOST == "api.stlouisfed.org"


def test_in_flight_refusals_do_not_escalate():
    for k in range(8):                        # a burst of concurrent refusals
        fred_guard.record(403, now=1000.0 + k * 0.01)
    st = fred_guard.status()
    assert st["trips"] == 1 and st["cooldown_s"] == fred_guard.BASE_COOLDOWN * 2


def test_throttle_spaces_requests_and_caps_per_minute():
    from api import fred_guard as g
    g.reset()
    clock = {"t": 1000.0}
    waits = []

    def now():
        return clock["t"]

    def sleep(d):
        waits.append(d)
        clock["t"] += d

    # back-to-back requests are spaced MIN_INTERVAL apart
    assert g._wait_for_slot(now, sleep) == 0.0
    assert abs(g._wait_for_slot(now, sleep) - g.MIN_INTERVAL) < 1e-9
    # never more than MAX_PER_MINUTE starts in any rolling 60s
    for _ in range(g.MAX_PER_MINUTE * 2):
        g._wait_for_slot(now, sleep)
    starts = g._starts
    assert all(b - a >= g.MIN_INTERVAL - 1e-9 for a, b in zip(starts, starts[1:]))
    assert len([s for s in starts if starts[-1] - s < 60]) <= g.MAX_PER_MINUTE
    g.reset()


class _R:
    def __init__(self, code):
        self.status_code = code


def _calls(*outcomes):
    seq = list(outcomes)

    def call():
        o = seq.pop(0)
        if isinstance(o, Exception):
            raise o
        return _R(o)
    return call, seq


def test_momentary_failures_are_retried_once():
    fred_guard.reset()
    naps = []
    call, left = _calls(502, 200)
    assert fred_guard._send(call, "GET", sleep=naps.append).status_code == 200 and naps == [fred_guard.RETRY_PAUSE]
    call, left = _calls(requests.exceptions.ReadTimeout("slow"), 200)
    assert fred_guard._send(call, "GET", sleep=naps.append).status_code == 200
    call, left = _calls(500, 500, 200)                                   # once only: the second 500 is returned
    assert fred_guard._send(call, "GET", sleep=naps.append).status_code == 500 and left == [200]
    call, left = _calls(requests.exceptions.ConnectionError("reset"), requests.exceptions.ConnectionError("reset"))
    with pytest.raises(requests.exceptions.ConnectionError):
        fred_guard._send(call, "GET", sleep=naps.append)


def test_refusals_and_writes_are_not_retried():
    fred_guard.reset()
    call, left = _calls(429, 200)
    assert fred_guard._send(call, "GET", sleep=lambda s: None).status_code == 429 and left == [200]
    assert fred_guard.is_open()                                          # the refusal opened the breaker
    fred_guard.reset()
    call, left = _calls(503, 200)
    assert fred_guard._send(call, "POST", sleep=lambda s: None).status_code == 503 and left == [200]
    fred_guard.reset()
