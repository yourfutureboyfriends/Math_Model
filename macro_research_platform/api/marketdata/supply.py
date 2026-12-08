"""Discover candidate commercial relationships in SEC filings by matched wording."""
from __future__ import annotations

import concurrent.futures as cf
import re
from datetime import date, timedelta
from typing import Any, Dict
from time import monotonic

from api.marketdata.core import Upstream, _cached, _info

FTS = "https://efts.sec.gov/LATEST/search-index"
SUFFIX = re.compile(r"(,?\s+(inc\.?|incorporated|corporation|corp\.?|company|co\.?|ltd\.?|limited|plc|s\.a\.|n\.v\.|ag|se|holdings?|group|the))+\s*$", re.I)
# How companies are usually named in other firms' filings, where it differs from the legal name
ALIASES = {"ALPHABET": ["Google"], "META": ["Meta", "Facebook"], "AMAZON.COM": ["Amazon"], "INTERNATIONAL BUSINESS MACHINES": ["IBM"],
           "THE HOME DEPOT": ["Home Depot"], "THE PROCTER & GAMBLE": ["Procter & Gamble"], "THE COCA-COLA": ["Coca-Cola"],
           "TAIWAN SEMICONDUCTOR MANUFACTURING": ["TSMC"], "WAL-MART": ["Walmart"], "WALMART": ["Walmart", "Wal-Mart"]}

CUSTOMER = ['"sales to {x}"', '"{x} accounted for"', '"{x} represented"', '"{x}, our largest customer"', '"{x} was our largest customer"',
            '"revenue from {x}"', '"revenues from {x}"', '"customer, {x}"', '"customers, {x}"', '"customers include {x}"',
            '"customers including {x}"', '"net sales to {x}"']
PURCHASE = ['"purchases from {x}"', '"we purchase from {x}"', '"our suppliers include {x}"',
            '"components supplied by {x}"', '"our largest supplier, {x}"']
COMPETITOR = ['"compete with {x}"', '"competitors include {x}"', '"competitors such as {x}"', '"competitors, including {x}"',
              '"competing with {x}"', '"competitors, {x}"']


LIKELY = ['"{x}" "largest customer"', '"{x}" "largest end customer"']


FORMS = ("10-K", "10-Q", "20-F", "40-F", "6-K", "8-K")
PAGE_SIZE = 100
MAX_PAGES = 3


def _names(symbol):
    info = _info(symbol)
    raw = (info.get("longName") or info.get("shortName") or "").strip()
    if not raw:
        raise Upstream(f"Missing company name for {symbol}. Supply-chain search requires an issuer name.")
    base = SUFFIX.sub("", raw).strip().rstrip(",") or raw
    return list(dict.fromkeys([raw, base, *ALIASES.get(base.upper(), [])]))


def _search(phrase, deadline=None):
    import requests
    from api.providers.sec_edgar import USER_AGENT, wait_for_request_slot
    end = date.today()
    params = {"q": phrase, "forms": ",".join(FORMS), "dateRange": "custom",
              "startdt": (end - timedelta(days=730)).isoformat(), "enddt": end.isoformat(),
              "size": PAGE_SIZE}
    hits = []
    for page in range(MAX_PAGES):
        if deadline is not None and monotonic() >= deadline:
            return hits, "time limit reached"
        try:
            wait_for_request_slot()
            response = requests.get(FTS, params={**params, "from": page * PAGE_SIZE},
                                    headers={"User-Agent": USER_AGENT}, timeout=8)
            response.raise_for_status()
            result = response.json()["hits"]
            batch = result["hits"]
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return hits, "failed"
        hits.extend(batch)
        total = result.get("total")
        if isinstance(total, dict):
            total = total.get("value") if total.get("relation") == "eq" else None
        if len(batch) < PAGE_SIZE or (isinstance(total, int) and len(hits) >= total):
            return hits, None
    return hits, "page limit reached"


