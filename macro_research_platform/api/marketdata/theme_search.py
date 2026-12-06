"""
Thematic filing search (THEME): which companies talk about a theme in their SEC filings, who started recently, and
how often the theme has come up quarter by quarter — from EDGAR full-text search (every filing since 2001, free).

  search(q, forms, days)   companies whose filings (and exhibits) in the window match the query, with filing counts,
                           first / latest match, and whether the company is new to the theme (no match in the window
                           before); sector, size and factor profile from the fundamental screener where covered
  trend(q, forms)          matching documents per quarter for 12 quarters, against documents mentioning "risk factors"
                           (in nearly every 10-K / 10-Q) as a yardstick for filing-season swings
  snippet(url, q)          the sentences around the first matches in one document, read on demand

Query syntax is EDGAR's: words (exact word, no stemming — use OR for plurals), "quoted phrases", OR, and -exclusions.
"""
from __future__ import annotations

import html
import logging
import re
import time
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

EFTS = "https://efts.sec.gov/LATEST/search-index"
PAGE = 100                      # EDGAR returns at most 100 hits a request
MAX_HITS = 2000                 # documents read per window; beyond this the company list is marked incomplete
FORM_SETS = {
    "periodic": "10-K,10-Q,20-F,40-F",
    "8k": "8-K,6-K",
    "all": "10-K,10-Q,20-F,40-F,8-K,6-K,DEF 14A,S-1,424B4",
}
WINDOWS = (30, 90, 180, 365)
YARDSTICK = '"risk factors"'
SOURCE = "SEC EDGAR full-text search (efts.sec.gov); fundamental screener table for sector and profile"
PRESETS = [
    {"name": "Tariffs", "q": "tariff OR tariffs"},
    {"name": "GLP-1 / obesity drugs", "q": '"GLP-1" OR semaglutide OR tirzepatide'},
    {"name": "AI data-center power", "q": '"data center" "power" "artificial intelligence"'},
    {"name": "Reshoring", "q": "reshoring OR nearshoring OR onshoring"},
    {"name": "Going concern", "q": '"substantial doubt" "going concern"'},
    {"name": "Share buyback authorised", "q": '"share repurchase program" authorized'},
    {"name": "Stablecoins", "q": "stablecoin OR stablecoins"},
    {"name": "Cybersecurity incident", "q": '"cybersecurity incident" unauthorized'},
]
_TICKERS = re.compile(r"\(([A-Z0-9.\-]{1,10}(?:,\s*[A-Z0-9.\-]{1,10})*)\)\s*\(CIK")
_ARCHIVE = re.compile(r"^https://www\.sec\.gov/Archives/edgar/data/\d{1,10}/\d{18}/[A-Za-z0-9._\-]{1,120}$")


class SearchError(RuntimeError):
    pass


def validate_query(q: str) -> str:
    q = " ".join((q or "").split())
    if len(q) < 3:
        raise ValueError("Enter a word or phrase of at least 3 characters.")
    if len(q) > 200:
        raise ValueError("Keep the query under 200 characters.")
    if q.count('"') % 2:
        raise ValueError("A quoted phrase is missing its closing quote.")
    return q


def _efts(params: Dict[str, Any]) -> Dict[str, Any]:
    import requests
    from api.providers import sec_edgar as se
    for attempt in range(3):
        se.wait_for_request_slot()
        try:
            r = requests.get(EFTS, params=params, headers={"User-Agent": se.USER_AGENT}, timeout=45)
        except requests.RequestException as e:
            err = e
        else:
            if r.status_code == 200:
                return r.json()
            if r.status_code == 400:
                raise ValueError("EDGAR couldn't parse that query — check quotes and OR / - operators.")
            err = RuntimeError(f"HTTP {r.status_code}")
        time.sleep(2 * (attempt + 1))
    raise SearchError(f"EDGAR full-text search is unavailable right now ({err}).")


def _params(q: str, forms: str, start: date, end: date, offset: int = 0) -> Dict[str, Any]:
    return {"q": q, "forms": FORM_SETS[forms], "dateRange": "custom", "startdt": start.isoformat(),
            "enddt": end.isoformat(), "from": offset}


def _hits(q: str, forms: str, start: date, end: date, limit: int = MAX_HITS) -> Tuple[List[Dict[str, Any]], int, bool]:
    """(documents, total matching, complete?) for a window, paging up to `limit` documents."""
    first = _efts(_params(q, forms, start, end))
    total = int(first["hits"]["total"]["value"])
    exact = first["hits"]["total"].get("relation", "eq") == "eq"
    docs = list(first["hits"]["hits"])
    while len(docs) < min(total, limit):
        page = _efts(_params(q, forms, start, end, len(docs)))["hits"]["hits"]
        if not page:
            break
        docs += page
    return docs, total, exact and len(docs) >= total


def doc_url(hit: Dict[str, Any]) -> str:
    """The matching document itself (main filing or exhibit) on sec.gov."""
    s = hit["_source"]
    adsh, _, name = hit["_id"].partition(":")
    cik = int((s.get("ciks") or ["0"])[0])
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{name}"


