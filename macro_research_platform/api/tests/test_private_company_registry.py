"""Private-company discovery: Companies House adapter (offline, synthetic fixtures in the documented format), separate
evidenced classifications, explicit failures, and the shortlist's identity / duplicate / version / idempotency rules.
Nothing here calls the live register; passing these tests does not show the live integration works."""
import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "companies_house"


def load(name):
    return json.loads((FIX / name).read_text())


class Resp:
    def __init__(self, status=200, body=None, text=None):
        self.status_code, self._body, self._text = status, body, text

    def json(self):
        if self._text is not None:
            raise ValueError("not json")
        return self._body


@pytest.fixture
def ch(monkeypatch):
    import requests
    from api.pe.registry import companies_house as m
    m._cache.clear()
    calls = []
    routes = {}

    def get(url, params=None, auth=None, timeout=None, headers=None):
        calls.append({"url": url, "params": dict(params or {}), "auth_user_set": bool(auth and auth[0]), "timeout": timeout})
        path = url.replace(m.BASE, "")
        r = routes.get(path)
        if r is None:
            return Resp(404, {})
        return r() if callable(r) else r
    monkeypatch.setattr(m, "api_key", lambda: "fixture-key-not-real")
    monkeypatch.setattr(requests, "get", get)
    yield m, routes, calls
    m._cache.clear()


def test_search_sends_bounded_registry_filters_with_private_defaults(ch):
    m, routes, calls = ch
    routes["/advanced-search/companies"] = Resp(200, load("search_page1.json"))
    out = m.ADAPTER.search({"name": "example", "location": "Leeds", "sic": ["28990"], "incorporated_from": "2010-01-01"}, start=0, size=500)
    p = calls[0]["params"]
    assert p["company_type"] == "ltd" and p["company_status"] == "active"          # default: active private limited
    assert p["company_name_includes"] == "example" and p["location"] == "Leeds" and p["sic_codes"] == "28990"
    assert p["size"] == 100 and p["start_index"] == 0                             # page size capped
    assert calls[0]["auth_user_set"] and calls[0]["timeout"] == m.TIMEOUT
    assert out["total"] == 3 and len(out["items"]) == 3 and out["source"] == m.SOURCE and out["retrieved_at"]
    first = out["items"][0]
    assert first["identity"]["key"] == "GB:companies_house:09999901" and "symbol" not in first
    assert first["registered_office"]["label"].startswith("Registered office")


def test_classifications_are_separate_and_never_claim_listing_or_availability(ch):
    m, routes, _ = ch
    routes["/advanced-search/companies"] = Resp(200, load("search_page1.json"))
    items = {i["number"]: i for i in m.ADAPTER.search({"name": "example"})["items"]}
    ltd, plc, liq = items["09999901"], items["09999902"], items["SC999903"]
    for i in (ltd, plc, liq):
        c = i["classification"]
        assert set(c) == {"legal_type", "operating_status", "exchange_listing", "parent_ownership", "deal_availability"}
        assert c["exchange_listing"]["value"] == "unknown" and c["deal_availability"]["value"] == "no_evidence"
        assert c["legal_type"]["source"] == m.SOURCE and c["legal_type"]["retrieved_at"]
    assert ltd["target"]["status"] == "private_business_identified"
    assert "ownership not yet checked" in ltd["target"]["caveats"]
    assert plc["target"]["status"] == "needs_review" and "not necessarily exchange-listed" in plc["classification"]["legal_type"]["label"]
    assert liq["target"]["status"] == "needs_review"


