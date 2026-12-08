"""Worldwide private-company discovery: provider adapters on synthetic fixtures shaped like each source's live response
(names and numbers invented), classification, identity, partial failures, coverage and duplicate suggestions.
These are fixture tests; live read-only checks are recorded separately in docs/PRIVATE_COMPANY_SOURCES.md."""
import pytest

from api.pe.registry import http, model, service
from api.pe.registry.base import RegistryError
from api.pe.registry.providers import PROVIDERS, _cache


@pytest.fixture
def calls(monkeypatch, tmp_path):
    import api.core.app_db as app_db
    monkeypatch.setattr(app_db, "app_db_path", lambda: str(tmp_path / "reg.db"))
    _cache.clear()
    log, routes = [], {}

    def fake(provider, method, url, *, rate, params=None, json_body=None, auth=None, not_found_ok=False, read=None):
        log.append({"provider": provider, "url": url, "params": params, "body": json_body})
        for key, val in routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return val(params, json_body) if callable(val) else val
        if not_found_ok:
            return None
        raise LookupError("not found")
    monkeypatch.setattr(http, "request", fake)
    yield log, routes
    _cache.clear()


GLEIF_REC = lambda lei, name, country, form_other=None, form_id="XXXX", lang="en", registered_as="00012345": {
    "id": lei, "attributes": {"registration": {"status": "ISSUED"}, "entity": {
        "legalName": {"name": name, "language": lang}, "jurisdiction": country, "status": "ACTIVE",
        "legalForm": {"id": form_id, "other": form_other}, "registeredAs": registered_as, "registeredAt": {"id": "RA000585"},
        "creationDate": "2001-04-01T00:00:00Z", "category": "GENERAL",
        "otherNames": [{"name": "Example Trading", "language": "en", "type": "TRADING_OR_OPERATING_NAME"},
                       {"name": "Old Name KK", "language": "en", "type": "PREVIOUS_LEGAL_NAME"}],
        "transliteratedOtherNames": [{"name": "Rei Shoji Kabushiki Kaisha", "language": "ja-Latn"}],
        "legalAddress": {"addressLines": ["1-1 Example"], "city": "刈谷市", "country": country, "postalCode": "448-0000"},
        "headquartersAddress": {"addressLines": ["2-2 Example"], "city": "名古屋市", "country": country}}}}


def test_gleif_keeps_original_script_names_identifiers_and_does_not_infer_private(calls):
    log, routes = calls
    routes["/lei-records?"] = None
    routes["/entity-legal-forms/"] = {"data": {"attributes": {"names": [{"localName": "株式会社", "transliteratedName": "kabushiki kaisha"}]}}}
    routes["/lei-records"] = {"data": [GLEIF_REC("5299000EXAMPLE000001", "例商事株式会社", "JP", form_id="7QQ0", lang="ja")],
                              "meta": {"pagination": {"total": 1}}}
    r = PROVIDERS["gleif"].search({"name": "例商事", "country": "JP", "status": "active"}, 0, 20)
    it = r["items"][0]
    assert it["name"] == "例商事株式会社" and it["names"]["legal"]["script"] == "Cjk"
    assert it["names"]["transliterated"][0]["value"] == "Rei Shoji Kabushiki Kaisha"
    assert it["names"]["former"][0]["value"] == "Old Name KK" and it["names"]["trading"][0]["value"] == "Example Trading"
    assert it["identifiers"]["lei"] == "5299000EXAMPLE000001" and it["identifiers"]["local_registration_number"] == "00012345"
    assert it["addresses"]["registered_office"]["kind"] == "registered_office" and it["addresses"]["headquarters"]["city"] == "名古屋市"
    # 株式会社 covers listed and unlisted companies: classification stays unknown, never "private" from an LEI
    assert it["classification"]["category"]["value"] == "unknown"
    assert it["classification"]["exchange_listing"]["value"] == "unknown"
    q = next(c for c in log if c["url"].endswith("/lei-records"))["params"]
    assert q["filter[fulltext]"] == "例商事" and q["filter[entity.legalAddress.country]"] == "JP"


