"""
Sanctions screening against OFAC's public lists (free; downloaded from OFAC's Sanctions List Service).

  lists      SDN (Specially Designated Nationals: property blocked, no dealings at all) and the consolidated non-SDN
             lists, of which the Chinese Military-Industrial Complex list (NS-CMIC, EO 13959) matters most to a fund:
             US persons may not buy those companies' securities; selling (divesting) is permitted. Individuals,
             vessels and aircraft are not securities issuers and are left out.
  matching   1. tickers OFAC itself prints in an entry's remarks ("Equity Ticker CHA US; alt. 0728 HK") against the
                order's symbol, in Yahoo form (CHA, 0728.HK) — certain;
             2. the company's name (and OFAC's aliases), normalised (case, punctuation, LTD / CO / CORPORATION / PJSC …
                dropped) — possible: the same words can belong to a different company.
  decisions  ticker on SDN                    BLOCK, buys and sells
             ticker on NS-CMIC                BLOCK a buy; a sell is a WARN (divestment permitted — record it)
             ticker on another non-SDN list   WARN (e.g. Russian sectoral sanctions restrict new debt / equity)
             name match                       BLOCK until compliance clears it as a false positive (per fund, 90 days)

Files are kept in data/processed/ofac/ with the list's publication date; a refresh replaces them only when every file
downloaded and parsed. Matching never invents a match from a partial word; it can miss a company listed under a name
OFAC hasn't recorded — the screen says what it checked.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

BASE = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/"
FILES = ("SDN.CSV", "ALT.CSV", "CONS_PRIM.CSV", "CONS_ALT.CSV")
DIR = Path(__file__).resolve().parent.parent / "data" / "processed" / "ofac"
CLEAR_DAYS = 90
SKIP_TYPES = {"individual", "vessel", "aircraft"}
# Yahoo suffix → the exchange codes OFAC uses after a ticker ("0728 HK")
SUFFIX_CODES = {"": ("US",), "HK": ("HK",), "SS": ("CH", "C1", "CN"), "SZ": ("CH", "C2", "CN"), "L": ("LN",),
                "DE": ("DE", "GR", "GY"), "F": ("DE", "GR", "GF"), "SI": ("SG", "SP"), "SA": ("BR", "BZ"), "BA": ("AR",),
                "ME": ("RU", "RM", "*"), "TO": ("CA", "CT"), "V": ("CA", "CV"), "T": ("JP", "JT"), "AX": ("AU",), "PA": ("FR", "FP"),
                "MI": ("IT", "IM"), "KS": ("KS",), "TW": ("TT", "TW")}
_STOP = {"LTD", "LIMITED", "CO", "COMPANY", "CORP", "CORPORATION", "INC", "INCORPORATED", "PLC", "PJSC", "OJSC", "JSC", "OAO",
         "ZAO", "AO", "PAO", "LLC", "OOO", "SA", "AG", "NV", "BV", "GROUP", "HOLDINGS", "HOLDING", "THE", "OF", "AND", "CLASS",
         "SHARES", "ORDINARY", "ADR", "H", "A"}
_TICK = re.compile(r"Equity Ticker\s+([^;]+)")


def tickers_in(remarks: str) -> Set[str]:
    """OFAC's "Equity Ticker" remarks as "TICKER CODE" (a ticker printed without an exchange code becomes "TICKER *").
    OFAC writes them three ways: "CHA US", "601698  CN" (two spaces) and "603019CN" (no space); CN is China there."""
    out = set()
    for seg in _TICK.findall(remarks or ""):
        toks = seg.strip().rstrip(".").split()
        if len(toks) >= 2 and re.fullmatch(r"[A-Z0-9]{2}", toks[1]):
            out.add(f"{toks[0]} {toks[1]}")
        elif toks:
            m = re.fullmatch(r"(\d+)([A-Z]{2})", toks[0])
            out.add(f"{m.group(1)} {m.group(2)}" if m else f"{toks[0]} *")
    return out
_mem: Dict[str, Any] = {"mtime": None, "data": None}
_ready: set = set()


def norm(name: str) -> str:
    """Comparable form of a company name: upper case, letters and digits only, legal-form words dropped."""
    words = re.findall(r"[A-Z0-9]+", (name or "").upper().replace("&", " AND "))
    kept = [w for w in words if w not in _STOP]
    return " ".join(kept or words)


def symbol_forms(symbol: str) -> Set[str]:
    """OFAC-style ticker forms of a Yahoo symbol: CHA → {CHA US}; 0728.HK → {0728 HK, 728 HK}."""
    s = (symbol or "").strip().upper()
    base, _, suf = s.partition(".") if "." in s and not s.startswith(".") else (s, "", "")
    if suf and suf not in SUFFIX_CODES:               # a share class (BRK.B) rather than an exchange suffix
        base, suf = s, ""
    bases = {base, base.replace("-", "."), base.lstrip("0") or base}
    return {f"{b} {code}" for b in bases for code in SUFFIX_CODES.get(suf, ())} | {f"{b} *" for b in bases}


# ── the lists ─────────────────────────────────────────────────────────────
def parse(files: Dict[str, bytes]) -> Dict[str, Any]:
    """Entities from OFAC's CSV files (primary records + aliases)."""
    def rows(b: bytes):
        return list(csv.reader(io.StringIO(b.decode("latin-1"))))
    ents: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for lst, prim in (("SDN", "SDN.CSV"), ("NON-SDN", "CONS_PRIM.CSV")):
        for r in rows(files[prim]):
            if len(r) < 4 or not r[0].strip().isdigit():
                continue
            typ = r[2].strip().strip("-").strip().lower() or "entity"
            if typ in SKIP_TYPES:
                continue
            remarks = r[11] if len(r) > 11 else ""
            ents[(lst, r[0].strip())] = {"id": f"{lst}:{r[0].strip()}", "list": lst, "name": r[1].strip(), "program": r[3].strip(),
                                         "tickers": sorted(tickers_in(remarks)), "aliases": []}
    for lst, alt in (("SDN", "ALT.CSV"), ("NON-SDN", "CONS_ALT.CSV")):
        for r in rows(files[alt]):
            if len(r) >= 4 and (lst, r[0].strip()) in ents:
                ents[(lst, r[0].strip())]["aliases"].append(r[3].strip())
    if len(ents) < 100:
        raise ValueError(f"only {len(ents)} entities parsed — not replacing the lists")
    return {"entities": list(ents.values())}