def test_a_subsidiary_of_a_corporate_group_is_not_an_identified_independent_target(ch):
    m, routes, _ = ch
    routes["/company/09999901"] = Resp(200, load("profile_09999901.json"))
    routes["/company/09999901/filing-history"] = Resp(200, load("filings_09999901.json"))
    routes["/company/09999901/persons-with-significant-control"] = Resp(200, load("psc_corporate.json"))
    routes["/company/09999901/charges"] = Resp(200, load("charges_09999901.json"))
    p = m.ADAPTER.profile("9999901")                                             # number padded to 8 characters
    s = p["summary"]
    assert s["number"] == "09999901"
    assert s["classification"]["parent_ownership"]["value"] == "corporate_controller"
    assert s["target"]["status"] == "needs_review" and any("corporate" in r for r in s["target"]["reasons"])
    assert p["accounts"]["last_made_up_to"] == "2026-03-31" and "not verify" in p["accounts"]["note"]
    assert p["charges"]["outstanding"] == 1 and p["charges"]["total"] == 2
    assert p["control"]["items"][0]["natures_of_control"][0] == "ownership-of-shares-75-to-100-percent"
    assert "not inferred" in p["control"]["note"]
    assert p["filings"]["items"][0]["url"].endswith("/filing-history/MzAwMDAwMDAwMWFkaXF6a2N4")
    flat = json.dumps(p).lower()
    for k in ('"revenue"', '"ebitda"', '"employees"', '"valuation"', '"market_cap"', '"price"'):
        assert k not in flat                                                    # nothing financial invented


def test_individual_controllers_keep_the_identified_status(ch):
    m, routes, _ = ch
    routes["/company/09999901"] = Resp(200, load("profile_09999901.json"))
    routes["/company/09999901/persons-with-significant-control"] = Resp(200, load("psc_individuals.json"))
    p = m.ADAPTER.profile("09999901")
    assert p["summary"]["classification"]["parent_ownership"]["value"] == "individual_controllers"
    assert p["summary"]["target"]["status"] == "private_business_identified"
    assert p["filings"]["total"] == 0 and p["charges"]["total"] == 0                # unpublished sections stay empty, not invented


@pytest.mark.parametrize("status,code,retryable", [(401, "credentials_rejected", False), (429, "rate_limited", True),
                                                   (503, "provider_unavailable", True)])
def test_provider_failures_are_explicit(ch, status, code, retryable):
    m, routes, _ = ch
    routes["/advanced-search/companies"] = Resp(status, {})
    with pytest.raises(m.RegistryError) as e:
        m.ADAPTER.search({"name": "x"})
    assert e.value.code == code and e.value.retryable is retryable


def test_malformed_response_and_missing_key(ch, monkeypatch):
    m, routes, _ = ch
    routes["/advanced-search/companies"] = Resp(200, text="<html>")
    with pytest.raises(m.RegistryError) as e:
        m.ADAPTER.search({"name": "x"})
    assert e.value.code == "malformed_response"
    monkeypatch.setattr(m, "api_key", lambda: None)
    m._cache.clear()
    with pytest.raises(m.MissingCredentials) as e2:
        m.ADAPTER.search({"name": "x"})
    assert e2.value.status == 424 and "COMPANIES_HOUSE_API_KEY" in str(e2.value)


def test_invalid_criteria_are_refused_before_any_request(ch):
    m, _, calls = ch
    for f in ({}, {"sic": ["abc"]}, {"name": "x", "incorporated_from": "2020-01-01", "incorporated_to": "2019-01-01"}):
        with pytest.raises(ValueError):
            m.ADAPTER.search(f)
    with pytest.raises(ValueError):
        m.normalise_number("12345678901")
    assert calls == []


def test_search_results_are_cached_within_ttl(ch):
    m, routes, calls = ch
    routes["/advanced-search/companies"] = Resp(200, load("search_page1.json"))
    m.ADAPTER.search({"name": "example"})
    m.ADAPTER.search({"name": "example"})
    assert len(calls) == 1


# ── shortlist: identity, evidence, duplicates, versions, idempotent saves, migration ──────────────────────────────
@pytest.fixture
def fund_db(tmp_path, monkeypatch):
    from api import funds
    db = tmp_path / "fund.db"
    monkeypatch.setattr(funds, "db_path", lambda *a, **k: str(db))
    return db


def _company(**kw):
    body = {"kind": "company", "name": "EXAMPLE ENGINEERING LIMITED", "subtype": "growth", "country": "United Kingdom",
            "sector": "28990", "currency": "GBP", "stage": "Research", "source_url": "", "as_of": None, "nav_date": None,
            "notes": "", "checks": [], "values": {},
            "identity": {"jurisdiction": "GB", "registry": "companies_house", "number": "9999901"},
            "registry_snapshot": {"retrieved_at": "2026-11-14T10:00:00+00:00", "status": "active"},
            "deal_status": "identified", "deal_evidence": []}
    body.update(kw)
    return body


