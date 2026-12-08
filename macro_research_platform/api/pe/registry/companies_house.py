"""UK private-company registry: the official Companies House public data API.

Endpoints (https://developer-specs.company-information.service.gov.uk/):
  GET /advanced-search/companies        name / location / SIC / status / type / incorporation-date filters
  GET /company/{number}                 company profile
  GET /company/{number}/filing-history  filings
  GET /company/{number}/persons-with-significant-control
  GET /company/{number}/charges

Authentication: HTTP basic auth with the API key as the user name (server-side only; COMPANIES_HOUSE_API_KEY in .env).
The registry records what was filed. It is not audited or verified by this application, a registered office is not
proof of where a business operates, and nothing here says whether a company is listed or for sale.
"""
from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from api.pe.registry.base import (MissingCredentials, RegistryAdapter, RegistryError, TTLCache, evidence, identity_key,
                                  now_iso)

BASE = "https://api.company-information.service.gov.uk"
SITE = "https://find-and-update.company-information.service.gov.uk"
SOURCE = "Companies House public data API"
TIMEOUT = (5, 15)                   # connect, read (seconds)
MAX_PAGE = 100                      # our page size cap (the API allows more; keep requests bounded)
MAX_START = 5000                    # deepest result offset we page to
SEARCH_TTL, PROFILE_TTL = 3600, 6 * 3600

# Legal forms (Companies House `company_type`). Grouped so a search never silently mixes charities, partnerships and
# trading companies: the default is private limited by shares.
COMPANY_TYPES = {
    "ltd": "Private limited company (by shares)",
    "plc": "Public limited company — not necessarily exchange-listed",
    "private-unlimited": "Private unlimited company",
    "private-limited-guarant-nsc": "Private limited by guarantee (often charities, clubs, associations)",
    "private-limited-guarant-nsc-limited-exemption": "Private limited by guarantee (name exemption)",
    "private-limited-shares-section-30-exemption": "Private limited by shares (name exemption)",
    "llp": "Limited liability partnership",
    "limited-partnership": "Limited partnership (includes many investment funds)",
    "charitable-incorporated-organisation": "Charitable incorporated organisation",
    "scottish-charitable-incorporated-organisation": "Scottish charitable incorporated organisation",
    "registered-society-non-jurisdictional": "Registered society",
    "oversea-company": "Overseas company with a UK presence",
    "uk-establishment": "UK establishment of an overseas company",
    "registered-overseas-entity": "Registered overseas entity",
}
DEFAULT_TYPES = ["ltd"]
COMPANY_STATUSES = {
    "active": "Active", "dissolved": "Dissolved", "liquidation": "In liquidation", "receivership": "In receivership",
    "administration": "In administration", "voluntary-arrangement": "Voluntary arrangement",
    "insolvency-proceedings": "Insolvency proceedings", "converted-closed": "Converted / closed",
}
DEFAULT_STATUSES = ["active"]
NUMBER_RE = re.compile(r"^(?:[A-Z]{2}\d{6}|\d{8})$")

_cache = TTLCache()


def api_key() -> Optional[str]:
    k = os.getenv("COMPANIES_HOUSE_API_KEY")
    if not k:
        try:
            from dotenv import dotenv_values
            k = dotenv_values(Path(__file__).resolve().parents[3] / ".env").get("COMPANIES_HOUSE_API_KEY")
        except Exception:
            k = None
    return (k or "").strip() or None


def normalise_number(raw: str) -> str:
    """Company numbers are 8 characters: digits padded with zeros, or a 2-letter prefix + 6 digits (SC, NI, OC…)."""
    s = re.sub(r"\s+", "", str(raw or "")).upper()
    if s.isdigit() and 0 < len(s) <= 8:
        s = s.zfill(8)
    if not NUMBER_RE.match(s):
        raise ValueError("A UK company number is 8 characters, e.g. 00445790 or SC123456.")
    return s


def company_url(number: str) -> str:
    return f"{SITE}/company/{number}"