def test_gleif_parent_relationship_makes_a_group_member_not_an_independent_private_company(calls):
    _, routes = calls
    routes["/entity-legal-forms/"] = {"data": {"attributes": {"names": [{"localName": "Gesellschaft mit beschränkter Haftung"}]}}}
    routes["/direct-parent-reporting-exception"] = None
    routes["/ultimate-parent-reporting-exception"] = None
    routes["/direct-parent"] = {"data": {"id": "PARENTLEI00000000001", "attributes": {"entity": {"legalName": {"name": "Listed Parent AG"}, "legalAddress": {"country": "DE"}}}}}
    routes["/ultimate-parent"] = {"data": {"id": "PARENTLEI00000000001", "attributes": {"entity": {"legalName": {"name": "Listed Parent AG"}, "legalAddress": {"country": "DE"}}}}}
    routes["/lei-records/"] = {"data": GLEIF_REC("5299000EXAMPLE000002", "Beispiel GmbH", "DE", form_id="2HBR")}
    p = PROVIDERS["gleif"].profile("5299000EXAMPLE000002")
    assert p["classification"]["legal_form"]["value"] == "private"
    assert p["classification"]["parent_relationship"]["value"] == "has_parent"
    assert p["classification"]["category"]["value"] == "private_subsidiary"
    assert "Parent listing status is not recorded" in p["classification"]["parent_relationship"]["listing_note"]


def test_france_private_forms_financials_keep_currency_period_and_scope(calls):
    log, routes = calls
    routes["recherche-entreprises"] = {"total_results": 10000, "results": [{
        "siren": "012345678", "nom_raison_sociale": "EXEMPLE BOULANGERIE", "nature_juridique": "5710", "activite_principale": "10.71C",
        "etat_administratif": "A", "date_creation": "1999-01-04", "tranche_effectif_salarie": "12", "annee_tranche_effectif_salarie": "2024",
        "finances": {"2023": {"ca": 1200000, "resultat_net": 50000}, "2024": {"ca": 1300000, "resultat_net": None}},
        "complements": {"est_entrepreneur_individuel": False}, "dirigeants": [{"nom": "PERSON", "prenoms": "PRIVATE"}],
        "siege": {"adresse": "1 RUE EXEMPLE 75001 PARIS", "code_postal": "75001", "libelle_commune": "PARIS"}}]}
    r = PROVIDERS["fr_recherche"].search({"name": "boulangerie", "location": "75001", "employees_min": 20}, 0, 20)
    it = r["items"][0]
    assert it["identity"]["number"] == "012345678"                                     # leading zero preserved
    assert it["classification"]["category"]["value"] == "private_evidence"
    assert r["total_is_capped"] and "at least 10,000" in r["total_label"]
    fin = {(f["metric"], f["period"]): f for f in it["financials"]}
    assert fin[("revenue", "FY 2023")]["currency"] == "EUR" and fin[("revenue", "FY 2023")]["kind"] == "filed_financial_statements"
    assert ("net_income", "FY 2024") not in fin                                          # missing stays missing
    assert "not stated" in fin[("revenue", "FY 2023")]["scope"]
    assert it["employees"]["band"] == "20–49" and it["employees"]["as_of"] == "2024"
    assert "PERSON" not in str(it)                                                      # directors are not stored
    q = log[0]["params"]
    assert q["code_postal"] == "75001" and "12" in q["tranche_effectif_salarie"].split(",") and "01" not in q["tranche_effectif_salarie"]


def test_norway_group_flag_and_unsupported_filter_is_refused(calls):
    _, routes = calls
    routes["data.brreg.no"] = {"page": {"totalElements": 2}, "_embedded": {"enheter": [
        {"organisasjonsnummer": "912345678", "navn": "EKSEMPEL AS", "organisasjonsform": {"kode": "AS", "beskrivelse": "Aksjeselskap"},
         "erIKonsern": True, "naeringskode1": {"kode": "10.710"}, "harRegistrertAntallAnsatte": True, "antallAnsatte": 11,
         "registreringsdatoAntallAnsatteNAVAaregisteret": "2026-07-10", "forretningsadresse": {"adresse": ["Gate 1"], "poststed": "OSLO"}},
        {"organisasjonsnummer": "923456789", "navn": "ANNET AS", "organisasjonsform": {"kode": "AS"}, "erIKonsern": False}]}}
    r = service.search("no_brreg", "NO", {"name": "eksempel", "status": "active", "form": "private"}, 0, 20,
                       ["private_evidence", "private_group_member"])
    a, b = r["items"]
    assert a["classification"]["category"]["value"] == "private_group_member" and b["classification"]["category"]["value"] == "private_evidence"
    assert a["employees"]["count"] == 11 and a["industries"][0]["shared"]["section"] == "C"
    assert r["unapplied_filters"] == ["status"]                                         # shown, not pretended
    with pytest.raises(ValueError, match="municipality"):
        PROVIDERS["no_brreg"].search({"name": "x", "location": "Oslo"}, 0, 20)
    with pytest.raises(ValueError, match="cannot filter by: employees"):
        PROVIDERS["ie_cro"].search({"name": "x", "employees_min": 10}, 0, 20)