def _collect(names, templates, self_cik, symbol):
    phrases = list(dict.fromkeys(t.format(x=n) for n in names for t in templates))
    deadline = monotonic() + 22
    firms, incomplete = {}, []
    with cf.ThreadPoolExecutor(4) as pool:
        for phrase, (hits, reason) in zip(phrases, pool.map(lambda term: _search(term, deadline), phrases)):
            if reason:
                incomplete.append(reason)
            for hit in hits:
                src = hit.get("_source", {})
                ciks = src.get("ciks") or []
                # A joint filing does not establish which registrant made the disclosure.
                if len(ciks) != 1:
                    continue
                cik = str(ciks[0]).lstrip("0")
                if not cik.isdigit() or cik == self_cik.lstrip("0"):
                    continue
                display = (src.get("display_names") or [""])[0]
                match = re.match(r"(.+?)\s+\(([A-Z0-9.\-, ]+)\)\s+\(CIK", display)
                name = match[1].strip() if match else display.split("  (")[0].strip()
                ticker = match[2].split(",")[0].strip() if match else None
                if ticker == symbol or name.casefold() in {n.casefold() for n in names}:
                    continue
                accession = src.get("adsh") or hit.get("_id", "").split(":")[0]
                if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
                    continue
                filings = firms.setdefault(cik, {})
                filing = filings.setdefault(accession, {"name": name, "ticker": ticker, "date": src.get("file_date") or "",
                    "form": src.get("form") or "Form unavailable", "terms": set(),
                    "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"})
                filing["terms"].add(phrase)
    rows = []
    for cik, filings in firms.items():
        documents = sorted(filings.values(), key=lambda f: (f["date"], f["url"]), reverse=True)
        for doc in documents:
            doc["terms"] = sorted(doc["terms"])
        latest = documents[0]
        terms = latest["terms"]
        direct = any(term.lower().startswith(('"sales to ', '"net sales to ', '"revenue from ', '"revenues from ',
                                               '"purchases from ', '"we purchase from ', '"components supplied by ',
                                               '"compete with ', '"competing with ')) for term in terms)
        rows.append({"name": latest["name"], "ticker": latest["ticker"], "cik": cik, "evidence": terms,
                     "strength": len(terms), "confidence": "direct wording" if direct else "context needed",
                     "latest_10k": latest["date"], "latest_form": latest["form"], "filing_url": latest["url"],
                     "filings": documents})
    rows.sort(key=lambda row: (row["confidence"] != "direct wording", row["name"].casefold(), row["cik"]))
    return rows, incomplete


def supply_chain(symbol: str) -> Dict[str, Any]:
    """A company's suppliers and competitors as named in its SEC filings."""
    s = symbol.strip().upper()
    from api.marketdata.extras import _company_only
    _company_only(s, "Supply chain")

    def fetch():
        names = _names(s)
        try:
            from api.providers import sec_edgar
            self_cik = str((sec_edgar.resolve(s) or {}).get("cik") or "")
        except Exception:
            self_cik = ""
        unavailable, groups = [], {}
        for group, templates in (("suppliers", CUSTOMER + LIKELY), ("customers", PURCHASE), ("competitors", COMPETITOR)):
            groups[group], issues = _collect(names, templates, self_cik, s)
            if issues:
                unavailable.append(f"{group} ({len(issues)} queries incomplete: {', '.join(sorted(set(issues)))})")
        return {"symbol": s, "unavailable": unavailable, "searched_as": names, **groups,
                "method": f"English-language searches of SEC {', '.join(FORMS)} filings over the past two years. "
                          "Includes domestic and foreign registrants. Results are candidate connections. "
                          "Joint filings are excluded where the reporting party is ambiguous. "
                          "Private contracts and disclosures outside EDGAR may be absent.",
                "source": "SEC EDGAR full-text search"}
    return _cached(f"splc:v3:{s}", 900, fetch)
