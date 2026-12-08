"""Common company record, identity, classification and industry mapping for every registry provider.

A record keeps the source's own fields (`source_fields`) alongside the normalised ones, so nothing source-specific is
discarded. Every classification carries its source, field and retrieval time, or says "unknown".
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional

from api.pe.registry.base import identity_key

# ── industry: original codes kept; optional mapping to a shared NACE Rev.2 section ────────────────────────────────
NACE_SECTIONS = [((1, 3), "A", "Agriculture, forestry and fishing"), ((5, 9), "B", "Mining and quarrying"),
                 ((10, 33), "C", "Manufacturing"), ((35, 35), "D", "Electricity, gas, steam and air conditioning"),
                 ((36, 39), "E", "Water supply, sewerage, waste"), ((41, 43), "F", "Construction"),
                 ((45, 47), "G", "Wholesale and retail trade"), ((49, 53), "H", "Transportation and storage"),
                 ((55, 56), "I", "Accommodation and food services"), ((58, 63), "J", "Information and communication"),
                 ((64, 66), "K", "Financial and insurance activities"), ((68, 68), "L", "Real estate activities"),
                 ((69, 75), "M", "Professional, scientific and technical"), ((77, 82), "N", "Administrative and support services"),
                 ((84, 84), "O", "Public administration and defence"), ((85, 85), "P", "Education"),
                 ((86, 88), "Q", "Human health and social work"), ((90, 93), "R", "Arts, entertainment and recreation"),
                 ((94, 96), "S", "Other service activities"), ((97, 98), "T", "Households as employers"),
                 ((99, 99), "U", "Extraterritorial organisations")]
NACE_DERIVED = {"NACE": "exact", "UK SIC 2007": "exact", "NAF rév.2": "exact", "SN2007": "exact", "TOL 2008": "exact",
                "CZ-NACE": "exact", "NAF 2025": "approximate (NACE Rev.2.1 divisions differ in places)"}


def nace_section(scheme: str, code: Optional[str]) -> Optional[Dict[str, str]]:
    """Map a NACE-derived national code to its NACE Rev.2 section by the first two digits (the division)."""
    if not code or scheme not in NACE_DERIVED:
        return None
    m = re.match(r"\D*(\d{2})", str(code))
    if not m:
        return None
    div = int(m.group(1))
    for (lo, hi), letter, label in NACE_SECTIONS:
        if lo <= div <= hi:
            return {"section": letter, "label": label, "method": f"{scheme} division {div:02d} → NACE Rev.2 section",
                    "certainty": NACE_DERIVED[scheme]}
    return None


def industry(scheme: str, code: Optional[str], label: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not code:
        return None
    return {"scheme": scheme, "code": str(code), "label": label, "shared": nace_section(scheme, code)}


# ── classification ──────────────────────────────────────────────────────────────────────────────────────────────────
FORM_CLASSES = {"private": "Private limited form", "public_form": "Public company form — not necessarily listed",
                "person": "Sole trader / natural person", "partnership": "Partnership", "nonprofit": "Non-profit / association",
                "fund": "Fund / collective investment vehicle", "branch": "Branch of a foreign company", "other": "Other legal form",
                "unknown": "Legal form not classified"}
CATEGORIES = {"private_evidence": "Private company — private legal form evidenced by the source, no parent recorded",
              "private_subsidiary": "Private subsidiary — private legal form with a recorded parent (the parent's listing is not established)",
              "private_group_member": "Private company in a corporate group — whether it is the parent or a subsidiary is not stated",
              "public_company": "Public company form — listing not established by the source; excluded by default",
              "listed": "Publicly listed (source evidence) — excluded from private results",
              "unknown": "Classification unknown — the source does not establish private status"}
PRIVATE_STATUS_ORDER = ["private_evidence", "private_subsidiary", "private_group_member", "unknown", "public_company", "listed"]


def ev(value: Any, label: str, source: Optional[str], field: Optional[str], retrieved_at: str,
       url: Optional[str] = None, as_of: Optional[str] = None, **extra) -> Dict[str, Any]:
    return {"value": value, "label": label, "source": source, "field": field, "retrieved_at": retrieved_at, "url": url,
            "as_of": as_of, **extra}


def classify(form_class: str, form_label: str, status: str, retrieved_at: str, source: str, source_url: Optional[str],
             form_field: str, parent: Optional[Dict[str, Any]] = None, listing: Optional[Dict[str, Any]] = None,
             status_field: str = "status") -> Dict[str, Any]:
    """Six separate fields, each with evidence; then the result category. Never inferred from a missing ticker,
    a missing price, a name, an LEI or the mere fact of registration."""
    unknown = lambda what: ev("unknown", what, None, None, retrieved_at)
    c = {
        "legal_form": ev(form_class, f"{FORM_CLASSES.get(form_class, form_class)} ({form_label})", source, form_field, retrieved_at, source_url),
        "exchange_listing": listing or unknown("Unknown — this source does not record exchange listings"),
        "ownership_control": unknown("Not available from this source in search results"),
        "parent_relationship": parent or unknown("Not checked / not provided"),
        "operating_status": ev(status, status.replace("_", " "), source, status_field, retrieved_at, source_url),
        "deal_availability": ev("no_evidence", "No evidence of a sale or fundraising — registration is not availability", None, None, retrieved_at),
    }
    rel = c["parent_relationship"]["value"]
    if c["exchange_listing"]["value"] == "listed":
        cat = "listed"
    elif form_class == "public_form":
        cat = "public_company"
    elif form_class == "private" and rel == "has_parent":
        cat = "private_subsidiary"
    elif form_class == "private" and rel == "group_member":
        cat = "private_group_member"
    elif form_class == "private":
        cat = "private_evidence"
    else:
        cat = "unknown"
    caveats = []
    if c["parent_relationship"]["value"] == "unknown":
        caveats.append("parent / group relationship not checked")
    caveats += ["exchange listing not recorded by the source", "no evidence of a sale or fundraising"]
    c["category"] = {"value": cat, "label": CATEGORIES[cat], "caveats": caveats}
    return c


# ── names, identity ─────────────────────────────────────────────────────────────────────────────────────────────────
def script_of(text: str) -> str:
    for ch in text or "":
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            for s in ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "CYRILLIC", "ARABIC", "HEBREW", "GREEK", "THAI", "DEVANAGARI"):
                if s in name:
                    return s.title()
            return "Latin"
    return "Unknown"


def name_key(name: str) -> str:
    """Normalised form used only to SUGGEST possible duplicates — never to merge."""
    n = unicodedata.normalize("NFKC", name or "").casefold()
    n = re.sub(r"[^\w]+", " ", n)
    n = re.sub(r"\b(ltd|limited|plc|inc|llc|gmbh|ag|sa|sas|sarl|bv|nv|as|asa|oy|oyj|ab|spa|srl|pte|pty|co|corp|company|kk)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def record(*, provider: str, provider_name: str, jurisdiction: str, registry: str, authority: str, number: str,
           legal_name: str, retrieved_at: str, source_url: Optional[str], licence: str, classification: Dict[str, Any],
           status: str, incorporated_on: Optional[str] = None, ceased_on: Optional[str] = None,
           names: Optional[Dict[str, List[Dict[str, Any]]]] = None, identifiers: Optional[Dict[str, str]] = None,
           addresses: Optional[Dict[str, Any]] = None, industries: Optional[List[Dict[str, Any]]] = None,
           employees: Optional[Dict[str, Any]] = None, financials: Optional[List[Dict[str, Any]]] = None,
           website: Optional[Dict[str, Any]] = None, source_fields: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    number = str(number).strip()                                    # kept as a string: leading zeros preserved
    return {
        "identity": {"key": identity_key(jurisdiction, registry, number), "jurisdiction": jurisdiction.upper(),
                     "registry": registry, "authority": authority, "number": number,
                     "note": "A registration number is unique within its registry, not worldwide."},
        "name": legal_name,
        "names": {"legal": {"value": legal_name, "script": script_of(legal_name)}, "transliterated": [], "trading": [],
                  "former": [], **(names or {})},
        "identifiers": {k: v for k, v in (identifiers or {}).items() if v},
        "status": status, "incorporated_on": incorporated_on, "ceased_on": ceased_on,
        "addresses": {"incorporation_jurisdiction": jurisdiction.upper(), "registered_office": None, "headquarters": None,
                      "operating": [], **(addresses or {})},
        "industries": [i for i in (industries or []) if i],
        "employees": employees, "financials": financials or [],
        "website": website,
        "classification": classification,
        "source": {"provider": provider, "name": provider_name, "url": source_url, "retrieved_at": retrieved_at, "licence": licence},
        "source_fields": source_fields or {},
    }


def address(lines: List[str], *, city: Optional[str] = None, postal_code: Optional[str] = None,
            region: Optional[str] = None, country: Optional[str] = None, kind: str = "registered_office") -> Dict[str, Any]:
    labels = {"registered_office": "Registered office — legal address; not evidence of where the business operates",
              "headquarters": "Headquarters as reported to the source",
              "business": "Business address as registered (may differ from operating sites)"}
    return {"kind": kind, "label": labels.get(kind, kind), "lines": [x for x in lines if x], "city": city,
            "postal_code": postal_code, "region": region, "country": country}


def financial(*, metric: str, value: float, currency: str, period: str, source: str, document: Optional[str],
              extraction: str, retrieved_at: str, scope: str = "unknown", basis: str = "unknown",
              units: str = "currency units", kind: str = "filed_financial_statements") -> Dict[str, Any]:
    """One financial fact with everything needed to read it honestly. `kind` separates filed statements, company
    claims, third-party estimates and analyst assumptions."""
    return {"metric": metric, "value": value, "currency": currency, "units": units, "period": period, "scope": scope,
            "accounting_basis": basis, "kind": kind, "source": source, "document": document, "extraction": extraction,
            "retrieved_at": retrieved_at, "revisions": []}