def test_default_results_hide_unknown_and_group_members_with_counts(calls):
    _, routes = calls
    routes["data.brreg.no"] = {"page": {"totalElements": 2}, "_embedded": {"enheter": [
        {"organisasjonsnummer": "912345678", "navn": "GRUPPE AS", "organisasjonsform": {"kode": "AS"}, "erIKonsern": True},
        {"organisasjonsnummer": "923456789", "navn": "FRI AS", "organisasjonsform": {"kode": "AS"}, "erIKonsern": False}]}}
    r = service.search("no_brreg", "NO", {"name": "as"}, 0, 20, [])
    assert [i["name"] for i in r["items"]] == ["FRI AS"] and r["hidden_on_this_page"] == {"private_group_member": 1}
    assert "not a worldwide total" in r["note"]


def test_czech_finnish_irish_and_singapore_classifications(calls):
    _, routes = calls
    routes["ares.gov.cz"] = {"pocetCelkem": 1, "ekonomickeSubjekty": [{"ico": "00529974", "obchodniJmeno": "Pekárna Příklad, s.r.o.",
                              "pravniForma": "112", "seznamRegistraci": {"stavZdrojeVr": "AKTIVNI"}, "czNace": ["10710"]}]}
    cz = PROVIDERS["cz_ares"].search({"name": "pekárna"}, 0, 10)["items"][0]
    assert cz["identity"]["number"] == "00529974" and cz["names"]["legal"]["value"] == "Pekárna Příklad, s.r.o."
    assert cz["classification"]["category"]["value"] == "private_evidence"
    routes["avoindata.prh.fi"] = {"totalResults": 1, "companies": [{"businessId": {"value": "0186573-5"}, "names": [{"name": "Esimerkki Oy", "type": "1"}],
        "companyForms": [{"type": "13", "descriptions": [{"languageCode": "3", "description": "Limited partnership"}], "endDate": "2011-01-02"},
                         {"type": "16", "descriptions": [{"languageCode": "3", "description": "Limited company"}], "registrationDate": "2011-01-03", "endDate": "2012-04-01"}],
        "status": "2", "endDate": "2012-04-01", "companySituations": []}]}
    fi = PROVIDERS["fi_prh"].search({"name": "esimerkki"}, 0, 100)["items"][0]
    assert fi["classification"]["legal_form"]["value"] == "private" and fi["status"] == "ceased"   # latest form, ceased company
    routes["opendata.cro.ie"] = {"result": {"total": 1, "records": [{"company_num": 470209, "company_name": "EXAMPLE BAKERY LIMITED",
        "company_status": "Normal ", "company_type": "LTD - Private Company Limited by Shares", "company_reg_date": "2009-05-01T00:00:00"}]}}
    ie = PROVIDERS["ie_cro"].search({"name": "bakery"}, 0, 25)["items"][0]
    assert ie["status"] == "active" and ie["classification"]["category"]["value"] == "private_evidence"
    routes["data.gov.sg"] = {"result": {"total": 1, "records": [{"uen": "202127175C", "entity_name": "EXAMPLE PTE. LTD.",
        "entity_type_desc": "Local Company", "uen_status_desc": "Registered", "issuance_agency_desc": "ACRA"}]}}
    sg = PROVIDERS["sg_uen"].search({"name": "example"}, 0, 25)["items"][0]
    assert sg["classification"]["category"]["value"] == "unknown"                       # not inferred from "PTE. LTD."
    assert "consistent with a private company" in sg["classification"]["legal_form"]["label"]