def _get(path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from api.workflows.telemetry import count
    try:
        out = _get_raw(path, params)
        count("provider.companies_house.ok")
        return out
    except LookupError:
        count("provider.companies_house.not_found")
        raise
    except RegistryError as e:
        count(f"provider.companies_house.{e.code if e.code in _CODES else 'error'}")
        raise


_CODES = {"missing_credentials", "credentials_rejected", "rate_limited", "timeout", "unreachable", "provider_unavailable",
          "malformed_response"}


def _get_raw(path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    key = api_key()
    if not key:
        raise MissingCredentials("Companies House search needs a free API key: register an application at "
                                 "https://developer.company-information.service.gov.uk/ and set COMPANIES_HOUSE_API_KEY "
                                 "in macro_research_platform/.env, then restart the backend.")
    import requests
    try:
        r = requests.get(BASE + path, params=params or {}, auth=(key, ""), timeout=TIMEOUT,
                         headers={"Accept": "application/json"})
    except requests.Timeout:
        raise RegistryError("Companies House did not answer in time.", "timeout", retryable=True, status=504)
    except requests.RequestException as e:
        raise RegistryError(f"Companies House unreachable ({type(e).__name__}).", "unreachable", retryable=True, status=503)
    if r.status_code == 404:
        raise LookupError("Not found in the Companies House register.")
    if r.status_code in (401, 403):
        raise RegistryError(f"Companies House refused the API key ({r.status_code}). Check COMPANIES_HOUSE_API_KEY.",
                            "credentials_rejected", retryable=False, status=424)
    if r.status_code == 429:
        raise RegistryError("Companies House rate limit reached (600 requests / 5 minutes); try again shortly.",
                            "rate_limited", retryable=True, status=429)
    if r.status_code == 400:
        raise ValueError("Companies House rejected the search criteria.")
    if r.status_code >= 500 or r.status_code != 200:
        raise RegistryError(f"Companies House error (HTTP {r.status_code}).", "provider_unavailable", retryable=True, status=503)
    try:
        body = r.json()
    except ValueError:
        raise RegistryError("Companies House returned a malformed response.", "malformed_response", retryable=False, status=502)
    if not isinstance(body, dict):
        raise RegistryError("Companies House returned a malformed response.", "malformed_response", retryable=False, status=502)
    return body


def _address(a: Dict[str, Any]) -> Dict[str, Any]:
    a = a or {}
    keys = ("premises", "address_line_1", "address_line_2", "locality", "region", "postal_code", "country")
    return {"lines": [a[k] for k in keys if a.get(k)], "locality": a.get("locality"), "postal_code": a.get("postal_code"),
            "label": "Registered office — the legal address for service; not evidence of where the business operates"}


def classify(item: Dict[str, Any], retrieved_at: str, psc: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Separate, evidenced classifications. Each is a registry fact or explicitly 'unknown'."""
    number = item.get("company_number")
    url = company_url(number) if number else None
    ctype, status = item.get("company_type") or item.get("type"), item.get("company_status")
    out = {
        "legal_type": evidence(ctype, SOURCE, "company_type", retrieved_at, url) | {"label": COMPANY_TYPES.get(ctype, ctype or "unknown")},
        "operating_status": evidence(status, SOURCE, "company_status", retrieved_at, url) | {"label": COMPANY_STATUSES.get(status, status or "unknown")},
        "exchange_listing": {"value": "unknown", "source": None, "retrieved_at": retrieved_at,
                             "label": "Unknown — the registry does not record exchange listings; a PLC is not "
                                      "necessarily listed and a company without a ticker is not necessarily private"},
        "parent_ownership": {"value": "unknown", "source": None, "retrieved_at": retrieved_at,
                             "label": "Not checked — open the profile to read persons with significant control"},
        "deal_availability": {"value": "no_evidence", "source": None, "retrieved_at": retrieved_at,
                              "label": "No evidence of a sale or fundraising — registration does not mean available"},
    }
    if psc is not None:
        active = [p for p in psc.get("items", []) if not p.get("ceased_on")]
        corporate = [p for p in active if "corporate-entity" in (p.get("kind") or "") or "legal-person" in (p.get("kind") or "")]
        if corporate:
            out["parent_ownership"] = evidence("corporate_controller", SOURCE, "persons-with-significant-control", retrieved_at,
                                               url and url + "/persons-with-significant-control") | {
                "label": "A corporate body is a registered person with significant control — may be a group "
                         "subsidiary rather than an independent private business",
                "controllers": [p.get("name") for p in corporate]}
        elif active:
            out["parent_ownership"] = evidence("individual_controllers", SOURCE, "persons-with-significant-control", retrieved_at,
                                               url and url + "/persons-with-significant-control") | {
                "label": "Only individuals are registered as persons with significant control"}
        else:
            out["parent_ownership"] = evidence("none_registered", SOURCE, "persons-with-significant-control", retrieved_at,
                                               url and url + "/persons-with-significant-control") | {
                "label": "No active person with significant control registered (statement or exemption may apply)"}
    return out


PRIVATE_FORMS = ("ltd", "private-unlimited", "private-limited-shares-section-30-exemption")


def private_target_status(c: Dict[str, Any]) -> Dict[str, Any]:
    """'private_business_identified' (a registry-evidenced private trading form, active, not shown to be a group
    subsidiary) or 'needs_review' with the reasons. Never 'verified': listing and deal availability stay unknown."""
    blocking, caveats = [], ["exchange listing unknown (not recorded by the registry)",
                             "no evidence of a sale or fundraising"]
    if c["legal_type"]["value"] not in PRIVATE_FORMS:
        blocking.append(f"legal form is {c['legal_type']['label']}")
    if c["operating_status"]["value"] != "active":
        blocking.append(f"status is {c['operating_status']['label']}")
    if c["parent_ownership"]["value"] == "corporate_controller":
        blocking.append("controlled by a corporate body (possible group subsidiary)")
    elif c["parent_ownership"]["value"] == "unknown":
        caveats.insert(0, "ownership not yet checked")
    return {"status": "needs_review" if blocking else "private_business_identified", "reasons": blocking, "caveats": caveats}


class CompaniesHouse(RegistryAdapter):
    jurisdiction, registry, name = "GB", "companies_house", "Companies House (UK)"

    def configured(self) -> bool:
        return api_key() is not None

    def setup(self) -> Dict[str, Any]:
        return {"jurisdiction": self.jurisdiction, "registry": self.registry, "name": self.name,
                "configured": self.configured(), "env": "COMPANIES_HOUSE_API_KEY",
                "how": "Create a free account and an API key (REST, server) at https://developer.company-information.service.gov.uk/, "
                       "put COMPANIES_HOUSE_API_KEY=<key> in macro_research_platform/.env and restart the backend.",
                "company_types": COMPANY_TYPES, "default_types": DEFAULT_TYPES,
                "company_statuses": COMPANY_STATUSES, "default_statuses": DEFAULT_STATUSES,
                "limits": {"page_size_max": MAX_PAGE, "start_max": MAX_START},
                "financial_filters": False,
                "financial_note": "The registry search has no revenue, EBITDA or employee filters. Filed accounts are "
                                  "documents (often abridged or micro-entity accounts without a profit and loss account); "
                                  "figures must be entered by an analyst with their source and period."}

    def search(self, filters: Dict[str, Any], start: int = 0, size: int = 20) -> Dict[str, Any]:
        if filters.get("number"):
            number = normalise_number(filters["number"])
            p = self.profile(number, deep=False)
            items = [p["summary"]]
            return {"items": items, "total": 1, "start": 0, "size": 1, "retrieved_at": p["retrieved_at"], "source": SOURCE,
                    "query": {"number": number}}
        size = max(1, min(MAX_PAGE, int(size)))
        start = max(0, min(MAX_START, int(start)))
        params: Dict[str, Any] = {"size": size, "start_index": start,
                                  "company_status": ",".join(filters.get("status") or DEFAULT_STATUSES),
                                  "company_type": ",".join(filters.get("types") or DEFAULT_TYPES)}
        for k_in, k_api in (("name", "company_name_includes"), ("location", "location")):
            if (v := (filters.get(k_in) or "").strip()):
                params[k_api] = v[:160]
        sic = [s for s in (filters.get("sic") or []) if s]
        if any(not re.fullmatch(r"\d{4,5}", s) for s in sic):
            raise ValueError("SIC codes are 4–5 digits, e.g. 62012.")
        if sic:
            params["sic_codes"] = ",".join(sic[:20])
        for k in ("incorporated_from", "incorporated_to"):
            if filters.get(k):
                date.fromisoformat(filters[k])
                params[k] = filters[k]
        if filters.get("incorporated_from") and filters.get("incorporated_to") and filters["incorporated_from"] > filters["incorporated_to"]:
            raise ValueError("Incorporated-from must be on or before incorporated-to.")
        if not any(k in params for k in ("company_name_includes", "location", "sic_codes", "incorporated_from", "incorporated_to")):
            raise ValueError("Give at least a name, location, SIC code or incorporation date.")
        key = "search:" + "&".join(f"{k}={params[k]}" for k in sorted(params))

        def fetch():
            body = _get("/advanced-search/companies", params)
            retrieved = now_iso()
            items = [self._summary(i, retrieved) for i in body.get("items") or [] if isinstance(i, dict) and i.get("company_number")]
            return {"items": items, "total": int(body.get("hits") or 0), "start": start, "size": size,
                    "retrieved_at": retrieved, "source": SOURCE,
                    "query": {k: v for k, v in params.items() if k not in ("size", "start_index")}}
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def _summary(self, i: Dict[str, Any], retrieved: str) -> Dict[str, Any]:
        number = i["company_number"]
        cls = classify(i, retrieved)
        return {"identity": {"jurisdiction": self.jurisdiction, "registry": self.registry, "number": number,
                             "key": identity_key(self.jurisdiction, self.registry, number)},
                "name": i.get("company_name"), "number": number,
                "legal_type": i.get("company_type") or i.get("type"), "status": i.get("company_status"),
                "incorporated_on": i.get("date_of_creation"), "ceased_on": i.get("date_of_cessation"),
                "sic_codes": i.get("sic_codes") or [], "registered_office": _address(i.get("registered_office_address")),
                "classification": cls, "target": private_target_status(cls),
                "source_url": company_url(number), "retrieved_at": retrieved}

    def profile(self, number: str, deep: bool = True) -> Dict[str, Any]:
        number = normalise_number(number)

        def fetch():
            p = _get(f"/company/{number}")
            retrieved = now_iso()
            out: Dict[str, Any] = {"summary": self._summary({**p, "company_type": p.get("type")}, retrieved),
                                   "retrieved_at": retrieved, "source": SOURCE, "source_url": company_url(number)}
            out["jurisdiction_detail"] = p.get("jurisdiction")
            acc = p.get("accounts") or {}
            last = acc.get("last_accounts") or {}
            out["accounts"] = {"last_made_up_to": last.get("made_up_to"), "last_type": last.get("type"),
                               "period_start": last.get("period_start_on"), "period_end": last.get("period_end_on"),
                               "next_due": acc.get("next_due"), "overdue": acc.get("overdue"),
                               "reference_date": acc.get("accounting_reference_date"),
                               "note": "Dates of filed accounts only. The registry does not verify or audit them; "
                                       "no financial figures are extracted automatically."}
            cs = p.get("confirmation_statement") or {}
            out["confirmation_statement"] = {"last_made_up_to": cs.get("last_made_up_to"), "next_due": cs.get("next_due"),
                                             "overdue": cs.get("overdue")}
            out["flags"] = {"has_charges": p.get("has_charges"), "has_insolvency_history": p.get("has_insolvency_history"),
                            "registered_office_is_in_dispute": p.get("registered_office_is_in_dispute")}
            return out
        base = _cache.get_or(f"profile:{number}", PROFILE_TTL, fetch)
        if not deep:
            return base
        out = dict(base)
        sections: Dict[str, Any] = {}
        for name, path, params in (("filings", f"/company/{number}/filing-history", {"items_per_page": 25}),
                                   ("psc", f"/company/{number}/persons-with-significant-control", {"items_per_page": 25}),
                                   ("charges", f"/company/{number}/charges", {"items_per_page": 25})):
            try:
                sections[name] = _cache.get_or(f"{name}:{number}", PROFILE_TTL, lambda path=path, params=params: _get(path, params))
            except LookupError:
                sections[name] = {"items": [], "total_count": 0, "not_published": True}
            except RegistryError as e:
                sections[name] = {"error": str(e), "code": e.code}
        retrieved = base["retrieved_at"]
        f = sections["filings"]
        out["filings"] = {"error": f.get("error"),
                          "total": f.get("total_count"),
                          "items": [{"date": x.get("date"), "category": x.get("category"), "type": x.get("type"),
                                     "description": x.get("description"),
                                     "url": f"{company_url(number)}/filing-history/{x['transaction_id']}" if x.get("transaction_id") else None}
                                    for x in (f.get("items") or [])[:25]]}
        psc = sections["psc"]
        out["control"] = {"error": psc.get("error"), "not_published": psc.get("not_published", False),
                          # Individuals' names are not stored (no unnecessary personal data); corporate controllers are named.
                          "items": [{"name": x.get("name") if ("corporate" in (x.get("kind") or "") or "legal-person" in (x.get("kind") or ""))
                                     else "(individual — name not stored)", "kind": x.get("kind"), "natures_of_control": x.get("natures_of_control") or [],
                                     "notified_on": x.get("notified_on"), "ceased_on": x.get("ceased_on"),
                                     "registered_in": (x.get("identification") or {}).get("country_registered"),
                                     "registration_number": (x.get("identification") or {}).get("registration_number")}
                                    for x in (psc.get("items") or [])],
                          "note": "Control bands are as filed (e.g. 'ownership-of-shares-75-to-100-percent'); exact "
                                  "percentages are not published and are not inferred."}
        ch = sections["charges"]
        items = ch.get("items") or []
        out["charges"] = {"error": ch.get("error"), "total": ch.get("total_count", len(items)),
                          "outstanding": sum(1 for x in items if x.get("status") == "outstanding"),
                          "items": [{"status": x.get("status"), "created_on": x.get("created_on"),
                                     "persons_entitled": [p.get("name") for p in x.get("persons_entitled") or []],
                                     "description": (x.get("classification") or {}).get("description")} for x in items[:25]]}
        if not psc.get("error"):
            cls = classify({**base["summary"], "company_type": base["summary"]["legal_type"],
                            "company_status": base["summary"]["status"], "company_number": number}, retrieved, psc)
            out["summary"] = {**base["summary"], "classification": cls, "target": private_target_status(cls)}
        return out


ADAPTER = CompaniesHouse()
