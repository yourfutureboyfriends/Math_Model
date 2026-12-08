"""
Sanctions screening against OFAC's public lists (free; OFAC's Sanctions List Service) and the UK Sanctions List
(free; the FCDO's single UK list since 28 January 2026). UK entities are all asset freezes and carry no tickers, so
they are matched by name (a possible match, cleared by compliance).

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

When the company's name is known and these lists found nothing to block, the EU, UN and other lists are checked
through CompliAPI (api/compliapi.py; cached 30 days, monthly budget) — its matches follow the same rules.

Files are kept in data/processed/ofac/ with the list's publication date; a refresh replaces them only when every file
downloaded and parsed. Matching never invents a match from a partial word; it can miss a company listed under a name
OFAC hasn't recorded — the screen says what it checked.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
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


UK_URL = "https://sanctionslist.fcdo.gov.uk/docs/UK-Sanctions-List.csv"
SOURCE_LISTS = {"OFAC": ("SDN", "NON-SDN"), "UK": ("UK",)}
LIST_LABEL = {"SDN": "OFAC SDN list", "NON-SDN": "OFAC non-SDN list", "UK": "UK Sanctions List — asset freeze"}


def parse_uk(content: bytes) -> Dict[str, Any]:
    """Entities from the UK Sanctions List CSV (the FCDO's single UK list since 28 January 2026; the OFSI list closed).
    One row per name: rows of one designation (Unique ID) are its primary name, variations and aliases. Every UK
    entity designation is an asset freeze; there are no tickers, so UK screening is by name."""
    text = content.decode("utf-8-sig", "replace")
    first, _, body = text.partition("\n")
    m = re.search(r"Report Date:\s*(\d{1,2}-[A-Za-z]{3}-\d{4})", first)
    published = datetime.strptime(m.group(1), "%d-%b-%Y").date().isoformat() if m else None
    ents: Dict[str, Dict[str, Any]] = {}
    for r in csv.DictReader(io.StringIO(body if m else text)):
        if (r.get("Designation Type") or "").strip() != "Entity":
            continue
        uid = (r.get("Unique ID") or "").strip()
        name = (r.get("Name 6") or "").strip() or " ".join((r.get(f"Name {i}") or "").strip() for i in range(1, 6)).strip()
        if not uid or not name:
            continue
        e = ents.setdefault(uid, {"id": f"UK:{uid}", "list": "UK", "name": None, "program": (r.get("Regime Name") or "").strip()[:120],
                                  "tickers": [], "aliases": []})
        if (r.get("Name type") or "").strip().lower() == "primary name" and not e["name"]:
            e["name"] = name
        else:
            e["aliases"].append(name)
    for e in ents.values():                             # a designation listed only by variations: the first is its name
        if not e["name"] and e["aliases"]:
            e["name"] = e["aliases"].pop(0)
    if len(ents) < 100:
        raise ValueError(f"only {len(ents)} UK entities parsed — not replacing the UK list")
    return {"entities": list(ents.values()), "published": published}


def refresh(get=None) -> Dict[str, Any]:
    """Download OFAC's files and the UK Sanctions List, and replace the stored lists. Each source stands alone: one that
    fails to download or parse keeps its previous entities (and says so) while the other is updated."""
    if get is None:
        import requests

        def get(url):
            r = requests.get(url, timeout=180, headers={"User-Agent": "macro-research-platform sanctions screening"})
            r.raise_for_status()
            return r
    prev = lists() or {}
    prev_meta = (prev.get("meta") or {}).get("sources") or {}
    entities: List[Dict[str, Any]] = []
    sources: Dict[str, Any] = {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:                                                # OFAC: SDN + consolidated non-SDN
        files, published = {}, None
        for f in FILES:
            r = get(BASE + f)
            files[f] = r.content
            m = re.search(r"/(\d{4}-\d{2}-\d{2})/", getattr(r, "url", "") or "")
            published = published or (m.group(1) if m else None)
        ofac = parse(files)["entities"]
        sources["OFAC"] = {"published": published, "fetched_at": now, "entities": len(ofac),
                           "source": "OFAC Sanctions List Service (SDN and consolidated non-SDN lists)"}
    except Exception as e:                                                     # noqa: BLE001 — keep what we had
        ofac = [x for x in prev.get("entities") or [] if x["list"] in SOURCE_LISTS["OFAC"]]
        sources["OFAC"] = {**prev_meta.get("OFAC", {}), "error": f"not refreshed: {str(e)[:160]}"}
    try:                                                # UK Sanctions List (FCDO)
        uk = parse_uk(get(UK_URL).content)
        sources["UK"] = {"published": uk["published"], "fetched_at": now, "entities": len(uk["entities"]),
                         "source": "UK Sanctions List (FCDO)"}
        uk_ents = uk["entities"]
    except Exception as e:                                                     # noqa: BLE001
        uk_ents = [x for x in prev.get("entities") or [] if x["list"] in SOURCE_LISTS["UK"]]
        sources["UK"] = {**prev_meta.get("UK", {}), "error": f"not refreshed: {str(e)[:160]}"}
    entities = ofac + uk_ents
    if not entities:
        raise ValueError("no sanctions list could be loaded: " + "; ".join(v.get("error", "") for v in sources.values()))
    DIR.mkdir(parents=True, exist_ok=True)
    meta = {"published": (sources.get("OFAC") or {}).get("published"), "fetched_at": now, "entities": len(entities),
            "sources": sources, "source": " + ".join(v["source"] for v in sources.values() if v.get("source"))}
    tmp = DIR / "entities.json.tmp"
    tmp.write_text(json.dumps({"meta": meta, "entities": entities}))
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
    c = connect_db(path, timeout=10)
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
def screen(symbol: str, side: str, name: Optional[str] = None, today: Optional[date] = None,
           fail_closed: bool = False) -> Dict[str, Any]:
    """Screen an order (or a personal trade) in `symbol`. `name` is the company's name, when known.
    When `fail_closed=True`, an unavailable or quota-exhausted CompliAPI check blocks the trade."""
    d = lists()
    out: Dict[str, Any] = {"symbol": symbol.strip().upper(), "decision": "PASS", "reasons": [], "matches": [],
                           "published": ((d or {}).get("meta") or {}).get("published"), "checked": []}
    if not d:
        out["decision"] = "BLOCK" if fail_closed else "WARN"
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
            why = (f"sanctions: possible match — '{name}' has the same name as {e['name']} ({LIST_LABEL.get(e['list'], e['list'])}, {e['program']}); "
                   "compliance must clear it before trading")
            out["matches"].append({"kind": "name", "entity": e["id"], "name": e["name"], "program": e["program"], "list": e["list"],
                                   "decision": "BLOCK", "reason": why})
            out["reasons"].append(why)
    order = {"PASS": 0, "WARN": 1, "BLOCK": 2}
    floor = "PASS"
    if name and not any(m["decision"] == "BLOCK" for m in out["matches"]):
        from api import compliapi                                               # the EU, UN … lists (api/compliapi.py)
        x = compliapi.lookup(name, fail_closed=fail_closed)
        out["extra"] = {k: x.get(k) for k in ("checked", "note", "cached", "fetched_at", "fail_closed")}
        if x["checked"]:
            out["checked"].append("extra lists")
            cleared = {(c["symbol"], c["entity"]) for c in clearances(today=today)}
            for m in x["matches"]:
                if m["decision"] == "BLOCK" and (out["symbol"], m["entity"]) in cleared:
                    out["matches"].append({**m, "decision": "PASS", "cleared": True, "reason": None})
                    continue
                out["matches"].append(m)
                out["reasons"].append(m["reason"])
        elif compliapi.enabled() or fail_closed:
            floor = "BLOCK" if fail_closed else "WARN"
            out["reasons"].append(f"sanctions: {x['note']}")
    out["decision"] = max([floor, *(m["decision"] for m in out["matches"])], key=order.get)
    return out