def test_identical_names_in_different_countries_are_different_companies():
    a = {"id": 1, "name": "Nordic Bakery AS", "identity": {"key": "NO:no_brreg:912345678", "jurisdiction": "NO"}, "identifiers": {}}
    cand = {"name": "Nordic Bakery Ltd", "identity": {"key": "IE:ie_cro:470209", "jurisdiction": "IE"}, "identifiers": {}}
    m = service.suggest_matches(cand, [a])
    assert m[0]["confidence"] == 0.1 and m[0]["blocking"] is False and "different jurisdiction" in m[0]["evidence"][0]


def test_lei_local_number_match_is_strong_and_blocking():
    national = {"id": 7, "name": "Beispiel GmbH", "identity": {"key": "DE:manual:HRB12345", "jurisdiction": "DE", "number": "HRB12345"}, "identifiers": {}}
    gleif = {"name": "BEISPIEL GMBH", "identity": {"key": "DE:gleif:5299000EXAMPLE000002", "jurisdiction": "DE"},
             "identifiers": {"lei": "5299000EXAMPLE000002", "local_registration_number": "HRB12345"}}
    m = service.suggest_matches(gleif, [national])
    assert m[0]["confidence"] >= 0.9 and m[0]["blocking"] and any("local registration number" in e for e in m[0]["evidence"])


def test_partial_failures_are_distinct_and_do_not_affect_other_providers(calls):
    _, routes = calls
    routes["data.brreg.no"] = RegistryError("no_brreg error (HTTP 503).", "unavailable", retryable=True, status=503)
    routes["ares.gov.cz"] = {"pocetCelkem": 0, "ekonomickeSubjekty": []}
    with pytest.raises(RegistryError) as e:
        service.search("no_brreg", "NO", {"name": "x"}, 0, 20, [])
    assert e.value.code == "unavailable"
    ok = service.search("cz_ares", "CZ", {"name": "x"}, 0, 20, [])
    assert ok["items"] == [] and ok["total"] == 0                                        # "no results" is not a failure
    with pytest.raises(LookupError, match="does not cover"):
        service.search("cz_ares", "FR", {"name": "x"}, 0, 20, [])
    with pytest.raises(ValueError, match="no name search is available"):
        service.search("ca_federal", "CA", {"name": "maple"}, 0, 20, [])


def test_missing_credentials_is_a_setup_state(monkeypatch):
    from api.pe.registry import companies_house as ch
    from api.pe.registry.base import MissingCredentials
    monkeypatch.setattr(ch, "api_key", lambda: None)
    with pytest.raises(MissingCredentials):
        service.search("gb_companies_house", "GB", {"name": "x"}, 0, 20, [])


def test_coverage_states_levels_honestly(tmp_path, monkeypatch):
    import api.core.app_db as app_db
    monkeypatch.setattr(app_db, "app_db_path", lambda: str(tmp_path / "c.db"))
    cov = service.coverage()
    lv = {c["country"]: c["level"] for c in cov["countries"]}
    assert lv["FR"] == "discovery" and lv["NO"] == "discovery" and lv["SG"] == "discovery" and lv["IE"] == "discovery"
    assert lv["CA"] == "lookup only" and lv["CN"].startswith("LEI holders only")
    assert {p["id"] for p in cov["providers"]} >= {"gleif", "fr_recherche", "no_brreg", "fi_prh", "ie_cro", "cz_ares", "sg_uen", "ca_federal"}


def test_shared_sector_mapping_records_method_and_certainty():
    s = model.nace_section("NAF rév.2", "10.71C")
    assert s["section"] == "C" and s["certainty"] == "exact" and "division 10" in s["method"]
    assert model.nace_section("NAF 2025", "62.01Z")["certainty"].startswith("approximate")
    assert model.nace_section("SSIC", "62011") is None                                  # not NACE-derived: no mapping claimed


def test_http_client_maps_refusal_rate_limit_and_malformed(monkeypatch, tmp_path):
    import requests
    import api.core.app_db as app_db
    monkeypatch.setattr(app_db, "app_db_path", lambda: str(tmp_path / "h.db"))
    monkeypatch.setattr(http, "_RETRY_DELAYS", (0.0, 0.0))

    class R:
        def __init__(self, code, body=None, bad=False):
            self.status_code, self.body, self.bad, self.headers = code, body, bad, {}

        def json(self):
            if self.bad:
                raise ValueError("x")
            return self.body
    seq = []
    monkeypatch.setattr(requests, "request", lambda *a, **k: seq.pop(0))
    seq[:] = [R(403)]
    with pytest.raises(RegistryError) as e:
        http.request("t1", "GET", "u", rate=100)
    assert e.value.code == "refused" and e.value.status == 424
    seq[:] = [R(503), R(503), R(200, {"ok": 1})]
    assert http.request("t2", "GET", "u", rate=100) == {"ok": 1}                       # bounded retries on reads
    seq[:] = [R(200, bad=True)]
    with pytest.raises(RegistryError) as e:
        http.request("t3", "GET", "u", rate=100)
    assert e.value.code == "malformed_response"
    seq[:] = [R(503)]
    with pytest.raises(RegistryError):
        http.request("t4", "POST", "u", rate=100)                                       # writes are never retried
    assert http.health()["t2"]["last_success"] and http.health()["t1"]["last_error_code"] == "refused"


