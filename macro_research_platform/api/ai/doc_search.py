"""
Document tools for the research assistant: the same question asked of several companies' filings or earnings calls
at once, and a search of what central banks have said. Every passage carries where it came from (company, filing or
call, date, and a link when the source has one) so the answer can cite it and the reader can open it.

  compare_filings(symbols, query)   the best passages per company from each one's latest 10-K, 10-Qs and 8-Ks (BM25)
  compare_calls(symbols, query)     the best speaker turns per company from its earnings-call transcripts
  central_bank_search(query, bank)  passages from the speeches, decisions and minutes the CBW screen has read
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

MAX_COMPANIES = 6


def _symbols(symbols: Any) -> List[str]:
    if isinstance(symbols, str):
        symbols = re.split(r"[,\s]+", symbols)
    out = list(dict.fromkeys(s.strip().upper() for s in symbols or [] if isinstance(s, str) and s.strip()))
    if not out:
        raise ValueError("Give one or more tickers, e.g. ['AAPL', 'MSFT'].")
    return out[:MAX_COMPANIES]


def compare_filings(symbols: Any, query: str, per_company: int = 2) -> Dict[str, Any]:
    from api.marketdata import bbgplus
    syms = _symbols(symbols)

    def one(sym: str) -> Dict[str, Any]:
        try:
            r = bbgplus.filing_search(sym, query, limit=per_company)
            return {"company": sym, "passages": [{"company": sym, "filing": f"{h['form']} filed {h['filed']}", "period": h["period"],
                                                  "section": h["section"], "url": h["url"], "text": h["text"][:600]}
                                                 for h in r["hits"]],
                    "searched": [f"{d['form']} {d['filed']}" for d in r["documents"]]}
        except Exception as e:                                           # noqa: BLE001 — one company's gap is reported
            return {"company": sym, "passages": [], "error": str(e)[:160]}
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(one, syms))
    return {"query": query, "companies": rows,
            "note": "No passage for a company means its latest filings do not discuss this in those words; say so rather "
                    "than infer."}


def compare_calls(symbols: Any, query: str, per_company: int = 2) -> Dict[str, Any]:
    from api.marketdata import bbgfree
    syms = _symbols(symbols)

    def one(sym: str) -> Dict[str, Any]:
        try:
            r = bbgfree.transcript_search(sym, query, limit=per_company)
            return {"company": sym, "passages": [{"company": sym, "call": h["quarter"], "date": h["date"], "speaker": h["speaker"],
                                                  "text": h["text"][:550]} for h in r["hits"]]}
        except Exception as e:                                           # noqa: BLE001
            return {"company": sym, "passages": [], "error": str(e)[:160]}
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(one, syms))
    return {"query": query, "companies": rows}


# ── central banks: the CBW screen's documents on disk ────────────────────────

def _cb_corpus() -> List[Dict[str, Any]]:
    from api.marketdata import cbwatch
    try:
        hist = json.loads((cbwatch.STORE / "history.json").read_text())
    except Exception:
        return []
    names = {b["id"]: b["name"] for b in cbwatch.BANKS}
    out = []
    for link, meta in hist.items():
        path = cbwatch.STORE / ("doc_" + hashlib.sha1(link.encode()).hexdigest()[:20] + ".txt")
        if not path.exists():
            continue
        paras = [p.strip() for p in path.read_text().split("\n\n") if len(p.split()) >= 12]
        buf: List[str] = []
        for p in paras:                                                  # ~120–250-word passages
            buf.append(p)
            if sum(len(x.split()) for x in buf) >= 120:
                out.append({**meta, "bank_id": meta["bank"], "bank": names.get(meta["bank"], meta["bank"]), "url": link, "text": " ".join(buf)})
                buf = []
        if buf:
            out.append({**meta, "bank_id": meta["bank"], "bank": names.get(meta["bank"], meta["bank"]), "url": link, "text": " ".join(buf)})
    return out


def central_bank_search(query: str, bank: Optional[str] = None, limit: int = 5) -> Dict[str, Any]:
    from api.marketdata.bbgplus import _stem, _terms
    terms = list(dict.fromkeys(_stem(t) for t in _terms(query or "")))
    if not terms:
        raise ValueError("Type a few words to search for, e.g. 'wage growth' or 'balance sheet'.")
    corpus = _cb_corpus()
    if bank:
        b = bank.strip().lower()
        corpus = [c for c in corpus if b in c["bank"].lower() or b == (c.get("bank_id") or "")]
    if not corpus:
        return {"query": query, "passages": [], "note": "No central-bank documents are stored yet — open the CBW screen once "
                                                       "so they are read."}
    toks = [[_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9\-]*", c["text"].lower())] for c in corpus]
    n, avg = len(toks), sum(len(t) for t in toks) / len(toks)
    df = {w: sum(1 for t in toks if w in t) for w in terms}
    scored = []
    for c, t in zip(corpus, toks):
        s, cov = 0.0, 0
        for w in terms:
            tf = t.count(w)
            if tf:
                cov += 1
                s += math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(t) / avg))
        if s:
            scored.append((s * (0.5 + cov / len(terms)), c))
    scored.sort(key=lambda x: -x[0])
    return {"query": query, "documents_searched": len({c["url"] for c in corpus}),
            "passages": [{k: c.get(k) for k in ("bank", "date", "kind", "speaker", "title", "url")} | {"text": c["text"][:650]}
                         for _, c in scored[:limit]],
            "source": "Central banks' own speeches, decisions and minutes, as read by the CBW screen (Fed, ECB, BoE, BoJ, BoC, RBA)"}
