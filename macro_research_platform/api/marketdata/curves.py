"""
GC — government bond yield curves from each issuer's official daily data (free, no keys):

  US  US Treasury par yield curve (1 month – 30 years)
  DE  Deutsche Bundesbank zero-coupon curve for Bunds (1 – 30 years)
  EA  ECB euro-area AAA government curve (1 – 30 years)
  GB  Bank of England nominal zero-coupon gilt curve (5, 10, 20 years)
  JP  Ministry of Finance JGB curve (1 – 40 years)
  CA  Bank of Canada benchmark bonds (2, 3, 5, 7, 10 years, long)
  AU  Reserve Bank of Australia government bonds (2, 3, 5, 10 years)

Each curve comes with its value one week and one month earlier, so the screen can show how the
curve has moved. Daily data, a day or two behind the market; tenors in years.
"""
from __future__ import annotations

import csv
import io
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Optional, Tuple

from api.marketdata.core import Upstream, _cached

logger = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (MacroTerminal research)"}
Hist = Dict[str, Dict[float, float]]          # date → {tenor: yield}


def _get(url: str, timeout: float = 30, **kw):
    import requests
    r = requests.get(url, headers=UA, timeout=timeout, **kw)
    r.raise_for_status()
    return r


TREASURY_ARCHIVE = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                    "daily-treasury-rate-archives/par-yield-curve-rates-{year}.csv")
TREASURY_LEGACY = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                   "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")


def treasury_par_curve_csv(year: int) -> str:
    """One year of Treasury's daily par yield curve as CSV (Date, "1 Mo" … "30 Yr").

    Treasury rebuilt its rates pages in late 2026: the old `daily-treasury-rates.csv/{year}/all?…` export answers 404
    (every refresh logged it on 1–2 Dec 2026) and the data now comes as yearly archive files. The archive is tried
    first, then the old address, in case either moves again."""
    last: Exception | None = None
    for url in (TREASURY_ARCHIVE, TREASURY_LEGACY):
        try:
            txt = _get(url.format(year=year)).text
            if txt.lstrip().startswith("Date"):
                return txt
            last = ValueError(f"not a Treasury CSV: {url.format(year=year)}")
        except Exception as e:                                         # noqa: BLE001 — try the next address
            last = e
    raise last or ValueError("Treasury par curve unavailable")


def _us() -> Hist:
    out: Hist = {}
    cols = {"1 Mo": 1 / 12, "2 Mo": 2 / 12, "3 Mo": 0.25, "4 Mo": 4 / 12, "6 Mo": 0.5, "1 Yr": 1, "2 Yr": 2, "3 Yr": 3, "5 Yr": 5,
            "7 Yr": 7, "10 Yr": 10, "20 Yr": 20, "30 Yr": 30}
    y = date.today().year
    for yr in (y, y - 1) if date.today().month <= 2 else (y,):
        txt = treasury_par_curve_csv(yr)
        for row in csv.DictReader(io.StringIO(txt)):
            d = datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
            out[d] = {t: float(row[c]) for c, t in cols.items() if row.get(c) not in (None, "", "N/A")}
    return out


def _bundesbank() -> Hist:
    out: Hist = {}
    def one(t: int):
        key = f"D.I.ZST.ZI.EUR.S1311.B.A604.R{t:02d}XX.R.A.A._Z._Z.A"
        txt = _get(f"https://api.statistiken.bundesbank.de/rest/data/BBSIS/{key}", params={"lastNObservations": 40, "format": "csv"}).text
        rows = []
        for line in txt.splitlines():
            p = line.split(";")
            if len(p) >= 2 and len(p[0]) == 10 and p[0][4] == "-" and p[1] not in ("", "."):
                rows.append((p[0], float(p[1].replace(",", "."))))
        return t, rows
    with ThreadPoolExecutor(6) as ex:
        for t, rows in ex.map(one, (1, 2, 3, 5, 7, 10, 15, 20, 30)):
            for d, v in rows:
                out.setdefault(d, {})[float(t)] = v
    return out


def _ecb() -> Hist:
    # One request for every tenor (SDMX "+" key): the ECB API answers 503 to a burst of parallel requests and
    # often takes 20-30 s per call.
    tenors = ("3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y")
    key = "+".join(f"SR_{t}" for t in tenors)
    txt = _get(f"https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.{key}",
               params={"lastNObservations": 40, "format": "csvdata"}, timeout=90).text
    out: Hist = {}
    for r in csv.DictReader(io.StringIO(txt)):
        t, v = (r.get("DATA_TYPE_FM") or "")[3:], r.get("OBS_VALUE")
        if t in tenors and v:
            tenor = int(t[:-1]) / (12 if t.endswith("M") else 1)
            out.setdefault(r["TIME_PERIOD"], {})[tenor] = float(v)
    return out