# ── shortlist: stages, qualification, value sources, duplicates, tenant isolation ─────────────────────────────────
@pytest.fixture
def fund(tmp_path, monkeypatch):
    from api import funds
    state = {"db": str(tmp_path / "fund_a.db")}
    monkeypatch.setattr(funds, "db_path", lambda *a, **k: state["db"])
    return state


def body(**kw):
    b = {"kind": "company", "name": "Pekárna Příklad, s.r.o.", "subtype": "growth", "country": "Czech Republic", "sector": "",
         "currency": "CZK", "stage": "Research", "source_url": "", "as_of": None, "nav_date": None, "notes": "", "checks": [],
         "values": {}, "identity": {"jurisdiction": "CZ", "registry": "cz_ares", "number": "00529974"},
         "registry_snapshot": {"name": "Pekárna Příklad, s.r.o.", "identifiers": {"ico": "00529974"},
                               "classification": {"category": {"value": "private_evidence"}, "parent_relationship": {"value": "unknown"}},
                               "retrieved_at": "2026-11-14T12:00:00+00:00"},
         "deal_status": "identified", "deal_evidence": []}
    b.update(kw)
    return b


def test_stages_need_matching_dated_evidence_and_expired_evidence_is_labelled(fund):
    from datetime import date
    from api.pe import opportunities as o
    with pytest.raises(ValueError, match="investment rationale"):
        o.save("pm", body(deal_status="qualified"))
    with pytest.raises(ValueError, match="sale evidence"):
        o.save("pm", body(deal_status="sale_process", deal_evidence=[{"url": "https://example.org/x", "date": "2026-10-01", "kind": "fundraising"}]))
    r = o.save("pm", body(deal_status="sale_process", deal_evidence=[{"url": "https://example.org/teaser", "date": "2026-01-10", "kind": "sale",
                                                                       "valid_until": "2026-03-31", "confirmed": True}]))
    assert "EXPIRED" in o.deal_view(r, today=date(2026, 11, 14))
    assert "EXPIRED" not in o.deal_view(r, today=date(2026, 2, 1))
    r2 = o.save("pm", body(identity={"jurisdiction": "CZ", "registry": "cz_ares", "number": "00000001"}, name="Jiná s.r.o.",
                           deal_status="fundraising", deal_evidence=[{"url": "https://example.org/round", "date": "2026-11-01", "kind": "fundraising"}]))
    assert o.deal_view(r2).endswith("unconfirmed")


def test_qualification_and_value_sources_are_validated_and_listed(fund):
    from api.pe import opportunities as o
    r = o.save("pm", body(deal_status="qualified", qualification={"investment_rationale": "Regional leader", "geographic_fit": "CEE",
                                                                   "evidence_completeness": "partial", "next_review_date": "2027-01-15"},
                          values={"revenue": 5.0e7}, value_sources={"revenue": {"basis": "filed", "source": "Annual accounts FY2025", "as_of": "2025-12-31"}}))
    row = o.list_opportunities("company")[0]
    assert row["qualification"]["geographic_fit"] == "CEE" and row["deal_label"] == "Qualified research target"
    checks = {c["item"]: c["met"] for c in row["evidence_checklist"]}
    assert checks["Sourced financial evidence"] and checks["Private legal form evidenced by the source"]
    assert not checks["Parent / group relationship checked"]
    with pytest.raises(ValueError, match="basis"):
        o.save("pm", body(identity={"jurisdiction": "CZ", "registry": "cz_ares", "number": "00000002"}, value_sources={"revenue": {"basis": "guess"}}))
    with pytest.raises(ValueError, match="Evidence completeness"):
        o.save("pm", body(identity={"jurisdiction": "CZ", "registry": "cz_ares", "number": "00000003"}, qualification={"evidence_completeness": "great"}))
    assert r["identity"]["number"] == "00529974"