def test_private_company_saves_without_a_ticker_and_keeps_missing_financials_missing(fund_db):
    from api.pe import opportunities as o
    r = o.save("pm", _company())
    assert r["identity"]["key"] == "GB:companies_house:09999901" and r["listing_class"] == "private_registry"
    assert r["analysis"]["status"] == "Incomplete inputs" and "revenue" in r["analysis"]["missing"]
    assert r["registry_evidence"][0]["retrieved_at"] == "2026-11-14T10:00:00+00:00" and r["version"] == 1


def test_duplicate_identity_conflicts_and_points_at_the_existing_record(fund_db):
    from api.pe import opportunities as o
    first = o.save("pm", _company())
    with pytest.raises(o.Conflict) as e:
        o.save("analyst", _company(identity={"jurisdiction": "gb", "registry": "companies_house", "number": "09999901"}))
    assert e.value.existing_id == first["id"]


def test_stale_version_is_refused_and_original_evidence_is_preserved(fund_db):
    from api.pe import opportunities as o
    r = o.save("pm", _company())
    r2 = o.save("pm", _company(registry_snapshot={"retrieved_at": "2026-11-15T09:00:00+00:00"}), r["id"], 1)
    assert r2["version"] == 2 and [x["retrieved_at"] for x in r2["registry_evidence"]] == ["2026-11-14T10:00:00+00:00", "2026-11-15T09:00:00+00:00"]
    with pytest.raises(o.Conflict) as e:
        o.save("analyst", _company(), r["id"], 1)
    assert e.value.current_version == 2
    with pytest.raises(ValueError, match="cannot be changed"):
        o.save("pm", _company(identity={"jurisdiction": "GB", "registry": "companies_house", "number": "09999902"}), r["id"], 2)


def test_a_repeated_create_with_the_same_request_id_is_not_duplicated(fund_db):
    from api.pe import opportunities as o
    a = o.save("pm", _company(), request_id="req-12345678")
    b = o.save("pm", _company(), request_id="req-12345678")
    assert b["id"] == a["id"] and b.get("replayed")
    assert o.by_request("req-12345678")["id"] == a["id"]
    with pytest.raises(LookupError):
        o.by_request("req-never-sent")


def test_documented_status_needs_dated_evidence(fund_db):
    from api.pe import opportunities as o
    with pytest.raises(ValueError, match="dated evidence"):
        o.save("pm", _company(deal_status="documented"))
    r = o.save("pm", _company(deal_status="documented", deal_evidence=[{"url": "https://example.org/sale-notice", "date": "2026-11-01"}]))
    assert r["deal_status"] == "documented"


def test_legacy_listed_rows_survive_migration_and_are_classified_separately(fund_db):
    import sqlite3
    c = sqlite3.connect(fund_db)
    c.execute("CREATE TABLE pe_opportunities(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, body TEXT NOT NULL, analysis TEXT NOT NULL, owner TEXT, updated_at TEXT)")
    legacy = {"kind": "company", "name": "Listed Co", "subtype": "growth", "source_url": "https://finance.yahoo.com/quote/ABC/",
              "stage": "Research", "values": {}, "checks": []}
    c.execute("INSERT INTO pe_opportunities(kind,name,body,analysis,owner,updated_at) VALUES('company','Listed Co',?,?,'pm','2026-10-01')",
              (json.dumps(legacy), json.dumps({"status": "Incomplete inputs"})))
    c.commit(); c.close()
    from api.pe import opportunities as o
    rows = o.list_opportunities("company")
    assert rows[0]["name"] == "Listed Co" and rows[0]["listing_class"] == "listed_proxy" and rows[0]["version"] == 1
    assert rows[0]["deal_status"] == "identified"


def test_manual_record_for_an_unsupported_jurisdiction_needs_a_source(fund_db):
    from api.pe import opportunities as o
    with pytest.raises(ValueError, match="source link"):
        o.save("pm", _company(identity={"jurisdiction": "DE", "registry": "manual", "number": "HRB12345"}))
    r = o.save("pm", _company(identity={"jurisdiction": "DE", "registry": "manual", "number": "HRB12345"},
                              source_url="https://www.handelsregister.de/"))
    assert r["listing_class"] == "manual_record" and r["identity"]["key"] == "DE:manual:HRB12345"