def parse_display(name: str) -> Tuple[str, List[str]]:
    """'TerraVolt Holdings, Inc.  (GEDC)  (CIK 0001174891)' → ('TerraVolt Holdings, Inc.', ['GEDC'])."""
    m = _TICKERS.search(name or "")
    tickers = [t.strip() for t in m.group(1).split(",")] if m else []
    clean = re.sub(r"\s*\((?:[A-Z0-9.,\-\s]+)\)\s*\(CIK \d+\)\s*$", "", name or "")
    clean = re.sub(r"\s*\(CIK \d+\)\s*$", "", clean).strip()
    return clean, tickers


def group_companies(docs: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Matching documents → one entry per filer (the first CIK on a filing is the filer)."""
    out: Dict[int, Dict[str, Any]] = {}
    for h in docs:
        s = h["_source"]
        if not s.get("ciks"):
            continue
        cik = int(s["ciks"][0])
        name, tickers = parse_display((s.get("display_names") or [""])[0])
        c = out.setdefault(cik, {"cik": cik, "name": name, "tickers": tickers, "sic": (s.get("sics") or [None])[0],
                                 "filings": set(), "documents": 0, "forms": set(), "first": s["file_date"],
                                 "latest": s["file_date"], "latest_url": doc_url(h), "latest_form": s.get("form")})
        c["documents"] += 1
        c["filings"].add(s.get("adsh") or h["_id"].split(":")[0])
        c["forms"].add(s.get("form") or s.get("root_forms", [""])[0])
        c["first"] = min(c["first"], s["file_date"])
        if s["file_date"] > c["latest"] or (s["file_date"] == c["latest"] and s.get("file_type") == s.get("form")):
            c["latest"], c["latest_url"], c["latest_form"] = s["file_date"], doc_url(h), s.get("form")
    return out


def _enrich(companies: Dict[int, Dict[str, Any]]) -> List[Dict[str, Any]]:
    try:
        from api.marketdata import fundamental_screen as fs
        by_cik = {r["cik"]: r for r in (fs.load_table() or {}).get("rows", []) if r.get("cik")}
    except Exception:                                            # noqa: BLE001 — search works without profiles
        by_cik = {}
    profile_keys = ("factor_value", "factor_quality", "factor_growth", "factor_momentum", "factor_low_vol")
    rows = []
    for c in companies.values():
        row = by_cik.get(c["cik"])
        sym = (row or {}).get("symbol") or (c["tickers"][0].replace(".", "-") if c["tickers"] else None)
        out = {**{k: v for k, v in c.items() if k not in ("filings", "forms")}, "symbol": sym,
               "filings": len(c["filings"]), "forms": sorted(f for f in c["forms"] if f)}
        if row:
            out.update(name=row.get("name") or c["name"], sector=row.get("sector"), market_cap=row.get("market_cap"),
                       profile={k: row.get(k) for k in profile_keys})
        rows.append(out)
    return rows


def search(q: str, forms: str = "periodic", days: int = 180, today: Optional[date] = None) -> Dict[str, Any]:
    """Companies matching the query in the last `days`, each flagged new if it had no match in the `days` before."""
    from api.marketdata.core import _cached
    q = validate_query(q)
    if forms not in FORM_SETS:
        raise ValueError(f"forms must be one of {', '.join(FORM_SETS)}")
    if days not in WINDOWS:
        raise ValueError(f"days must be one of {', '.join(map(str, WINDOWS))}")
    end = today or date.today()
    start = end - timedelta(days=days - 1)
    p_end = start - timedelta(days=1)
    p_start = p_end - timedelta(days=days - 1)

    def fetch():
        docs, total, complete = _hits(q, forms, start, end)
        prev_docs, prev_total, prev_complete = _hits(q, forms, p_start, p_end)
        now = group_companies(docs)
        before = set(group_companies(prev_docs))
        rows = _enrich(now)
        for r in rows:
            r["new"] = r["cik"] not in before
        rows.sort(key=lambda r: (-r["filings"], -r["documents"], r["name"] or ""))
        sectors: Dict[str, int] = {}
        for r in rows:
            if r.get("sector"):
                sectors[r["sector"]] = sectors.get(r["sector"], 0) + 1
        return {"query": q, "forms": forms, "forms_searched": FORM_SETS[forms], "days": days,
                "window": {"start": start.isoformat(), "end": end.isoformat()},
                "previous_window": {"start": p_start.isoformat(), "end": p_end.isoformat()},
                "documents": total, "documents_read": len(docs), "complete": complete,
                "previous_documents": prev_total, "previous_complete": prev_complete,
                "companies": rows, "company_count": len(rows), "new_count": sum(r["new"] for r in rows),
                "previous_company_count": len(before),
                "sectors": sorted(sectors.items(), key=lambda kv: -kv[1]),
                "source": SOURCE,
                "note": ("‘New’ means no matching filing in the previous window of the same length"
                         + ("" if prev_complete else f" — the previous window had more than {MAX_HITS:,} matching documents, "
                                                     "so a few ‘new’ companies may have matched there too") + ".")}
    return _cached(f"theme:search:{forms}:{days}:{end}:{q}", 6 * 3600, fetch)


def _quarter_end(start: date) -> date:
    return date(start.year + (start.month == 10), start.month % 12 + 3 if start.month < 10 else 1, 1) - timedelta(days=1)


def quarters(n: int, today: Optional[date] = None) -> List[Tuple[str, date, date]]:
    """The last n calendar quarters, oldest first, the current one cut at today."""
    today = today or date.today()
    y, qn = today.year, (today.month - 1) // 3 + 1
    out = []
    for _ in range(n):
        start = date(y, 3 * qn - 2, 1)
        end = min(today, _quarter_end(start))
        out.append((f"{y}Q{qn}", start, end))
        y, qn = (y - 1, 4) if qn == 1 else (y, qn - 1)
    return out[::-1]


def trend(q: str, forms: str = "periodic", n: int = 12, today: Optional[date] = None) -> Dict[str, Any]:
    """Matching documents per quarter, and per 1,000 documents mentioning "risk factors" (a filing-volume yardstick)."""
    from api.marketdata.core import _cached
    q = validate_query(q)
    if forms not in FORM_SETS:
        raise ValueError(f"forms must be one of {', '.join(FORM_SETS)}")
    qs = quarters(n, today)

    def fetch():
        rows = []
        for label, s, e in qs:
            t = _efts(_params(q, forms, s, e))["hits"]["total"]
            y = _efts(_params(YARDSTICK, forms, s, e))["hits"]["total"]
            rows.append({"quarter": label, "start": s.isoformat(), "end": e.isoformat(), "documents": int(t["value"]),
                         "documents_capped": t.get("relation") != "eq", "yardstick": int(y["value"]),
                         "per_1000": round(1000 * int(t["value"]) / int(y["value"]), 2) if int(y["value"]) else None,
                         "partial": e < _quarter_end(s)})
        return {"query": q, "forms": forms, "quarters": rows, "yardstick": YARDSTICK, "source": SOURCE,
                "note": ("Documents include exhibits. EDGAR caps counts at 10,000 a query; capped quarters are marked. "
                         "Per 1,000 compares with documents mentioning “risk factors” in the same forms, which "
                         "evens out filing seasons (most 10-Ks arrive in Q1). The current quarter is partial.")}
    return _cached(f"theme:trend:{forms}:{n}:{qs[-1][2]}:{q}", 12 * 3600, fetch)


def _terms(q: str) -> List[str]:
    """The positive words and phrases of a query, for highlighting."""
    phrases = re.findall(r'"([^"]+)"', q)
    rest = re.sub(r'"[^"]*"', " ", q)
    words = [w for w in rest.split() if w.upper() not in ("OR", "AND") and not w.startswith("-") and len(w) > 1]
    return [t for t in phrases + words if t.strip()]


def extract_snippets(text: str, q: str, limit: int = 3, width: int = 260) -> List[str]:
    """Up to `limit` passages around the query's terms in plain text (each a sentence-ish window)."""
    terms = _terms(q)
    if not terms:
        return []
    pat = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.I)
    out, last_end = [], -1
    for m in pat.finditer(text):
        if m.start() < last_end:
            continue
        a, b = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
        a = text.rfind(" ", 0, a) + 1 if a > 0 else 0
        b2 = text.find(" ", b)
        b = b2 if b2 != -1 else len(text)
        out.append(("…" if a > 0 else "") + text[a:b].strip() + ("…" if b < len(text) else ""))
        last_end = b
        if len(out) >= limit:
            break
    return out


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|ix:header)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def snippet(url: str, q: str) -> Dict[str, Any]:
    """Passages around the query in one matching document (sec.gov archive URLs only)."""
    from api.marketdata.core import _cached
    q = validate_query(q)
    if not _ARCHIVE.match(url or ""):
        raise ValueError("Not an SEC archive document URL.")

    def fetch():
        import requests
        from api.providers import sec_edgar as se
        for attempt in range(3):                                 # SEC answers bursts with 429: back off
            se.wait_for_request_slot()
            r = requests.get(url, headers={"User-Agent": se.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, timeout=60)
            if r.status_code not in (429, 503):
                break
            time.sleep(3 * (attempt + 1))
        if r.status_code == 404:
            raise LookupError("That document is no longer at this address.")
        if r.status_code in (429, 503):
            raise SearchError("SEC is limiting requests right now — try again in a few minutes, or open the filing.")
        if r.status_code != 200:
            raise SearchError(f"SEC returned HTTP {r.status_code} for this document — open the filing instead.")
        text = html_to_text(r.text[:8_000_000])
        return {"url": url, "query": q, "snippets": extract_snippets(text, q), "source": "SEC EDGAR filing text"}
    return _cached(f"theme:snip:{url}:{q}", 7 * 86400, fetch)


def meta() -> Dict[str, Any]:
    return {"presets": PRESETS, "forms": {k: v for k, v in FORM_SETS.items()}, "windows": list(WINDOWS),
            "max_documents": MAX_HITS, "source": SOURCE,
            "syntax": "Words match exactly (no plurals: use tariff OR tariffs). \"Quoted phrases\", OR, and -word to exclude."}