def test_a_probable_duplicate_needs_an_explicit_decision_that_is_kept(fund):
    import sqlite3
    from api.pe import opportunities as o
    national = o.save("pm", body(identity={"jurisdiction": "DE", "registry": "manual", "number": "HRB12345"}, name="Beispiel GmbH",
                                 source_url="https://www.handelsregister.de/", registry_snapshot={"name": "Beispiel GmbH", "identifiers": {}}))
    lei = body(identity={"jurisdiction": "DE", "registry": "gleif", "number": "5299000EXAMPLE000002"}, name="BEISPIEL GMBH",
               registry_snapshot={"name": "BEISPIEL GMBH", "identifiers": {"lei": "5299000EXAMPLE000002", "local_registration_number": "HRB12345"}})
    with pytest.raises(o.Conflict) as e:
        o.save("pm", lei)
    assert e.value.code == "possible_duplicate" and e.value.suggestions[0]["id"] == national["id"]
    with pytest.raises(o.Conflict) as e2:
        o.save("pm", lei, duplicate_resolution={"decision": "same", "other_id": national["id"]})
    assert e2.value.code == "resolved_same"
    c = sqlite3.connect(fund["db"])
    assert c.execute("SELECT decision FROM pe_identity_decisions").fetchall() == [("same",)]   # history kept
    assert len(o.list_opportunities("company")) == 1


def test_same_name_in_another_country_saves_without_a_decision(fund):
    from api.pe import opportunities as o
    o.save("pm", body(identity={"jurisdiction": "NO", "registry": "no_brreg", "number": "912345678"}, name="Nordic Bakery AS"))
    o.save("pm", body(identity={"jurisdiction": "IE", "registry": "ie_cro", "number": "470209"}, name="Nordic Bakery Ltd"))
    assert len(o.list_opportunities("company")) == 2


def test_shortlists_are_isolated_per_fund(fund, tmp_path):
    from api.pe import opportunities as o
    o.save("pm", body())
    fund["db"] = str(tmp_path / "fund_b.db")
    assert o.list_opportunities("company") == []
    o.save("pm", body())                                                                # same company, other fund: allowed


def test_individual_controller_names_are_not_returned(monkeypatch):
    import json
    import requests
    from pathlib import Path
    from api.pe.registry import companies_house as ch
    fx = Path(__file__).parent / "fixtures" / "companies_house"
    ch._cache.clear()
    monkeypatch.setattr(ch, "api_key", lambda: "fixture-key-not-real")

    class R:
        def __init__(self, body): self.status_code, self.body = 200, body
        def json(self): return self.body
    pages = {"/company/09999901": "profile_09999901.json", "/company/09999901/persons-with-significant-control": "psc_individuals.json"}
    monkeypatch.setattr(requests, "get", lambda url, **k: R(json.loads((fx / pages[url.replace(ch.BASE, "")]).read_text())) if url.replace(ch.BASE, "") in pages else type("N", (), {"status_code": 404, "json": lambda s: {}})())
    p = ch.ADAPTER.profile("09999901")
    assert "Ms Test Founder" not in json.dumps(p) and p["control"]["items"][0]["name"].startswith("(individual")
    ch._cache.clear()



def test_public_forms_are_their_own_category_and_never_private(calls):
    _, routes = calls
    routes["data.brreg.no"] = {"page": {"totalElements": 1}, "_embedded": {"enheter": [
        {"organisasjonsnummer": "934567890", "navn": "EKSEMPEL ASA", "organisasjonsform": {"kode": "ASA"}, "erIKonsern": False}]}}
    r = service.search("no_brreg", "NO", {"name": "eksempel", "form": "any"}, 0, 20, ["private_evidence"])
    assert r["items"] == [] and r["hidden_on_this_page"] == {"public_company": 1}
    r = service.search("no_brreg", "NO", {"name": "eksempel", "form": "any"}, 0, 20, ["public_company"])
    c = r["items"][0]["classification"]
    assert c["category"]["value"] == "public_company" and c["exchange_listing"]["value"] == "unknown"
    assert "not necessarily listed" in c["legal_form"]["label"]