def _boe() -> Hist:
    start = (date.today() - timedelta(days=50)).strftime("%d/%b/%Y")
    txt = _get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp",
               params={"csv.x": "yes", "Datefrom": start, "Dateto": "now", "SeriesCodes": "IUDSNZC,IUDMNZC,IUDLNZC",
                       "CSVF": "TN", "UsingCodes": "Y", "VPD": "Y", "VFD": "N"}).text
    out: Hist = {}
    for row in csv.reader(io.StringIO(txt)):
        try:
            d = datetime.strptime(row[0], "%d %b %Y").date().isoformat()
        except (ValueError, IndexError):
            continue
        out[d] = {t: float(v) for t, v in zip((5.0, 10.0, 20.0), row[1:4]) if v not in ("", None)}
    return out


def _mof() -> Hist:
    out: Hist = {}
    for url in ("https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv",
                "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv"):
        try:
            raw = _get(url).content.decode("shift_jis", "replace")
        except Exception:
            continue
        lines = raw.splitlines()
        hdr = next((l.split(",") for l in lines if l.startswith("Date,")), None)
        if not hdr:
            continue
        tenors = [float(h.rstrip("Y")) if h.endswith("Y") else None for h in hdr]
        for line in lines:
            p = line.split(",")
            if not p or not p[0][:4].isdigit():
                continue
            try:
                d = datetime.strptime(p[0], "%Y/%m/%d").date()
            except ValueError:
                continue
            if d < date.today() - timedelta(days=50):
                continue
            out[d.isoformat()] = {t: float(v) for t, v in zip(tenors, p) if t and v not in ("", "-")}
        if len(out) > 25:                         # this month's file plus history is enough
            break
    return out


def _boc() -> Hist:
    names = {"BD.CDN.2YR.DQ.YLD": 2.0, "BD.CDN.3YR.DQ.YLD": 3.0, "BD.CDN.5YR.DQ.YLD": 5.0, "BD.CDN.7YR.DQ.YLD": 7.0,
             "BD.CDN.10YR.DQ.YLD": 10.0, "BD.CDN.LONG.DQ.YLD": 30.0}
    j = _get(f"https://www.bankofcanada.ca/valet/observations/{','.join(names)}/json", params={"recent": 30}).json()
    out: Hist = {}
    for o in j.get("observations", []):
        out[o["d"]] = {t: float(o[k]["v"]) for k, t in names.items() if o.get(k, {}).get("v") not in (None, "")}
    return out


def _rba() -> Hist:
    txt = _get("https://www.rba.gov.au/statistics/tables/csv/f2-data.csv").content.decode("utf-8-sig", "replace")
    out: Hist = {}
    for row in csv.reader(io.StringIO(txt)):
        try:
            d = datetime.strptime(row[0], "%d-%b-%Y").date()
        except (ValueError, IndexError):
            continue
        if d < date.today() - timedelta(days=50):
            continue
        out[d.isoformat()] = {t: float(v) for t, v in zip((2.0, 3.0, 5.0, 10.0), row[1:5]) if v not in ("", None)}
    return out


SOURCES: Dict[str, Tuple[str, str, Callable[[], Hist]]] = {
    "US": ("United States", "US Treasury par yield curve", _us),
    "DE": ("Germany", "Deutsche Bundesbank (zero-coupon, Svensson)", _bundesbank),
    "EA": ("Euro area AAA", "ECB AAA-rated euro-area government curve", _ecb),
    "GB": ("United Kingdom", "Bank of England nominal zero-coupon gilt curve", _boe),
    "JP": ("Japan", "Ministry of Finance JGB curve", _mof),
    "CA": ("Canada", "Bank of Canada benchmark bond yields", _boc),
    "AU": ("Australia", "Reserve Bank of Australia (table F2)", _rba),
}


def _point_on_or_before(h: Hist, d: str) -> Optional[Tuple[str, Dict[float, float]]]:
    keys = [k for k in sorted(h) if k <= d and h[k]]
    return (keys[-1], h[keys[-1]]) if keys else None


