"""
Treasury bond search and relative value (BRV): every marketable Treasury, where it sits against a fitted curve, how
that has moved, and what it earns over three months from carry and roll-down.

Data, all free and keyless:
  * prices — TreasuryDirect FedInvest end-of-day prices (the YAS screen's source); past days never change, so each
    day is cached on disk once fetched;
  * terms and issue dates — TreasuryDirect's auction results (`TA_WS/securities/auctioned`), which also say which
    issue is on the run;
  * size — the Monthly Statement of the Public Debt by CUSIP (fiscaldata.treasury.gov), as of the last month end.

Method:
  * The nominal curve is a Nelson–Siegel–Svensson fit to off-the-run notes and bonds with at least one year left.
    On-the-run issues trade rich for their liquidity, and bills are a separate market, so neither is in the fit. One
    robust pass drops points more than 4 median absolute deviations from the first fit, then refits. TIPS get their
    own real-yield fit.
  * Rich/cheap = the bond's yield − the fitted yield at its maturity, in basis points. Positive is cheap (it yields
    more than the curve).
  * The z-score compares today's rich/cheap with the same bond's over the previous 20 business days (at least 10
    needed).
  * Three-month carry + roll-down, in % of price: (yield − funding) × 0.25 + modified duration × roll-down, where
    roll-down is the fitted curve's fall in yield as the bond ages three months. Funding is the 3-month bill yield
    (repo rates are not free at the security level). Breakeven = that return ÷ duration, i.e. the rise in yield
    that would wipe it out.

These are end-of-day indicative prices, not executable quotes, and a fitted curve is a model: a bond can stay
cheap for reasons the curve does not see (deliverability into futures, specialness in repo, tax effects).
"""
from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from api.marketdata.core import Upstream, _cached

logger = logging.getLogger(__name__)
STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "bondrv"
FIT_VERSION = "nss1"
HISTORY_DAYS = 20
NOMINAL_TERMS = (2, 3, 5, 7, 10, 20, 30)
TIPS_TERMS = (5, 10, 30)
UA = {"User-Agent": "Mozilla/5.0 (macro research terminal)"}


# ── curve ────────────────────────────────────────────────────────────────────

def nss(t, b0, b1, b2, b3, l1, l2):
    """Nelson–Siegel–Svensson yield at maturity t (years)."""
    t = np.maximum(np.asarray(t, dtype=float), 1e-6)
    x1, x2 = t / l1, t / l2
    f1 = (1 - np.exp(-x1)) / x1
    return b0 + b1 * f1 + b2 * (f1 - np.exp(-x1)) + b3 * ((1 - np.exp(-x2)) / x2 - np.exp(-x2))


def fit_nss(t: List[float], y: List[float]) -> Optional[Dict[str, Any]]:
    """Least-squares NSS fit (yields in decimals) with one robust pass. None when there are too few points."""
    from scipy.optimize import least_squares
    t, y = np.asarray(t, float), np.asarray(y, float)
    if len(t) < 8:
        return None

    def solve(tt, yy):
        best = None
        for l1, l2 in ((1.0, 5.0), (2.0, 10.0), (0.5, 3.0), (3.0, 15.0)):
            x0 = [yy[-1], yy[0] - yy[-1], 0.0, 0.0, l1, l2]
            try:
                r = least_squares(lambda p: nss(tt, *p) - yy, x0,
                                  bounds=([-0.05, -0.2, -0.3, -0.3, 0.1, 0.5], [0.2, 0.2, 0.3, 0.3, 10.0, 40.0]))
            except Exception:                                            # noqa: BLE001 — try the next start
                continue
            if best is None or r.cost < best.cost:
                best = r
        return best
    r = solve(t, y)
    if r is None:
        return None
    res = y - nss(t, *r.x)
    mad = float(np.median(np.abs(res - np.median(res)))) or 1e-6
    keep = np.abs(res - np.median(res)) <= 4 * 1.4826 * mad
    dropped = int((~keep).sum())
    if dropped and keep.sum() >= 8:
        r2 = solve(t[keep], y[keep])
        if r2 is not None:
            r = r2
    res_kept = (y - nss(t, *r.x))[keep]
    return {"params": [float(v) for v in r.x], "n": int(keep.sum()), "dropped": dropped,
            "rmse_bp": round(float(np.sqrt(np.mean(res_kept ** 2))) * 1e4, 2),
            "range": [round(float(t.min()), 2), round(float(t.max()), 2)]}