def refresh(get=None) -> Dict[str, Any]:
    """Download OFAC's files and replace the stored lists (only when every file downloaded and parsed)."""
    if get is None:
        import requests

        def get(url):
            r = requests.get(url, timeout=120, headers={"User-Agent": "macro-research-platform sanctions screening"})
            r.raise_for_status()
            return r
    files, published = {}, None
    for f in FILES:
        r = get(BASE + f)
        files[f] = r.content
        m = re.search(r"/(\d{4}-\d{2}-\d{2})/", getattr(r, "url", "") or "")
        published = published or (m.group(1) if m else None)
    data = parse(files)
    DIR.mkdir(parents=True, exist_ok=True)
    meta = {"published": published, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "entities": len(data["entities"]), "source": "OFAC Sanctions List Service (SDN and consolidated non-SDN lists)"}
    tmp = DIR / "entities.json.tmp"
    tmp.write_text(json.dumps({"meta": meta, **data}))
    tmp.replace(DIR / "entities.json")
    _mem.update(mtime=None, data=None)
    return meta


def lists() -> Optional[Dict[str, Any]]:
    """The stored lists (cached in memory until the file changes), or None before the first refresh."""
    p = DIR / "entities.json"
    try:
        mt = p.stat().st_mtime
    except OSError:
        return None
    if _mem["mtime"] != mt:
        d = json.loads(p.read_text())
        by_ticker: Dict[str, List[Dict[str, Any]]] = {}
        by_name: Dict[str, List[Dict[str, Any]]] = {}
        for e in d["entities"]:
            for t in e["tickers"]:
                by_ticker.setdefault(t, []).append(e)
            for n in [e["name"], *e["aliases"]]:
                k = norm(n)
                if len(k) >= 4:
                    by_name.setdefault(k, []).append(e)
        _mem.update(mtime=mt, data={**d, "by_ticker": by_ticker, "by_name": by_name})
    return _mem["data"]


def status() -> Dict[str, Any]:
    d = lists()
    return {"loaded": bool(d), **((d or {}).get("meta") or {}),
            "stale": bool(d) and (time.time() - (DIR / "entities.json").stat().st_mtime) > 8 * 86400}