def _curve(code: str) -> Dict[str, Any]:
    name, source, fn = SOURCES[code]
    h = fn()
    days = [k for k in sorted(h) if h[k]]
    if not days:
        raise Upstream(f"{name}: no curve data")
    last = days[-1]
    wk = _point_on_or_before(h, (date.fromisoformat(last) - timedelta(days=7)).isoformat())
    mo = _point_on_or_before(h, (date.fromisoformat(last) - timedelta(days=30)).isoformat())
    pts = []
    for t in sorted(h[last]):
        y = h[last][t]
        pts.append({"tenor": round(t, 4), "yield": round(y, 3),
                    "change_1w_bp": round((y - wk[1][t]) * 100, 1) if wk and t in wk[1] else None,
                    "change_1m_bp": round((y - mo[1][t]) * 100, 1) if mo and t in mo[1] else None})
    def at(t):
        return next((p["yield"] for p in pts if abs(p["tenor"] - t) < 1e-6), None)
    two, ten = at(2.0), at(10.0)
    return {"code": code, "name": name, "date": last, "source": source, "points": pts,
            "week_ago": {"date": wk[0], "points": [{"tenor": round(t, 4), "yield": round(v, 3)} for t, v in sorted(wk[1].items())]} if wk else None,
            "month_ago": {"date": mo[0], "points": [{"tenor": round(t, 4), "yield": round(v, 3)} for t, v in sorted(mo[1].items())]} if mo else None,
            "slope_2s10s_bp": round((ten - two) * 100, 1) if two is not None and ten is not None else None}


def curves() -> Dict[str, Any]:
    """Government yield curves by country (latest, 1 month and 1 year ago), with per-country errors."""
    def build():
        out, errors = {}, {}
        def one(code):
            try:
                return code, _curve(code), None
            except Exception as e:
                logger.warning("[gc] %s: %s", code, e)
                return code, None, str(e)
        with ThreadPoolExecutor(7) as ex:
            for code, c, err in ex.map(one, SOURCES):
                if c:
                    out[code] = c
                else:
                    errors[code] = err
        if not out:
            raise Upstream("No government curve could be loaded.")
        return {"curves": out, "unavailable": errors, "order": [c for c in SOURCES if c in out],
                "note": "Official daily curves from each issuer (a day or two behind the market). Tenors in years; changes in basis points.",
                "source": "; ".join(f"{v[0]}: {v[1]}" for k, v in SOURCES.items() if k in out)}
    return _retry_missing(_cached("gc:curves", 3 * 3600, build))


# An issuer that failed in a build would otherwise stay missing until the whole build expires (3 h): the ECB API often
# takes 20-30 s and drops requests. Each missing issuer is retried on its own, in the background (callers never wait),
# at most every RETRY_S seconds, and a curve it returns is merged into the answer until the next full build has it.
RETRY_S = 600
_retry: Dict[str, Tuple[float, Optional[Dict[str, Any]], Optional[str]]] = {}   # code -> (attempted at, curve, error)
_retrying: set = set()
_retry_lock = threading.Lock()


def _retry_one(code: str) -> None:
    try:
        c, err = _curve(code), None
    except Exception as e:                                       # noqa: BLE001 — recorded, shown as the reason
        c, err = None, str(e)
    with _retry_lock:
        _retry[code] = (time.time(), c, err)
        _retrying.discard(code)


def _retry_missing(out: Dict[str, Any], now: Optional[float] = None, start=None) -> Dict[str, Any]:
    """`out` with any issuer missing from it filled from a background retry, and retries started for the rest."""
    missing = dict(out.get("unavailable") or {})
    if not missing:
        return out
    now = time.time() if now is None else now
    start = start or (lambda code: threading.Thread(target=_retry_one, args=(code,), name=f"gc-retry-{code}", daemon=True).start())
    got, still = {}, {}
    for code, reason in missing.items():
        with _retry_lock:
            ts, c, err = _retry.get(code, (0.0, None, None))
            due = now - ts >= RETRY_S and code not in _retrying
            if due:
                _retrying.add(code)
        if due:
            start(code)
        if c:
            got[code] = c
        else:
            still[code] = err or reason
    if not got:
        return {**out, "unavailable": still}
    merged = {**out["curves"], **got}
    return {**out, "curves": merged, "unavailable": still, "order": [c for c in SOURCES if c in merged],
            "source": "; ".join(f"{v[0]}: {v[1]}" for k, v in SOURCES.items() if k in merged)}