def fitted(fit: Optional[Dict[str, Any]], t: float) -> Optional[float]:
    return float(nss(t, *fit["params"])) if fit else None


# ── reference data ───────────────────────────────────────────────────────────

def _term_years(issue: date, maturity: date) -> int:
    return int(round((maturity - issue).days / 365.25))


def auctions(fetch: Callable[[str], Any] = None) -> Dict[str, Dict[str, Any]]:
    """CUSIP → original term, latest issue date and whether it was a reopening, from ~3 years of auctions."""
    import requests
    fetch = fetch or (lambda u: requests.get(u, headers=UA, timeout=60).json())
    out: Dict[str, Dict[str, Any]] = {}
    for kind in ("Note", "Bond", "TIPS"):
        for a in fetch(f"https://www.treasurydirect.gov/TA_WS/securities/auctioned?format=json&type={kind}&days=1100") or []:
            term = re.match(r"(\d+)-Year", a.get("originalSecurityTerm") or a.get("securityTerm") or "")
            issue = (a.get("issueDate") or "")[:10]
            if not term or not issue or not a.get("cusip"):
                continue
            rec = out.setdefault(a["cusip"], {"term": int(term.group(1)), "first_issue": issue, "last_issue": issue})
            rec["first_issue"] = min(rec["first_issue"], issue)      # a reopening's own date is later than the original
            rec["last_issue"] = max(rec["last_issue"], issue)
    return out


def debt_outstanding(fetch: Callable[[str, dict], Any] = None) -> Tuple[Optional[str], Dict[str, Dict[str, Any]]]:
    """(record date, CUSIP → original issue date and $bn outstanding) from the latest Monthly Statement of the Public
    Debt."""
    import requests
    base = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/debt/mspd/mspd_table_3_market"
    fetch = fetch or (lambda u, p: requests.get(u, params=p, timeout=60).json())
    head = fetch(base, {"sort": "-record_date", "page[size]": 1}).get("data") or []
    if not head:
        return None, {}
    rd = head[0]["record_date"]
    out: Dict[str, Dict[str, Any]] = {}
    for x in fetch(base, {"filter": f"record_date:eq:{rd}", "page[size]": 10000}).get("data") or []:
        cusip = x.get("security_class2_desc")
        if not cusip or len(cusip) != 9:
            continue
        rec = out.setdefault(cusip, {"first_issue": x["issue_date"], "outstanding_bn": None})
        rec["first_issue"] = min(rec["first_issue"], x["issue_date"])
        try:
            if x.get("outstanding_amt") not in (None, "null"):
                rec["outstanding_bn"] = round(float(x["outstanding_amt"]) / 1000, 2)       # $ millions → $ bn
        except ValueError:
            pass
    return rd, out


# ── prices by day, cached ────────────────────────────────────────────────────

def _day_rows(day: date, fetch_rows: Callable[[date], List[List[str]]]) -> List[List[str]]:
    """FedInvest rows for one past day; stored on disk once fetched (an end-of-day price list never changes)."""
    STORE.mkdir(parents=True, exist_ok=True)
    path = STORE / f"fedinvest_{day.isoformat()}.json"
    if path.exists():
        return json.loads(path.read_text())
    rows = fetch_rows(day)
    if rows and day < date.today():
        path.write_text(json.dumps(rows))
    return rows


def _business_days_back(start: date, n: int) -> List[date]:
    out, d = [], start
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return out


def _fit_day(secs: List[Dict[str, Any]], otr: set) -> Tuple[Optional[Dict], Optional[Dict]]:
    nom = [s for s in secs if s["type"] in ("Note", "Bond") and s.get("ytm") is not None and s["years"] >= 1
           and s["cusip"] not in otr]
    real = [s for s in secs if s["type"] == "Tips" and s.get("ytm") is not None and s["years"] >= 1]
    fn = fit_nss([s["years"] for s in nom], [s["ytm"] for s in nom]) if nom else None
    fr = fit_nss([s["years"] for s in real], [s["ytm"] for s in real]) if real else None
    return fn, fr


