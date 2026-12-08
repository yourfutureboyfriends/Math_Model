"""
Event-driven idea feeds (EVNT): market-wide scans of what companies, insiders and funds just did, from free sources.

  insider clusters   two or more officers/directors buying their own company's shares in the open market (Form 4, code P)
  activist stakes    new Schedule 13D filings: someone crossed 5% of a company and says they may seek to influence it
  red flags          8-Ks reporting a restatement, auditor change, bankruptcy, delisting notice, debt acceleration,
                     impairment, restructuring costs or a cybersecurity incident
  earnings moves     every 8-K earnings release (item 2.02) in the last 15 sessions, with the share price's reaction
                     against SPY over the three days around it and the drift since
  fund adds          names new in the latest 13F of the concentrated fundamental funds the platform tracks
  revisions          S&P 500 members whose consensus next-year EPS rose or fell most in 30 days (Yahoo estimates)

The first three come from SEC EDGAR's daily form index (every filing of the business day) and the filings themselves
(Form 4 XML, 8-K / 13D headers). Each processed day is kept on disk for good, so a daily run fetches one new day
(~1,500 requests at SEC's fair-access pace, a few minutes); the first run back-fills 30 calendar days, newest first.

Each feed carries the evidence for acting on it: the platform's own test where one exists (PROOF / ALPHA), otherwise
the published research, labelled as untested here. A feed is a list of things to look at, not a recommendation.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "events"
DAYS_DIR = STORE / "days"
SNAPSHOT = STORE / "feeds.json"
DAY_VERSION = 2                  # 2: filings de-duplicated by accession (the index lists each under every party)
WINDOW_DAYS = 30                 # calendar days of filings the feeds look back over
EARNINGS_SESSIONS = 15           # earnings releases whose reaction day is within the last N sessions
MAX_FAILED_SHARE = 0.03          # a day with more failed requests than this is not saved (retried next run)
LARGE_SINGLE_BUY = 500_000       # one officer/director buying at least this much is listed even without a cluster
MIN_PRICE, MIN_ADV = 5.0, 5e6    # earnings moves: skip penny stocks and names trading under $5m a day
NY = ZoneInfo("America/New_York")
SOURCE = ("SEC EDGAR daily form index, Form 4 filings and 8-K / Schedule 13D headers; Massive daily prices; "
          "SEC 13F filings; Yahoo Finance analyst estimates")

_lock = threading.Lock()
_status: Dict[str, Any] = {"state": "idle"}
_memo: Dict[str, Any] = {"key": None, "value": None}

# 8-K items as SEC's header spells them ("ITEM INFORMATION: …") → item number. Matched on a distinctive phrase.
ITEM_PHRASES: Tuple[Tuple[str, str], ...] = (
    ("non-reliance", "4.02"), ("certifying accountant", "4.01"), ("results of operations", "2.02"),
    ("material impairment", "2.06"), ("exit or disposal", "2.05"), ("triggering events", "2.04"),
    ("creation of a direct financial", "2.03"), ("notice of delisting", "3.01"), ("bankruptcy", "1.03"),
    ("cybersecurity", "1.05"), ("termination of a material", "1.02"), ("entry into a material", "1.01"),
    ("completion of acquisition", "2.01"), ("unregistered sales", "3.02"), ("material modification", "3.03"),
    ("changes in control", "5.01"), ("departure of directors", "5.02"), ("amendments to articles", "5.03"),
    ("temporary suspension", "5.04"), ("code of ethics", "5.05"), ("submission of matters", "5.07"),
    ("shareholder director nominations", "5.08"), ("regulation fd", "7.01"), ("other events", "8.01"),
    ("financial statements and exhibits", "9.01"), ("mine safety", "1.04"),
)
# Red flags, most serious first (the order ranks a filing carrying several)
RED_FLAGS: Dict[str, str] = {
    "4.02": "Past financial statements can no longer be relied on (restatement)",
    "1.03": "Bankruptcy or receivership",
    "3.01": "Delisting notice or failure to meet a listing rule",
    "4.01": "Auditor changed",
    "2.04": "Event that accelerates or increases a debt obligation",
    "1.05": "Material cybersecurity incident",
    "2.06": "Material impairment",
    "2.05": "Exit or restructuring costs",
}

_INDEX_ROW = re.compile(r"^(?P<form>\S+(?: \S+)*?)\s{2,}(?P<name>.*?)\s+(?P<cik>\d+)\s+(?P<date>\d{8})\s+(?P<path>edgar/\S+)\s*$")


# ── SEC access ────────────────────────────────────────────────────────────────────────────────────────────────────────
MIN_INTERVAL = 0.2               # the bulk read stays under 5 requests/s, leaving SEC headroom for interactive pages
_pace_lock = threading.Lock()
_last = [0.0]
_abort = threading.Event()       # set once SEC starts refusing: every pending request gives up at once


class SecThrottled(RuntimeError):
    """SEC kept answering 429/503: it is limiting this machine, so the build stops and resumes at the next run."""


def _pace() -> None:
    with _pace_lock:
        wait = MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def _sec_text(path: str, header_only: bool = False) -> Optional[str]:
    """A file under sec.gov/Archives as text (None on 404). `header_only` stops reading at the end of the SEC header."""
    import requests
    from api.providers import sec_edgar as se
    url = path if path.startswith("http") else f"https://www.sec.gov/Archives/{path}"
    for attempt in range(3):
        if _abort.is_set():
            raise SecThrottled("SEC is limiting requests from this machine")
        _pace()
        se.wait_for_request_slot()
        r = requests.get(url, headers={"User-Agent": se.USER_AGENT, "Accept-Encoding": "gzip, deflate"},
                         timeout=60, stream=header_only)
        if r.status_code == 404:
            return None
        if r.status_code == 403:
            raise se.EdgarError("SEC refused the request — set SEC_USER_AGENT to 'Your Name your@email' (SEC fair-access rule).")
        if r.status_code in (429, 503):
            r.close()
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        if not header_only:
            return r.text
        buf = b""
        for chunk in r.iter_content(4096):
            buf += chunk
            if b"</SEC-HEADER>" in buf or len(buf) > 40_000:
                break
        r.close()
        return buf.decode("latin-1")
    _abort.set()
    raise SecThrottled(f"SEC kept refusing requests ({url})")


def parse_daily_index(text: str) -> List[Dict[str, str]]:
    """Rows of an EDGAR daily form index: form, company, CIK, date filed, path to the full submission."""
    out = []
    for line in text.splitlines():
        m = _INDEX_ROW.match(line)
        if m:
            d = m.group("date")
            out.append({"form": m.group("form"), "name": m.group("name").strip(), "cik": int(m.group("cik")),
                        "filed": f"{d[:4]}-{d[4:6]}-{d[6:]}", "path": m.group("path")})
    return out


def _accession(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".txt")


def filing_url(path: str) -> str:
    """The filing's index page on sec.gov (lists every document in it)."""
    parts = path.split("/")
    acc = _accession(path)
    return f"https://www.sec.gov/Archives/edgar/data/{parts[2]}/{acc.replace('-', '')}/{acc}-index.htm"


