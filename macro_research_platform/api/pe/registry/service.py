"""Worldwide private-company discovery service: per-provider search, profiles, coverage and duplicate suggestions.

The browser queries one provider per request (bounded concurrency, progressive display, cancellation are client-side),
so one provider's failure never hides another's results. Nothing here substitutes public-stock data.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from api.pe.registry import http, model
from api.pe.registry.providers import PROVIDERS, for_country

DEFAULT_INCLUDE = ("private_evidence",)
COUNTRIES = {"GB": "United Kingdom", "IE": "Ireland", "FR": "France", "NO": "Norway", "FI": "Finland", "CZ": "Czech Republic",
             "DE": "Germany", "NL": "Netherlands", "ES": "Spain", "IT": "Italy", "SE": "Sweden", "DK": "Denmark", "CH": "Switzerland",
             "BE": "Belgium", "AT": "Austria", "PL": "Poland", "PT": "Portugal", "LU": "Luxembourg", "EE": "Estonia",
             "US": "United States", "CA": "Canada", "MX": "Mexico", "BR": "Brazil", "CL": "Chile", "CO": "Colombia", "AR": "Argentina",
             "SG": "Singapore", "HK": "Hong Kong", "CN": "Mainland China", "JP": "Japan", "KR": "South Korea", "IN": "India",
             "AU": "Australia", "NZ": "New Zealand", "AE": "United Arab Emirates", "SA": "Saudi Arabia", "IL": "Israel",
             "ZA": "South Africa", "NG": "Nigeria", "KE": "Kenya", "EG": "Egypt"}
REGIONS = {"Europe": ["GB", "IE", "FR", "NO", "FI", "CZ", "DE", "NL", "ES", "IT", "SE", "DK", "CH", "BE", "AT", "PL", "PT", "LU", "EE"],
           "Americas": ["US", "CA", "MX", "BR", "CL", "CO", "AR"],
           "Asia-Pacific": ["SG", "HK", "CN", "JP", "KR", "IN", "AU", "NZ"],
           "Middle East & Africa": ["AE", "SA", "IL", "ZA", "NG", "KE", "EG"]}
MANUAL_ONLY_NOTES = {"CN": "No permitted automated access (NECIPS is CAPTCHA-protected). Add a sourced manual record.",
                     "HK": "ICRIS searches are paid; no free API. Add a sourced manual record.",
                     "DE": "No free Handelsregister API; GLEIF covers LEI holders only.",
                     "JP": "National API needs a registered application ID (not configured).",
                     "AU": "ABN Lookup needs a registered GUID; ASIC data is bulk-only (not imported).",
                     "NZ": "Companies Office API needs a subscription key (not configured).",
                     "KR": "OpenDART needs an API key (not configured).", "IN": "No public MCA API.",
                     "US": "No national company register; state registries are separate and mostly not automatable."}


def provider(pid: str):
    p = PROVIDERS.get(pid)
    if p is None:
        raise LookupError("Unknown provider.")
    return p


def search(pid: str, country: str, filters: Dict[str, Any], start: int, size: int, include: List[str]) -> Dict[str, Any]:
    p = provider(pid)
    cc = (country or "").upper()
    if "*" not in p.jurisdictions and cc not in p.jurisdictions:
        raise LookupError(f"{p.name} does not cover {COUNTRIES.get(cc, cc)}.")
    if not p.configured():
        from api.pe.registry.base import MissingCredentials
        raise MissingCredentials(p.setup() or f"{p.name} is not configured.")
    if not p.capabilities.get("search") and not filters.get("number"):
        raise ValueError(f"{p.name}: {p.limitations}")
    unapplied = [k for k in ("status", "form") if filters.get(k) not in (None, "any") and k not in p.search_filters]
    res = p.search({**filters, "country": cc}, start, size)
    allowed = set(include or DEFAULT_INCLUDE)
    shown, hidden = [], {}
    for it in res["items"]:
        cat = it["classification"]["category"]["value"]
        if cat in allowed:
            shown.append(it)
        else:
            hidden[cat] = hidden.get(cat, 0) + 1
    return {**res, "items": shown, "country": cc, "provider_name": p.name, "unapplied_filters": unapplied,
            "hidden_on_this_page": hidden, "include": sorted(allowed),
            "note": ("Counts are this source's matches before classification filtering, not a worldwide total. "
                     + (f"Not filtered by: {', '.join(unapplied)} (unsupported by this source) — see each result. " if unapplied else "")
                     + (f"Hidden on this page by classification: {', '.join(f'{v} {k}' for k, v in hidden.items())}." if hidden else ""))}


def profile(pid: str, number: str) -> Dict[str, Any]:
    p = provider(pid)
    if not p.configured():
        from api.pe.registry.base import MissingCredentials
        raise MissingCredentials(p.setup() or f"{p.name} is not configured.")
    return p.profile(number)


def coverage() -> Dict[str, Any]:
    hl = http.health()
    providers = []
    for p in PROVIDERS.values():
        d = p.describe()
        h = hl.get(p.id) or {}
        d["health"] = {"last_success": h.get("last_success"), "last_failure": h.get("last_failure"),
                       "last_error_code": h.get("last_error_code"), "consecutive_failures": h.get("consecutive_failures", 0),
                       "state": "never used" if not h else "degraded" if (h.get("consecutive_failures") or 0) >= 3 else "ok"}
        providers.append(d)
    by_country = []
    for region, ccs in REGIONS.items():
        for cc in ccs:
            nat = [p for p in PROVIDERS.values() if cc in p.jurisdictions]
            disc = [p.id for p in nat if p.capabilities.get("search")]
            look = [p.id for p in nat if not p.capabilities.get("search") and p.capabilities.get("lookup")]
            level = ("discovery" if any(PROVIDERS[i].configured() for i in disc) else
                     "discovery (needs key)" if disc else "lookup only" if look else "LEI holders only (GLEIF) + manual records")
            by_country.append({"country": cc, "name": COUNTRIES[cc], "region": region, "level": level,
                               "national_discovery": disc, "national_lookup": look, "worldwide": ["gleif"],
                               "note": MANUAL_ONLY_NOTES.get(cc)})
    return {"providers": providers, "countries": by_country, "regions": REGIONS,
            "default_include": list(DEFAULT_INCLUDE), "categories": model.CATEGORIES,
            "note": "Coverage is per source. No source here is a complete register of all private businesses worldwide; "
                    "GLEIF lists only LEI holders. Other jurisdictions: add a manual record with a source link."}


def providers_for(country: str) -> List[Dict[str, Any]]:
    return [p.describe() for p in for_country(country)]


# ── duplicate suggestions (never automatic merges) ─────────────────────────────────────────────────────────────────
def suggest_matches(candidate: Dict[str, Any], existing: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Possible duplicates of `candidate` among saved records, each with evidence and a confidence. Names alone are
    weak evidence; the same name in another country is reported but never treated as the same company."""
    out = []
    c_id = candidate.get("identity") or {}
    c_ids = candidate.get("identifiers") or {}
    c_name = model.name_key(candidate.get("name") or "")
    for e in existing:
        e_id = e.get("identity") or {}
        if e_id.get("key") and e_id.get("key") == c_id.get("key"):
            out.append({"id": e.get("id"), "confidence": 1.0, "evidence": ["identical registry identity"], "blocking": True})
            continue
        e_ids = e.get("identifiers") or {}
        ev, conf = [], 0.0
        if c_ids.get("lei") and c_ids.get("lei") == e_ids.get("lei"):
            ev.append(f"same LEI {c_ids['lei']}"); conf = max(conf, 0.95)
        for a, b in ((c_ids, e_id), (e_ids, c_id)):
            if a.get("local_registration_number") and b.get("number") and \
                    str(a["local_registration_number"]).lstrip("0") == str(b["number"]).lstrip("0") and \
                    (c_id.get("jurisdiction") == e_id.get("jurisdiction")):
                ev.append(f"LEI record's local registration number {a['local_registration_number']} matches registry number "
                          f"{b['number']} in {b.get('jurisdiction')}"); conf = max(conf, 0.9)
        e_name = model.name_key(e.get("name") or "")
        if c_name and c_name == e_name:
            same_j = c_id.get("jurisdiction") == e_id.get("jurisdiction")
            ev.append("same normalised name" + (" in the same jurisdiction" if same_j else " but a different jurisdiction — "
                                                 "likely different companies"))
            conf = max(conf, 0.5 if same_j else 0.1)
        if ev:
            out.append({"id": e.get("id"), "name": e.get("name"), "identity": e_id, "confidence": conf, "evidence": ev,
                        "blocking": conf >= 0.5})
    return sorted(out, key=lambda m: -m["confidence"])