def _residuals(secs: List[Dict[str, Any]], fn, fr) -> Dict[str, float]:
    out = {}
    for s in secs:
        fit = fn if s["type"] in ("Note", "Bond") else fr if s["type"] == "Tips" else None
        if fit and s.get("ytm") is not None and s["years"] >= 1:
            out[s["cusip"]] = round((s["ytm"] - fitted(fit, s["years"])) * 1e4, 2)
    return out


def _history_residuals(day: date, fetch_rows, otr: set) -> Optional[Dict[str, float]]:
    """Rich/cheap for every bond on a past day (cached per day and fit version)."""
    from api.marketdata.fixed_income import price_rows
    path = STORE / f"resid_{FIT_VERSION}_{day.isoformat()}.json"
    if path.exists():
        return json.loads(path.read_text())
    try:
        rows = _day_rows(day, fetch_rows)
    except Exception as e:                                               # noqa: BLE001 — a missing day is skipped
        logger.info("[bondrv] %s: %s", day, e)
        return None
    if not rows:
        return None
    _, secs = price_rows(rows, day)
    fn, fr = _fit_day(secs, otr)
    res = _residuals(secs, fn, fr)
    STORE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(res))
    return res


# ── build ────────────────────────────────────────────────────────────────────

def build(fetch_rows: Callable[[date], List[List[str]]] = None, ref: Optional[Tuple] = None,
          today: Optional[date] = None) -> Dict[str, Any]:
    from api.marketdata.fixed_income import _fedinvest, price_rows
    fetch_rows = fetch_rows or _fedinvest
    today = today or date.today()

    # latest priced day
    rows, day = [], today
    for _ in range(8):
        day -= timedelta(days=1)
        if day.weekday() >= 5:
            continue
        try:
            rows = _day_rows(day, fetch_rows)
        except Exception as e:                                           # noqa: BLE001
            logger.info("[bondrv] %s: %s", day, e)
            rows = []
        if rows:
            break
    if not rows:
        raise Upstream("TreasuryDirect end-of-day prices are unavailable right now.")
    settle, secs = price_rows(rows, day)

    # reference data (optional: the screen still works without it, minus on-the-run flags and sizes)
    reasons: List[str] = []
    if ref is None:
        try:
            auc = auctions()
        except Exception as e:                                           # noqa: BLE001
            auc = {}
            reasons.append(f"auction results unavailable: {e}")
        try:
            mspd_date, mspd = debt_outstanding()
        except Exception as e:                                           # noqa: BLE001
            mspd_date, mspd = None, {}
            reasons.append(f"debt statement unavailable: {e}")
    else:
        auc, mspd_date, mspd = ref

    for s in secs:
        a, m = auc.get(s["cusip"]), mspd.get(s["cusip"])
        firsts = [x for x in ((a or {}).get("first_issue"), (m or {}).get("first_issue")) if x]
        first = min(firsts) if firsts else None
        if a:
            s["term"] = a["term"]
        elif first:
            s["term"] = _term_years(date.fromisoformat(first), date.fromisoformat(s["maturity"]))
        s["issue_date"] = first
        s["outstanding_bn"] = (m or {}).get("outstanding_bn")
        s["age_years"] = round((settle - date.fromisoformat(first)).days / 365.25, 2) if first else None
        s["seasoned"] = bool(s.get("term") and s["term"] >= 20 and s["years"] < s["term"] - 10)
    # on the run: the newest original issue per standard term, issued by the price date
    otr: set = set()
    for kind, terms in (("nominal", NOMINAL_TERMS), ("Tips", TIPS_TERMS)):
        for term in terms:
            cands = [s for s in secs if s.get("term") == term and s.get("issue_date") and s["issue_date"] <= day.isoformat()
                     and ((s["type"] == "Tips") == (kind == "Tips")) and s["type"] in ("Note", "Bond", "Tips")]
            if cands:
                otr.add(max(cands, key=lambda s: s["issue_date"])["cusip"])
    for s in secs:
        s["on_the_run"] = s["cusip"] in otr

    fn, fr = _fit_day(secs, otr)
    if fn is None:
        raise Upstream("Too few priced notes and bonds to fit a curve.")
    today_res = _residuals(secs, fn, fr)

    # history of rich/cheap, previous business days (cached per day)
    past = _business_days_back(day, HISTORY_DAYS)
    with ThreadPoolExecutor(max_workers=3) as pool:
        hist = [h for h in pool.map(lambda d: _history_residuals(d, fetch_rows, otr), past) if h]

    bills = sorted((s for s in secs if s["type"] == "Bill" and s.get("ytm") is not None), key=lambda s: abs(s["years"] - 0.25))
    funding = bills[0]["ytm"] if bills else None
    for s in secs:
        fit = fn if s["type"] in ("Note", "Bond") else fr if s["type"] == "Tips" else None
        r = today_res.get(s["cusip"])
        s["fitted"] = fitted(fit, s["years"]) if r is not None else None
        s["rich_cheap_bp"] = r
        past_r = [h[s["cusip"]] for h in hist if s["cusip"] in h]
        if r is not None and len(past_r) >= 10:
            mu, sd = float(np.mean(past_r)), float(np.std(past_r, ddof=1))
            s["z"] = round((r - mu) / sd, 2) if sd > 0.05 else None
            s["change_5d_bp"] = round(r - past_r[min(4, len(past_r) - 1)], 2)
            s["history_n"] = len(past_r)
        else:
            s["z"], s["change_5d_bp"], s["history_n"] = None, None, len(past_r)
        # three-month carry and roll-down (nominal coupons only: TIPS carry needs the inflation accrual)
        if s["type"] in ("Note", "Bond") and fit and s["years"] > 1.25 and funding is not None and s.get("modified"):
            roll_bp = (fitted(fit, s["years"]) - fitted(fit, s["years"] - 0.25)) * 1e4
            carry_pct = (s["ytm"] - funding) * 0.25 * 100
            total = carry_pct + s["modified"] * roll_bp / 100
            s.update({"rolldown_bp": round(roll_bp, 2), "carry_3m_pct": round(carry_pct, 3),
                      "carry_roll_3m_pct": round(total, 3), "breakeven_bp": round(total / s["modified"] * 100, 1)})
    secs.sort(key=lambda s: s["maturity"])
    grid = [round(x, 2) for x in np.arange(0.5, 30.01, 0.25)]
    return {
        "price_date": day.isoformat(), "settle": settle.isoformat(), "securities": secs,
        "fits": {"nominal": fn, "real": fr},
        "curve": {"nominal": [{"years": g, "ytm": fitted(fn, g)} for g in grid if fn and fn["range"][0] <= g <= fn["range"][1]],
                  "real": [{"years": g, "ytm": fitted(fr, g)} for g in grid if fr and fr["range"][0] <= g <= fr["range"][1]]},
        "on_the_run": sorted(otr), "funding": {"rate": funding, "basis": "3-month bill, bond-equivalent yield"},
        "history_days": len(hist), "debt_statement_date": mspd_date, "reasons": reasons,
        "method": "Nominal curve: Nelson–Siegel–Svensson fit to off-the-run notes and bonds with 1+ year left (on-the-run "
                  "issues and bills excluded; one robust pass drops points beyond 4 MADs). TIPS: a separate real-yield fit. "
                  "Rich/cheap = yield − fitted yield, bp (positive = cheap). z = today's rich/cheap against the same bond's "
                  "previous 20 business days (10+ needed). 3-month carry + roll-down = (yield − 3-month bill) × ¼ + "
                  "modified duration × roll-down down the fitted curve; breakeven = that ÷ duration.",
        "caveats": "End-of-day indicative prices, not executable quotes. A fitted curve is a model: a bond can stay rich "
                   "or cheap for reasons it does not see (futures deliverability, repo specialness, tax). Bills and "
                   "floating-rate notes are listed but not scored. Seasoned bonds (an original 20- or 30-year term) "
                   "can price apart from notes of the same maturity in this source — e.g. old 30-year bonds now in "
                   "the 9–15 year sector — so check one against a market quote before acting on it.",
        "source": "TreasuryDirect FedInvest prices and auction results; Monthly Statement of the Public Debt "
                  "(fiscaldata.treasury.gov)",
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def bond_rv() -> Dict[str, Any]:
    return _cached("bondrv:v2", 6 * 3600, build)