def item_codes(names: Iterable[str]) -> List[str]:
    out = []
    for n in names:
        low = n.lower()
        code = next((c for phrase, c in ITEM_PHRASES if phrase in low), None)
        if code and code not in out:
            out.append(code)
    return out


def parse_header(text: str) -> Dict[str, Any]:
    """The SEC header of a submission: acceptance time (New York), form, 8-K items and each party's CIK and name."""
    out: Dict[str, Any] = {"items": [], "parties": {}}
    if m := re.search(r"<ACCEPTANCE-DATETIME>(\d{14})", text):
        out["accepted"] = datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=NY).isoformat()
    if m := re.search(r"CONFORMED SUBMISSION TYPE:\s*(\S.*)", text):
        out["form"] = m.group(1).strip()
    out["items"] = item_codes(re.findall(r"ITEM INFORMATION:\s*(.+)", text))
    section = None
    for line in text.splitlines():
        s = line.strip()
        if re.fullmatch(r"(FILER|SUBJECT COMPANY|FILED BY|REPORTING-OWNER|ISSUER):", s):
            section = s[:-1]
            out["parties"].setdefault(section, {})
        elif section and s.startswith("COMPANY CONFORMED NAME:"):
            out["parties"][section].setdefault("name", s.split(":", 1)[1].strip())
        elif section and s.startswith("CENTRAL INDEX KEY:"):
            out["parties"][section].setdefault("cik", int(s.split(":", 1)[1].strip()))
    return out


def parse_form4_submission(text: str, path: str, filed: str) -> Optional[Dict[str, Any]]:
    """Open-market purchases and sales (codes P and S) in one Form 4 submission, with the issuer; None if it has none."""
    from api.marketdata.flow_evidence import parse_form4
    m = re.search(r"<XML>\s*(.*?)\s*</XML>", text, re.S)
    if not m:
        return None
    xml = m.group(1)
    rows = [r for r in parse_form4(xml.encode("utf-8", "replace"), _accession(path), filed, filing_url(path))
            if r["code"] in ("P", "S") and r.get("shares")]
    if not rows:
        return None
    sym = (re.search(r"<issuerTradingSymbol>\s*([^<]*)<", xml) or [None, ""])[1].strip().upper()
    cik = (re.search(r"<issuerCik>\s*(\d+)", xml) or [None, "0"])[1]
    name = (re.search(r"<issuerName>\s*([^<]*)<", xml) or [None, ""])[1].strip()
    keep = ("insider", "owner_cik", "role", "code", "date", "shares", "price", "value", "owned_after", "ownership",
            "plan_10b5_1")
    return {"issuer_cik": int(cik), "symbol": _clean_symbol(sym), "issuer": name, "filed": filed, "url": filing_url(path),
            "accession": _accession(path), "rows": [{k: r.get(k) for k in keep} for r in rows]}


def _clean_symbol(s: Optional[str]) -> Optional[str]:
    """A plain listed-share ticker in Yahoo style (BRK-B), or None for blanks, 'NONE', multi-ticker strings and the like."""
    if not s:
        return None
    s = s.strip().upper().replace(".", "-").replace("/", "-")
    return s if re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", s) and s not in ("NONE", "NA", "N-A") else None


