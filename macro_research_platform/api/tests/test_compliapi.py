"""The extra sanctions lists through CompliAPI (api/compliapi.py): matches mapped to decisions, the 30-day cache, the
monthly budget and quota, failures that warn rather than pass, clearances, and the key never sent anywhere else."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from api import compliapi as ca
from api import sanctions as sx
from api.tests.test_sanctions_and_personal import fund_db, lists  # noqa: F401

NOW = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
EU = {"list": "eu_fsf", "list_name": "EU consolidated financial sanctions list", "list_type": "sanctions", "match": "exact",
      "score": 100.0, "name": "ACME DEFENCE HOLDINGS", "value": "ACME DEFENCE HOLDINGS", "metadata": {"programs": "RUS"}}
PART = {**EU, "list": "un_sc", "list_name": "UN Security Council", "score": 88.0, "name": "ACME DEFENCE GROUP"}
CSL = {**EU, "list": "us_csl", "list_name": "US CSL", "list_type": "risk", "score": 100.0, "metadata": {"list": "Entity List"}}


class Resp:
    def __init__(self, code, body=None):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


@pytest.fixture()
def app_db(tmp_path, monkeypatch):
    from api.core import app_db
    p = str(tmp_path / "app.db")
    monkeypatch.setattr(app_db, "app_db_path", lambda: p)
    monkeypatch.setenv("COMPLIAPI_KEY", "test-key")
    monkeypatch.delenv("MACRO_TEST_OFFLINE", raising=False)
    monkeypatch.setenv("COMPLIAPI_MONTHLY_BUDGET", "2")
    ca._ready.clear()
    yield p
    ca._ready.clear()


def fake(code=200, matches=()):
    calls = []

    def get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers))
        return Resp(code, {"matches": list(matches), "lists_checked": ["eu_fsf"]})
    return get, calls


def test_decisions_from_matches():
    got = {m["list"]: m for m in ca.interpret({"matches": [EU, PART, CSL, EU]})}
    assert len(got) == 3                                                       # the duplicate EU entry counted once
    assert got["EU consolidated financial sanctions list"]["decision"] == "BLOCK"
    assert got["UN Security Council"]["decision"] == "WARN" and "part of the name" in got["UN Security Council"]["reason"]
    assert got["US CSL"]["decision"] == "WARN" and "restricted-party" in got["US CSL"]["reason"]
    assert all(len(m["entity"]) <= 40 and m["entity"].startswith("CAPI:") for m in got.values())


def test_request_cache_and_budget(app_db):
    get, calls = fake(matches=[EU])
    r = ca.lookup("Acme Defence Holdings", get=get, now=NOW)
    assert r["checked"] and not r["cached"] and r["matches"][0]["decision"] == "BLOCK"
    url, params, headers = calls[0]
    assert url == ca.URL and headers["Authorization"] == "Bearer test-key"
    assert params["name"] == "Acme Defence Holdings" and params["type"] == "entity" and "eu_fsf" in params["lists"]
    assert "ofac" not in params["lists"].split(",")                           # held locally already
    again = ca.lookup("ACME DEFENCE HOLDINGS LTD", get=get, now=NOW + timedelta(days=29))
    assert again["cached"] and len(calls) == 1                                 # same normalised name: no new request
    ca.lookup("Other Co", get=get, now=NOW)
    assert ca.usage(NOW)["used"] == 2
    spent = ca.lookup("Third Co", get=get, now=NOW)
    assert not spent["checked"] and "used" in spent["note"] and len(calls) == 2  # budget spent: nothing sent
    ca.lookup("Acme Defence Holdings", get=get, now=NOW + timedelta(days=31))   # expired, and a new month
    assert len(calls) == 3 and ca.usage(NOW + timedelta(days=31))["used"] == 1 and ca.usage(NOW)["used"] == 2


@pytest.mark.parametrize("code,word", [(429, "quota"), (401, "refused"), (503, "HTTP 503")])
def test_failures_say_not_checked(app_db, code, word):
    get, _ = fake(code=code)
    r = ca.lookup("Acme", get=get, now=NOW)
    assert not r["checked"] and word in r["note"]
    if code == 429:
        assert ca.usage(NOW)["exhausted"] and not ca.lookup("Beta", get=get, now=NOW)["checked"]


def test_network_error_and_disabled(app_db, monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("down")
    assert "didn't answer" in ca.lookup("Acme", get=boom, now=NOW)["note"]
    monkeypatch.delenv("COMPLIAPI_KEY")
    assert not ca.enabled() and "not configured" in ca.lookup("Acme", get=boom)["note"]
    assert ca.usage()["configured"] is False


def test_screen_uses_extra_lists_and_clearance(lists, fund_db, app_db, monkeypatch):  # noqa: F811
    get, calls = fake(matches=[EU])
    real = ca.lookup
    monkeypatch.setattr(ca, "lookup", lambda name: real(name, get=get, now=NOW))
    r = sx.screen("ACME", "BUY", name="Acme Defence Holdings")
    assert r["decision"] == "BLOCK" and "extra lists" in r["checked"] and r["extra"]["checked"]
    eid = next(m["entity"] for m in r["matches"] if m.get("source") == "CompliAPI")
    sx.clear("ACME", eid, "different company: US-listed toolmaker, LEI checked", "cco")
    assert sx.screen("ACME", "BUY", name="Acme Defence Holdings")["decision"] == "PASS"
    assert len(calls) == 1                                                     # second screen served from the cache


def test_screen_warns_when_extra_lists_unchecked(lists, fund_db, app_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ca, "lookup", lambda name: {"checked": False, "matches": [], "note": "extra lists (EU, UN …) not checked — x"})
    r = sx.screen("ZZZZ", "BUY", name="Plain Widgets Inc")
    assert r["decision"] == "WARN" and any("not checked" in x for x in r["reasons"])
    monkeypatch.delenv("COMPLIAPI_KEY")
    assert sx.screen("ZZZZ", "BUY", name="Plain Widgets Inc")["decision"] == "PASS"   # not configured: no warning

