"""A provider that refuses the request (no key, endpoint not in the plan) is reported as a final 424 with the reason,
not as a transient 502 "try again shortly" that the page would keep retrying."""
import asyncio

import pytest
from fastapi import HTTPException


class _Resp:
    status_code, text = 401, ""

    def json(self):
        return {}


def test_a_plan_refusal_is_final_and_says_why(monkeypatch):
    import requests
    from api.marketdata import core
    from api.providers import benzinga
    from api.routers import marketdata
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn: fn())
    monkeypatch.setattr(benzinga, "api_key", lambda: "test-key-not-real")
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp())
    with pytest.raises(HTTPException) as e:
        asyncio.run(marketdata.mkt_extended_hours(session="PRE_MARKET", min_cap=5e8))
    assert e.value.status_code == 424
    assert "not in the key's plan" in e.value.detail and "try again" not in e.value.detail


def test_a_transient_provider_failure_stays_retryable(monkeypatch):
    import requests
    from api.marketdata import core
    from api.providers import benzinga
    from api.routers import marketdata

    class R(_Resp):
        status_code = 500
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn: fn())
    monkeypatch.setattr(benzinga, "api_key", lambda: "test-key-not-real")
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    with pytest.raises(HTTPException) as e:
        asyncio.run(marketdata.mkt_extended_hours(session="PRE_MARKET", min_cap=5e8))
    assert e.value.status_code == 502