# ── One business day of filings ───────────────────────────────────────────────────────────────────────────────────────
def _day_file(d: date) -> Path:
    return DAYS_DIR / f"{d.isoformat()}.json"


def load_day(d: date) -> Optional[Dict[str, Any]]:
    try:
        v = json.loads(_day_file(d).read_text())
        return v if v.get("version") == DAY_VERSION else None
    except Exception:                                            # noqa: BLE001 — missing or unreadable: reprocess
        return None


def _save_day(d: date, data: Dict[str, Any]) -> None:
    DAYS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _day_file(d).with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(_day_file(d))


def process_day(d: date, workers: int = 2) -> Optional[Dict[str, Any]]:
    """Read one business day's Form 4s, 8-Ks and new 13Ds. Saved when (nearly) every filing was read; None when SEC
    hasn't published that day's index (a holiday is saved as an empty day)."""
    q = (d.month - 1) // 3 + 1
    idx = _sec_text(f"edgar/daily-index/{d.year}/QTR{q}/form.{d:%Y%m%d}.idx")
    if idx is None:
        if d < _last_complete_day() - timedelta(days=3):         # long past and still no index: a market holiday
            data = {"version": DAY_VERSION, "date": d.isoformat(), "holiday": True, "form4": [], "eightk": [], "d13": []}
            _save_day(d, data)
            return data
        return None
    rows = parse_daily_index(idx)

    def unique(forms):
        # the index lists a filing once per party (issuer and insider; subject company and filer), each under its own
        # folder: one accession number, several paths
        seen: Dict[str, Dict[str, str]] = {}
        for r in rows:
            if r["form"] in forms:
                seen.setdefault(_accession(r["path"]), r)
        return list(seen.values())

    f4, k8, d13 = unique({"4"}), unique({"8-K"}), unique({"SCHEDULE 13D", "SC 13D"})
    failed = [0]

    def form4(r):
        try:
            t = _sec_text(r["path"])
            return parse_form4_submission(t, r["path"], r["filed"]) if t else None
        except SecThrottled:
            raise
        except Exception as e:                                   # noqa: BLE001 — one bad filing never stops the day
            failed[0] += 1
            logger.debug("[events] form 4 %s: %s", r["path"], e)
            return None

    def header(r):
        try:
            t = _sec_text(r["path"], header_only=True)
            if not t:
                return None
            h = parse_header(t)
            return {"path": r["path"], "filed": r["filed"], "url": filing_url(r["path"]), "accession": _accession(r["path"]), **h}
        except SecThrottled:
            raise
        except Exception as e:                                   # noqa: BLE001
            failed[0] += 1
            logger.debug("[events] header %s: %s", r["path"], e)
            return None

    with ThreadPoolExecutor(workers) as ex:
        heads = list(ex.map(header, k8 + d13))
        trades = [x for x in ex.map(form4, f4) if x]
        with _lock:
            _status["filings_read"] = _status.get("filings_read", 0) + len(k8) + len(d13) + len(f4)
    eightk = [{"cik": (h["parties"].get("FILER") or {}).get("cik"), "name": (h["parties"].get("FILER") or {}).get("name"),
               "filed": h["filed"], "accepted": h.get("accepted"), "items": h["items"], "url": h["url"],
               "accession": h["accession"]}
              for h in heads[:len(k8)] if h]
    stakes = []
    for h in heads[len(k8):]:
        if not h:
            continue
        subj, by = h["parties"].get("SUBJECT COMPANY") or {}, h["parties"].get("FILED BY") or {}
        stakes.append({"cik": subj.get("cik"), "name": subj.get("name"), "filer": by.get("name"), "filer_cik": by.get("cik"),
                       "filed": h["filed"], "accepted": h.get("accepted"), "url": h["url"], "accession": h["accession"]})
    total = len(f4) + len(k8) + len(d13)
    data = {"version": DAY_VERSION, "date": d.isoformat(), "form4": trades, "eightk": eightk, "d13": stakes,
            "counts": {"form4": len(f4), "eightk": len(k8), "d13": len(d13), "failed": failed[0]},
            "processed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if total and failed[0] / total > MAX_FAILED_SHARE:
        logger.warning("[events] %s: %d of %d filings failed — not saved, retried next run", d, failed[0], total)
        return data
    _save_day(d, data)
    return data


def _last_complete_day(now: Optional[datetime] = None) -> date:
    """The latest business day whose daily index SEC has surely published (it appears late that evening, New York)."""
    now = (now or datetime.now(timezone.utc)).astimezone(NY)
    d = now.date() if now.hour >= 23 else now.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def window_days(today: Optional[date] = None) -> List[date]:
    """Business days in the look-back window, newest first."""
    end = today or _last_complete_day()
    out, d = [], end
    while d > end - timedelta(days=WINDOW_DAYS):
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


# ── Feeds ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _universe() -> Tuple[Dict[int, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """({CIK: fundamental-table row}, {symbol: row}) — sector, size and factor profile for enrichment."""
    try:
        from api.marketdata import fundamental_screen as fs
        rows = (fs.load_table() or {}).get("rows", [])
    except Exception:                                            # noqa: BLE001 — feeds work without it
        rows = []
    return {r["cik"]: r for r in rows if r.get("cik")}, {r["symbol"]: r for r in rows}


def _cik_tickers() -> Dict[int, str]:
    """CIK → its first-listed ticker in SEC's file (the main share class)."""
    try:
        from api.providers import sec_edgar as se
        out: Dict[int, str] = {}
        for t, v in se.ticker_map().items():
            s = _clean_symbol(t)
            if s:
                out.setdefault(v["cik"], s)
        return out
    except Exception:                                            # noqa: BLE001
        return {}


PROFILE = ("factor_value", "factor_quality", "factor_growth", "factor_momentum", "factor_low_vol")


def _company(cik: Optional[int], symbol: Optional[str], name: Optional[str], by_cik, by_sym, tickers) -> Dict[str, Any]:
    row = (by_cik.get(cik) if cik else None) or (by_sym.get(symbol) if symbol else None)
    sym = symbol or (row or {}).get("symbol") or (tickers.get(cik) if cik else None)
    out = {"symbol": sym, "cik": cik, "name": (row or {}).get("name") or name}
    if row:
        out.update(sector=row.get("sector"), market_cap=row.get("market_cap"),
                   profile={k: row.get(k) for k in PROFILE})
    return out


def insider_clusters(days: List[Dict[str, Any]], by_cik, by_sym, tickers) -> List[Dict[str, Any]]:
    """Companies whose officers or directors bought in the open market in the window: two or more buyers (a cluster),
    or one buying at least LARGE_SINGLE_BUY. 10% holders' purchases are shown but don't count towards a cluster."""
    by: Dict[int, Dict[str, Any]] = {}
    for d in days:
        for f in d.get("form4", []):
            g = by.setdefault(f["issuer_cik"], {"cik": f["issuer_cik"], "symbol": f.get("symbol"), "issuer": f.get("issuer"),
                                                "buys": [], "sales": 0.0, "filings": set(), "seen": set()})
            g["symbol"] = g["symbol"] or f.get("symbol")
            for r in f["rows"]:
                # a group of related owners (a fund and its manager, a director and their trust) reports one trade on
                # several Form 4s: count each trade once
                key = (r["code"], r.get("date"), r.get("shares"), r.get("price"))
                if key in g["seen"]:
                    continue
                g["seen"].add(key)
                if r["code"] == "S":
                    g["sales"] += r.get("value") or 0.0
                elif (r.get("value") or 0) > 0:
                    g["buys"].append({**r, "filed": f["filed"], "url": f["url"]})
                    g["filings"].add(f["accession"])
    out = []
    for g in by.values():
        if not g["buys"]:
            continue
        buyers: Dict[str, Dict[str, Any]] = {}
        for r in g["buys"]:
            k = r.get("owner_cik") or r["insider"]
            b = buyers.setdefault(k, {"name": r["insider"], "role": r["role"], "value": 0.0, "shares": 0.0,
                                      "first": r.get("date"), "last": r.get("date"), "owned_after": None, "url": r["url"]})
            b["value"] += r["value"]
            b["shares"] += r["shares"] or 0
            b["first"], b["last"] = min(b["first"] or "9", r.get("date") or "9"), max(b["last"] or "", r.get("date") or "")
            if r.get("owned_after") is not None:
                b["owned_after"] = r["owned_after"]
        for b in buyers.values():
            before = (b["owned_after"] or 0) - b["shares"]
            b["holding_increase"] = round(b["shares"] / before, 3) if before > 0 else None   # None: a first purchase
            b["ten_pct_only"] = b["role"] == "10% owner"
            b["value"] = round(b["value"])
        insiders = [b for b in buyers.values() if not b["ten_pct_only"]]
        total = sum(b["value"] for b in insiders)
        kind = ("cluster" if len(insiders) >= 2 else
                "large" if insiders and max(b["value"] for b in insiders) >= LARGE_SINGLE_BUY else None)
        if not kind:
            continue
        co = _company(g["cik"], _clean_symbol(g["symbol"]), g["issuer"], by_cik, by_sym, tickers)
        senior = [b for b in insiders if re.search(r"\b(CEO|Chief Executive|CFO|Chief Financial|President|Chair)", b["role"], re.I)]
        mc = co.get("market_cap")
        out.append({**co, "kind": kind, "buyers": len(insiders), "ten_pct_buyers": len(buyers) - len(insiders),
                    "value": round(total), "value_to_market_cap": round(total / mc, 6) if mc else None,
                    "senior_buyer": bool(senior), "first_date": min(b["first"] for b in insiders),
                    "last_date": max(b["last"] for b in insiders), "sales_same_window": round(g["sales"]),
                    "last_filed": max(r["filed"] for r in g["buys"]),
                    "detail": sorted(buyers.values(), key=lambda b: -b["value"]),
                    "id": f"ins:{g['cik']}:{len(insiders)}"})
    out.sort(key=lambda x: (x["kind"] != "cluster", -x["buyers"], -x["value"]))
    return out


def activist_stakes(days, by_cik, by_sym, tickers) -> List[Dict[str, Any]]:
    out, seen = [], set()
    for d in days:
        for s in d.get("d13", []):
            if not s.get("cik") or s["accession"] in seen:
                continue
            seen.add(s["accession"])
            co = _company(s["cik"], None, s.get("name"), by_cik, by_sym, tickers)
            out.append({**co, "filer": s.get("filer"), "filed": s["filed"], "accepted": s.get("accepted"), "url": s["url"],
                        "id": f"13d:{s['accession']}"})
    out.sort(key=lambda x: (x["filed"], x.get("accepted") or ""), reverse=True)
    return out


def red_flags(days, by_cik, by_sym, tickers) -> List[Dict[str, Any]]:
    order = list(RED_FLAGS)
    out = []
    for d in days:
        for e in d.get("eightk", []):
            flags = [c for c in e.get("items", []) if c in RED_FLAGS]
            if not flags or not e.get("cik"):
                continue
            flags.sort(key=order.index)
            co = _company(e["cik"], None, e.get("name"), by_cik, by_sym, tickers)
            out.append({**co, "items": flags, "labels": [RED_FLAGS[c] for c in flags], "severity": order.index(flags[0]),
                        "filed": e["filed"], "accepted": e.get("accepted"), "url": e["url"], "id": f"8k:{e['accession']}"})
    out.sort(key=lambda x: (x["filed"], -x["severity"]), reverse=True)
    return out


def _reaction_index(sessions: List[date], accepted: Optional[str], filed: str) -> Optional[int]:
    """Index of the first session whose prices could reflect a release: the same day if it was filed before the 4 pm
    New York close, else the next session."""
    if accepted:
        ts = datetime.fromisoformat(accepted).astimezone(NY)
        day, after_close = ts.date(), ts.hour >= 16
    else:
        day, after_close = date.fromisoformat(filed), True        # no timestamp: assume after the close (conservative)
    for i, s in enumerate(sessions):
        if s > day or (s == day and not after_close):
            return i
    return None


def earnings_moves(days, by_cik, by_sym, tickers, prices=None) -> Dict[str, Any]:
    """Every earnings release (8-K item 2.02) whose reaction day is in the last EARNINGS_SESSIONS sessions: the 3-day
    return around it (close before → close after the reaction day) minus SPY's, and the excess drift since."""
    import numpy as np
    rel: Dict[int, Dict[str, Any]] = {}
    for d in days:
        for e in d.get("eightk", []):
            if "2.02" in e.get("items", []) and e.get("cik"):
                cur = rel.get(e["cik"])
                if cur is None or (e.get("accepted") or e["filed"]) > (cur.get("accepted") or cur["filed"]):
                    rel[e["cik"]] = e
    events = []
    for cik, e in rel.items():
        co = _company(cik, None, e.get("name"), by_cik, by_sym, tickers)
        if co.get("symbol"):
            events.append((co, e))
    if prices is None:
        from api.providers import massive
        syms = sorted({co["symbol"] for co, _ in events} | {"SPY"})
        prices = (massive.panel(syms, days=90, field="c"), massive.panel(syms, days=90, field="v"))
    closes, vols = prices
    if closes is None or closes.empty or "SPY" not in closes.columns:
        return {"up": [], "down": [], "count": 0, "price_date": None}
    sessions = [ts.date() for ts in closes.index]
    spy = closes["SPY"].to_numpy(dtype=float)
    first_ok = len(sessions) - EARNINGS_SESSIONS
    rows = []
    for co, e in events:
        s = co["symbol"]
        if s not in closes.columns:
            continue
        i = _reaction_index(sessions, e.get("accepted"), e["filed"])
        if i is None or i < max(first_ok, 1):
            continue
        c = closes[s].to_numpy(dtype=float)
        v = vols[s].to_numpy(dtype=float) if s in vols.columns else np.full(len(c), np.nan)
        j = min(i + 1, len(c) - 1)                                # the day after the reaction (or the latest, if not yet)
        last = len(c) - 1
        if not all(math.isfinite(x) and x > 0 for x in (c[i - 1], c[j], c[last], spy[i - 1], spy[j], spy[last])):
            continue
        adv = np.nanmean((c * v)[max(0, i - 21):i - 1]) if i > 2 else float("nan")
        if c[last] < MIN_PRICE or not (adv >= MIN_ADV):
            continue
        base = np.nanmean(v[max(0, i - 51):i - 1]) if i > 2 else float("nan")
        ear = (c[j] / c[i - 1] - 1) - (spy[j] / spy[i - 1] - 1)
        drift = (c[last] / c[j] - 1) - (spy[last] / spy[j] - 1) if last > j else None
        rows.append({**co, "filed": e["filed"], "accepted": e.get("accepted"), "reaction_day": sessions[i].isoformat(),
                     "window_complete": j == i + 1, "excess_return_3d": round(float(ear), 4),
                     "drift_since": round(float(drift), 4) if drift is not None else None,
                     "volume_ratio": round(float(v[i] / base), 2) if base and math.isfinite(base) and base > 0 and math.isfinite(v[i]) else None,
                     "price": round(float(c[last]), 2), "url": e["url"], "id": f"ern:{e['accession']}"})
    rows.sort(key=lambda r: -r["excess_return_3d"])
    return {"up": [r for r in rows if r["excess_return_3d"] > 0][:30],
            "down": [r for r in reversed(rows) if r["excess_return_3d"] < 0][:30],
            "count": len(rows), "releases": len(rel), "price_date": sessions[-1].isoformat()}


def fund_adds(by_cik, by_sym, today: Optional[str] = None) -> Dict[str, Any]:
    """Names in the latest 13F of each concentrated fundamental fund that weren't among its holdings the quarter before.
    Only the 60 largest positions of each filing are kept, so for a fund with more holdings 'new' can also mean a
    position that grew into its top 60."""
    from api.quant import smartmoney as sm
    p = sm.CACHE / "panel.json"
    if not p.exists():
        return {"names": [], "funds": [], "note": "The 13F panel hasn't been built yet (Quant Lab › smart money)."}
    pn = json.loads(p.read_text())["filings"]
    today = today or date.today().isoformat()
    recent = (date.fromisoformat(today) - timedelta(days=120)).isoformat()
    names: Dict[str, Dict[str, Any]] = {}
    funds = []
    for cik, f in sm._latest(pn, today, ("fundamental",)).items():
        if f["filed"] < recent:
            continue
        prev = sm._prev(pn, f)
        if not prev:
            continue
        before = {r.get("ticker") or r.get("cusip") for r in prev["top"]}
        complete = prev["n_positions"] <= sm.TOP_N
        added = [r for r in f["top"] if r.get("ticker") and r["ticker"] not in before and r.get("cusip") not in before]
        funds.append({"name": sm.FUNDS[cik]["name"], "period": f["period"], "filed": f["filed"], "new": len(added)})
        for r in added:
            n = names.setdefault(r["ticker"], {"symbol": r["ticker"], "issuer": r["issuer"], "funds": []})
            n["funds"].append({"name": sm.FUNDS[cik]["name"], "weight": round(r["weight"], 4), "period": f["period"],
                               "filed": f["filed"], "certainly_new": complete})
    out = []
    for sym, n in names.items():
        row = by_sym.get(sym)
        co = _company(row.get("cik") if row else None, sym, n["issuer"], by_cik, by_sym, {})
        latest_period = max(x["period"] for x in n["funds"])
        out.append({**co, "funds": sorted(n["funds"], key=lambda x: -x["weight"]), "n_funds": len(n["funds"]),
                    "max_weight": max(x["weight"] for x in n["funds"]), "id": f"13f:{sym}:{latest_period}"})
    out.sort(key=lambda x: (-x["n_funds"], -x["max_weight"]))
    return {"names": out, "funds": sorted(funds, key=lambda x: x["name"]),
            "panel_built": json.loads(p.read_text()).get("built")}


def revisions(by_cik, by_sym) -> Dict[str, Any]:
    from api.marketdata import eps_revisions
    try:
        data = eps_revisions.stock_revisions()
    except Exception as e:                                       # noqa: BLE001 — Yahoo unavailable: the feed says so
        return {"up": [], "down": [], "error": str(e)}
    rows = []
    for st in data["stocks"]:
        if st.get("revision_pct") is None:
            continue
        sym = st["symbol"]
        row = by_sym.get(sym)
        co = _company(row.get("cik") if row else None, sym, st.get("name"), by_cik, by_sym, {})
        rows.append({**co, **{k: st.get(k) for k in ("revision_pct", "eps_next_fy", "eps_30d_ago", "analysts_up_30d",
                                                       "analysts_down_30d")}})
    rows.sort(key=lambda r: -r["revision_pct"])
    return {"up": [r for r in rows if r["revision_pct"] > 0][:30], "down": [r for r in reversed(rows) if r["revision_pct"] < 0][:30],
            "count": len(rows), "computed_at": data.get("computed_at")}


# ── Evidence ──────────────────────────────────────────────────────────────────────────────────────────────────────────
RESEARCH = {
    "insiders": "Published studies found insider purchases were followed by above-market returns, more so when several "
                "insiders buy together or the buyer doesn't trade on a routine schedule (Lakonishok & Lee 2001; Cohen, "
                "Malloy & Pomorski 2012). Sales say much less: most are for diversification, taxes or pre-set plans.",
    "activists": "Studies of 13D filings by activist hedge funds found shares rose about 7% around the filing and did not "
                 "give the gain back over the following year on average (Brav, Jiang, Partnoy & Thomas 2008). Many 13Ds "
                 "are not activism at all (a founder, a strategic holder, a lender) — read who filed.",
    "red_flags": "Restatements, auditor changes and delisting notices have been followed by large average price falls and "
                 "elevated fraud and failure rates (e.g. Palmrose, Richardson & Scholz 2004 on restatements). A flag is a "
                 "reason to read the filing, not a short signal on its own.",
    "earnings": "Post-earnings drift: prices kept moving in the direction of an earnings surprise for weeks (Bernard & "
                "Thomas 1989), and the share-price reaction around the release itself predicted that drift (Brandt, "
                "Kishore, Santa-Clara & Venkatachalam 2008). The effect has weakened in large caps since the 2000s.",
    "funds": "Managers' highest-conviction positions beat the rest of their portfolios (Cohen, Polk & Silli 2010), but 13F "
             "filings arrive up to 45 days after quarter end, and the position may already have changed.",
    "announcements": "Large price moves that come with company news tended to continue over the following month, while "
                     "moves without news tended to reverse (Chan 2003). The reaction shown is one window around the "
                     "announcement; the event types come from keyword rules and are a guide, not a reading of the document.",
    "revisions": "Stocks with rising consensus estimates outperformed those with falling ones in many samples (Chan, "
                 "Jegadeesh & Lakonishok 1996), partly because analysts revise gradually.",
}
PROOF_IDS = {"earnings": ["signal:sp500:earnings", "signal:sp1000:earnings"], "funds": ["sm_best_ideas", "sm_consensus"]}


def evidence() -> Dict[str, Any]:
    """Per feed: the platform's own test results where it has run one, and the published research."""
    tested: Dict[str, List[Dict[str, Any]]] = {}
    try:
        from api.quant import proof
        rows = {r["id"]: r for r in proof.scorecard().get("rows", [])}
    except Exception as e:                                       # noqa: BLE001
        logger.info("[events] proof scorecard unavailable: %s", e)
        rows = {}
    for feed, ids in PROOF_IDS.items():
        tested[feed] = [{"name": rows[i]["name"], "family": rows[i].get("family"), "verdict": rows[i]["verdict"],
                         "alpha": rows[i].get("alpha"), "t": rows[i].get("alpha_t"), "basis": rows[i].get("alpha_basis")}
                        for i in ids if i in rows]
    return {k: {"research": RESEARCH[k], "tested": tested.get(k, []),
                "tested_here": bool(tested.get(k))} for k in RESEARCH}


# ── Build ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def compute(today: Optional[date] = None, prices=None) -> Dict[str, Any]:
    """All feeds from the days on disk (no SEC requests)."""
    want = window_days(today)
    loaded = [(d, load_day(d)) for d in want]
    days = [x for _, x in loaded if x]
    missing = [d.isoformat() for d, x in loaded if not x]
    by_cik, by_sym = _universe()
    tickers = _cik_tickers()
    out = {"insiders": insider_clusters(days, by_cik, by_sym, tickers),
           "activists": activist_stakes(days, by_cik, by_sym, tickers),
           "red_flags": red_flags(days, by_cik, by_sym, tickers)}
    try:
        out["earnings"] = earnings_moves(days, by_cik, by_sym, tickers, prices)
    except Exception as e:                                       # noqa: BLE001
        logger.warning("[events] earnings moves failed: %s", e)
        out["earnings"] = {"up": [], "down": [], "error": str(e)}
    try:
        out["funds"] = fund_adds(by_cik, by_sym)
    except Exception as e:                                       # noqa: BLE001
        logger.warning("[events] fund adds failed: %s", e)
        out["funds"] = {"names": [], "error": str(e)}
    out["revisions"] = revisions(by_cik, by_sym)
    filed = sorted(x["date"] for x in days if not x.get("holiday"))
    return {"feeds": out, "evidence": evidence(),
            "coverage": {"window_days": WINDOW_DAYS, "business_days": len(want), "days_read": len(days),
                         "missing_days": missing, "first": filed[0] if filed else None, "last": filed[-1] if filed else None,
                         "form4_filings": sum((x.get("counts") or {}).get("form4", 0) for x in days),
                         "eightk_filings": sum((x.get("counts") or {}).get("eightk", 0) for x in days),
                         "d13_filings": sum((x.get("counts") or {}).get("d13", 0) for x in days)},
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": SOURCE,
            "method": ("SEC's daily form index lists every filing; each Form 4 is parsed for open-market purchases and "
                       "sales (codes P and S), each 8-K and Schedule 13D header for its items and parties. Companies are "
                       "matched to tickers by CIK.")}


def _event_ids(snap: Dict[str, Any]) -> Dict[str, Tuple[str, str]]:
    """{event id: (symbol, filing date)} for the feeds that raise alerts."""
    f = snap.get("feeds") or {}
    rows = (f.get("insiders") or []) + (f.get("activists") or []) + (f.get("red_flags") or []) + \
        ((f.get("earnings") or {}).get("up") or []) + ((f.get("earnings") or {}).get("down") or []) + \
        ((f.get("funds") or {}).get("names") or [])
    def when(r):
        return r.get("last_filed") or r.get("filed") or max((x.get("filed") or "" for x in r.get("funds") or []), default="")
    return {r["id"]: (r["symbol"], when(r)) for r in rows if r.get("id") and r.get("symbol")}


FEED_LABEL = {"ins": "insider buying", "13d": "new 13D stake", "8k": "8-K red flag", "ern": "earnings reaction",
              "13f": "new fund position"}


def alert_watchlists(prev: Optional[Dict[str, Any]], snap: Dict[str, Any]) -> int:
    """A 'watchlist event' alert for each user whose watchlist holds a stock with a new event since the last build: an
    event not in the previous build and filed after the last day that build had read (so days back-filled later never
    alert as news). The first build only sets the baseline."""
    if not prev:
        return 0
    from api.marketdata import usertools
    cutoff = (prev.get("coverage") or {}).get("last") or ""
    before = _event_ids(prev)
    new = {k: sym for k, (sym, filed) in _event_ids(snap).items() if k not in before and filed > cutoff}
    if not new:
        return 0
    usertools.init()
    sent = 0
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with usertools._conn() as c:
        owners: Dict[str, set] = {}
        for r in c.execute("SELECT owner, symbols FROM mkt_watchlists"):
            try:
                owners.setdefault(r["owner"], set()).update(s.upper() for s in json.loads(r["symbols"] or "[]"))
            except Exception:                                    # noqa: BLE001
                pass
        for owner, syms in owners.items():
            hits = sorted({(sym, FEED_LABEL[k.split(":")[0]]) for k, sym in new.items() if sym in syms})
            if not hits:
                continue
            text = "Event feeds: " + "; ".join(f"{s} — {lbl}" for s, lbl in hits[:8]) + \
                   (f" and {len(hits) - 8} more" if len(hits) > 8 else "")
            aid = c.execute("INSERT INTO mkt_alerts (owner, symbol, kind, value, note, active, created_at, triggered_at, "
                            "triggered_text, seen) VALUES (?,?,?,?,?,0,?,?,?,0)",
                            (owner, "events", "watchlist_event", 0.0, "", now, now, text)).lastrowid
            usertools._outbox(c, {"id": aid, "owner": owner, "note": ""}, text)
            sent += 1
    return sent


def build(today: Optional[date] = None, max_days: Optional[int] = None) -> Dict[str, Any]:
    """Read every business day in the window not yet on disk (newest first), then recompute and save the feeds."""
    with _lock:
        _status.update(state="running", started=time.time(), filings_read=0, days_done=0, error=None)
    _abort.clear()
    try:
        todo = [d for d in window_days(today) if load_day(d) is None][:max_days]
        with _lock:
            _status["days_todo"] = len(todo)
        prev = load_snapshot()
        for n, d in enumerate(todo, 1):
            try:
                process_day(d)
            except SecThrottled as e:
                # stop at once (SEC blocks an address that keeps going), keep every finished day, resume next run
                logger.warning("[events] %s — stopping after %d of %d days", e, n - 1, len(todo))
                snap = compute(today)
                _save_snapshot(snap)
                with _lock:
                    _status.update(state="error", finished=time.time(),
                                   error=f"SEC is limiting requests; {n - 1} of {len(todo)} days read. The rest are read at the next run.")
                return snap
            with _lock:
                _status["days_done"] += 1
            if n % 5 == 0 and n < len(todo):                     # a long back-fill shows results as it goes
                _save_snapshot(compute(today))
        snap = compute(today)
        _save_snapshot(snap)
        try:
            n = alert_watchlists(prev, snap)
            if n:
                logger.info("[events] watchlist alerts for %d users", n)
        except Exception as e:                                   # noqa: BLE001 — alerts never fail the build
            logger.warning("[events] watchlist alerts failed: %s", e)
        with _lock:
            _status.update(state="ready", finished=time.time())
        return snap
    except Exception as e:
        with _lock:
            _status.update(state="error", error=f"{type(e).__name__}: {e}", finished=time.time())
        raise


def _save_snapshot(snap: Dict[str, Any]) -> None:
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOT.with_suffix(".tmp")
    tmp.write_text(json.dumps(snap, default=str))
    tmp.replace(SNAPSHOT)
    _memo.update(key=None, value=None)


def start_build() -> bool:
    """Build in a background thread; False if one is already running."""
    with _lock:
        if _status.get("state") == "running":
            return False
        _status["state"] = "running"

    def run():
        try:
            build()
        except Exception as e:                                   # noqa: BLE001
            logger.warning("[events] build failed: %s", e)
    threading.Thread(target=run, name="event-feeds", daemon=True).start()
    return True


def status() -> Dict[str, Any]:
    with _lock:
        s = dict(_status)
    try:
        s["snapshot_at"] = datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
    except OSError:
        s["snapshot_at"] = None
    return s


def load_snapshot() -> Optional[Dict[str, Any]]:
    try:
        m = SNAPSHOT.stat().st_mtime
    except OSError:
        return None
    if _memo["key"] != m:
        _memo.update(key=m, value=json.loads(SNAPSHOT.read_text()))
    return _memo["value"]


def feeds() -> Dict[str, Any]:
    """The latest feeds with the build status (never blocks on SEC)."""
    snap = load_snapshot()
    if snap is None:
        return {"available": False, "status": status(), "source": SOURCE,
                "reason": "The event feeds haven't been built yet — the first build reads 30 days of SEC filings "
                          "(about an hour at SEC's request limit)."}
    # a feed added since the snapshot was built still shows its published research
    ev = {k: {"research": RESEARCH[k], "tested": [], "tested_here": False} for k in RESEARCH} | (snap.get("evidence") or {})
    return {"available": True, **snap, "evidence": ev, "status": status()}