# ── clearances (per fund) ─────────────────────────────────────────────────
@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("""CREATE TABLE IF NOT EXISTS sanctions_clearances (
                id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, entity TEXT NOT NULL, note TEXT NOT NULL,
                cleared_by TEXT NOT NULL, cleared_at TEXT NOT NULL, expires_on TEXT NOT NULL)""")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def clear(symbol: str, entity_id: str, note: str, by: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Compliance clears a NAME match as a false positive for this fund (a ticker match can't be cleared)."""
    today = today or date.today()
    note = (note or "").strip()
    if len(note) < 10:
        raise ValueError("say why it is a different company (at least 10 characters)")
    s = symbol.strip().upper()
    with _conn() as c:
        cid = c.execute("INSERT INTO sanctions_clearances (symbol, entity, note, cleared_by, cleared_at, expires_on) VALUES (?,?,?,?,?,?)",
                        (s, entity_id, note[:1000], by, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         (today + timedelta(days=CLEAR_DAYS)).isoformat())).lastrowid
        return dict(c.execute("SELECT * FROM sanctions_clearances WHERE id = ?", (cid,)).fetchone())


def clearances(active_only: bool = True, today: Optional[date] = None) -> List[Dict[str, Any]]:
    today = (today or date.today()).isoformat()
    with _conn() as c:
        q = "SELECT * FROM sanctions_clearances" + (" WHERE expires_on > ?" if active_only else "") + " ORDER BY id DESC"
        return [dict(r) for r in c.execute(q, (today,) if active_only else ())]


# ── screening ────────────────────────────────────────────────────────────
def screen(symbol: str, side: str, name: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """Screen an order (or a personal trade) in `symbol`. `name` is the company's name, when known."""
    d = lists()
    out: Dict[str, Any] = {"symbol": symbol.strip().upper(), "decision": "PASS", "reasons": [], "matches": [],
                           "published": ((d or {}).get("meta") or {}).get("published"), "checked": []}
    if not d:
        out["decision"] = "WARN"
        out["reasons"].append("sanctions lists not loaded yet — refresh them (Restricted List → Sanctions)")
        return out
    buy = side.upper() in ("BUY", "LONG") or side == "+"
    seen = set()
    out["checked"].append("ticker")
    for form in symbol_forms(symbol):
        for e in d["by_ticker"].get(form, []):
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            cmic = "CMIC" in e["program"]
            if e["list"] == "SDN":
                dec = "BLOCK"
                why = f"sanctions: {e['name']} is on OFAC's SDN list ({e['program']}) — no dealings"
            elif cmic:
                dec = "BLOCK" if buy else "WARN"
                why = (f"sanctions: {e['name']} is on OFAC's Chinese Military-Industrial Complex list — US persons may not buy"
                       if buy else f"sanctions: {e['name']} is on the CMIC list — selling (divesting) is permitted; it is recorded")
            else:
                dec = "WARN"
                why = f"sanctions: {e['name']} is on an OFAC non-SDN list ({e['program']}) — check what the programme restricts"
            out["matches"].append({"kind": "ticker", "entity": e["id"], "name": e["name"], "program": e["program"], "list": e["list"],
                                   "ticker": form, "decision": dec, "reason": why})
            out["reasons"].append(why)
    if name and not out["matches"]:
        out["checked"].append("name")
        cleared = {(c["symbol"], c["entity"]) for c in clearances(today=today)}
        for e in d["by_name"].get(norm(name), []):
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            if (out["symbol"], e["id"]) in cleared:
                out["matches"].append({"kind": "name", "entity": e["id"], "name": e["name"], "program": e["program"],
                                       "list": e["list"], "decision": "PASS", "cleared": True})
                continue
            why = (f"sanctions: possible match — '{name}' has the same name as {e['name']} ({e['list']}, {e['program']}); "
                   "compliance must clear it before trading")
            out["matches"].append({"kind": "name", "entity": e["id"], "name": e["name"], "program": e["program"], "list": e["list"],
                                   "decision": "BLOCK", "reason": why})
            out["reasons"].append(why)
    order = {"PASS": 0, "WARN": 1, "BLOCK": 2}
    out["decision"] = max((m["decision"] for m in out["matches"]), key=order.get, default="PASS")
    return out
