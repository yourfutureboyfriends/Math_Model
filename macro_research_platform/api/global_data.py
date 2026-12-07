"""
Global datasets for the Macro page — the cross-country tables a Bloomberg desk pulls up (central-bank balance sheets,
supply-chain stress, job postings, real exchange rates, house prices, commodity prices), each from a free official
or academic source with no key:

  global-liquidity    Fed (FRED WALCL), ECB (FRED ECBASSETSW), BoJ (FRED JPNASSETS), SNB (data.snb.ch snbbipo T0)
                      total assets, in local currency and USD (FRED DEX* rates), 3- and 12-month change
  supply-uncertainty  New York Fed Global Supply Chain Pressure Index; Global Economic Policy Uncertainty (Davis)
  job-postings        Indeed Hiring Lab job-postings index (1 Feb 2020 = 100) for 11 economies, daily
  fx-valuation        BIS real broad effective exchange rates (64-economy basket), deviation from 10-year average
  house-prices        BIS residential property prices, real and nominal, y/y
  commodity-prices    World Bank Commodity Price Data (Pink Sheet), monthly averages

Every dataset is returned in one table shape — {id, title, description, source, columns, rows, summary, notes,
as_of} — so one panel component renders them all. Each row carries the period of its latest value and a freshness
grade; nothing is filled in where a source has no value. Builders are pure and unit-tested; fetchers go through the
platform's disk cache (12 h, last good copy kept when a refresh fails).
"""
from __future__ import annotations

import csv
import io
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
Series = Dict[str, float]


def _get(url: str, params: Optional[dict] = None, timeout: float = 90, browser_ua: bool = True):
    import requests
    # most sources want a browser-like User-Agent; the IMF API refuses it (403) and accepts the library default
    r = requests.get(url, params=params, headers=UA if browser_ua else None, timeout=timeout)
    r.raise_for_status()
    return r


def _cached(name: str, fetch: Callable[[], Dict[str, Series]]) -> Dict[str, Series]:
    from api.model import sources as src
    return src._cached(f"gd_{name}", fetch)


# ── small helpers (pure) ──────────────────────────────────────────────────────
def months_between(a: str, b: str) -> int:
    """Whole months from period `a` to `b` ('YYYY-MM', 'YYYY-MM-DD' or 'YYYY-Qn')."""
    def idx(p: str) -> int:
        if "-Q" in p:
            return int(p[:4]) * 12 + int(p[-1]) * 3 - 1
        return int(p[:4]) * 12 + int(p[5:7]) - 1
    return idx(b) - idx(a)


def grade(period: Optional[str], today: date, fresh: int, lagging: int) -> str:
    """FRESH / LAGGING / STALE by months between the period and today."""
    if not period:
        return "UNKNOWN"
    behind = months_between(period, today.isoformat()[:7])
    return "FRESH" if behind <= fresh else "LAGGING" if behind <= lagging else "STALE"


def pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or not b else round((a / b - 1) * 100, 2)


def value_ago(s: Series, period: str, months: int = 0, days: int = 0) -> Optional[float]:
    """The last value on or before `period` minus `months` months / `days` days."""
    if days:
        target = (date.fromisoformat(period[:10]) - timedelta(days=days)).isoformat()
    else:
        y, m = int(period[:4]), int(period[5:7])
        i = y * 12 + m - 1 - months
        target = f"{i // 12:04d}-{i % 12 + 1:02d}" + period[7:]
    keys = [k for k in sorted(s) if k <= target]
    return s[keys[-1]] if keys else None


def diff(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """a − b, or None when either is missing (a 0.0 reading is a value, not a gap)."""
    return None if a is None or b is None else round(a - b, 2)


def history(s: Series, n: int = 24, every: int = 1) -> List[Dict[str, Any]]:
    keys = sorted(s)[::-1][::every][:n][::-1]
    return [{"period": k, "value": round(s[k], 3)} for k in keys]


def table(id_: str, title: str, description: str, source: str, columns: List[Dict[str, str]], rows: List[Dict[str, Any]],
          summary: Optional[List[Dict[str, Any]]] = None, notes: Optional[List[str]] = None,
          errors: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    periods = [r["period"] for r in rows if r.get("period")]
    return {"id": id_, "available": bool(rows), "title": title, "description": description, "source": source,
            "columns": columns, "rows": rows, "summary": summary or [], "notes": notes or [],
            "as_of": max(periods) if periods else None, "errors": errors or {}}


# ── 1. Central-bank balance sheets ────────────────────────────────────────────
BANKS = [  # code, name, FRED/SNB series, local currency, units → billions of local currency, FX (FRED id, USD per unit?)
    ("FED", "Federal Reserve", "WALCL", "USD", 1e-3, None, True),
    ("ECB", "Eurosystem (ECB)", "ECBASSETSW", "EUR", 1e-3, "DEXUSEU", True),
    ("BOJ", "Bank of Japan", "JPNASSETS", "JPY", 0.1, "DEXJPUS", False),     # 100 million yen → bn
    ("SNB", "Swiss National Bank", "SNB:T0", "CHF", 1e-3, "DEXSZUS", False),
]


def build_liquidity(levels: Dict[str, Series], fx: Dict[str, Series], today: date) -> Dict[str, Any]:
    """Balance-sheet table from {series: {date: level in source units}} and FX {FRED id: {date: rate}}. Pure."""
    rows, tot_usd, tot_usd_12m = [], 0.0, 0.0
    for code, name, sid, ccy, scale, fx_id, usd_per_unit in BANKS:
        s = {k: v * scale for k, v in (levels.get(sid) or {}).items()}
        if not s:
            continue
        p = max(s)
        rate = 1.0
        if fx_id:
            f = fx.get(fx_id) or {}
            if not f:
                continue
            r = f[max(f)]
            rate = r if usd_per_unit else 1 / r
        usd = s[p] * rate
        a3, a12 = value_ago(s, p, months=3), value_ago(s, p, months=12)
        tot_usd += usd
        if a12 is not None:
            tot_usd_12m += a12 * rate                       # constant (latest) FX: the change is the banks', not FX
        rows.append({"code": code, "name": name, "period": p,
                     "status": grade(p, today, 1 if code in ("FED", "ECB") else 2, 3),
                     "cells": {"local": round(s[p], 1), "ccy": ccy, "usd": round(usd, 1),
                               "chg_3m": pct(s[p], a3), "chg_12m": pct(s[p], a12)},
                     "history": history(s, 26, every=4 if code in ("FED", "ECB") else 1)})
    summary = []
    if rows:
        summary = [{"label": "Total, USD bn (latest FX)", "value": round(tot_usd, 0)},
                   {"label": "12-month change at constant FX", "value": pct(tot_usd, tot_usd_12m) if tot_usd_12m else None,
                    "unit": "%"}]
    return table("global-liquidity", "Central-bank balance sheets",
                 "Total assets of the four largest balance sheets — the stock of central-bank liquidity a desk tracks as "
                 "QT/QE. Changes are in each bank's own currency; the USD total uses the latest exchange rates.",
                 "FRED (Fed H.4.1, ECB, BoJ); Swiss National Bank data portal; FX FRED H.10",
                 [{"key": "local", "label": "Total assets", "unit": "bn, local"}, {"key": "usd", "label": "USD bn", "unit": "bn"},
                  {"key": "chg_3m", "label": "3m Δ", "unit": "%"}, {"key": "chg_12m", "label": "12m Δ", "unit": "%"}],
                 rows, summary, ["Fed and ECB weekly; BoJ and SNB monthly (SNB month-end).",
                                 "A falling balance sheet drains reserves; compare with US net liquidity on Financial Conditions."])


def _snb_total() -> Dict[str, Series]:
    text = _get("https://data.snb.ch/api/cube/snbbipo/data/csv/en").text
    out = {}
    for r in csv.reader(io.StringIO(text), delimiter=";"):
        if len(r) == 3 and r[1] == "T0" and re.fullmatch(r"\d{4}-\d{2}", r[0]) and r[2]:
            out[r[0]] = float(r[2])
    return {"SNB:T0": out}


async def liquidity(today: Optional[date] = None) -> Dict[str, Any]:
    import asyncio
    from api.handlers.macro_inputs import load_fred_series
    fred = await load_fred_series(["WALCL", "ECBASSETSW", "JPNASSETS", "DEXUSEU", "DEXJPUS", "DEXSZUS"], days=900)
    levels = {k: dict(zip(v.dates, v.values)) for k, v in fred.items() if v and k in ("WALCL", "ECBASSETSW", "JPNASSETS")}
    fx = {k: dict(zip(v.dates, v.values)) for k, v in fred.items() if v and k.startswith("DEX")}
    errors = {}
    try:
        levels.update(await asyncio.to_thread(_cached, "snb_bs", _snb_total))
    except Exception as e:                                         # noqa: BLE001 — one bank missing is reported
        errors["SNB"] = str(e)[:160]
    out = build_liquidity(levels, fx, today or date.today())
    out["errors"] = errors
    return out


# ── 2. Supply-chain pressure and policy uncertainty ──────────────────────────
def build_stress(gscpi: Series, epu: Series, today: date) -> Dict[str, Any]:
    rows = []
    for code, name, s, unit, fresh in (("GSCPI", "NY Fed Global Supply Chain Pressure Index", gscpi, "std. dev. from average", 1),
                                       ("GEPU", "Global Economic Policy Uncertainty (PPP-weighted)", epu, "index (1997–2015 = 100)", 5)):
        if not s:
            continue
        p = max(s)
        vals = sorted(s.values())
        pctile = round(100 * sum(1 for v in vals if v <= s[p]) / len(vals))
        rows.append({"code": code, "name": name, "period": p, "status": grade(p, today, fresh, fresh + 2),
                     "cells": {"value": round(s[p], 2), "unit": unit, "chg_1m": diff(s[p], value_ago(s, p, 1)),
                               "chg_12m": diff(s[p], value_ago(s, p, 12)), "pctile": pctile},
                     "history": history(s, 36)})
    return table("supply-uncertainty", "Supply-chain pressure & policy uncertainty",
                 "Two global stress gauges: shipping costs, delivery times and backlogs (GSCPI, 0 = normal) and the "
                 "newspaper-based policy-uncertainty index.",
                 "Federal Reserve Bank of New York (GSCPI); Davis, policyuncertainty.com (Global EPU)",
                 [{"key": "value", "label": "Latest", "unit": ""}, {"key": "chg_1m", "label": "1m Δ", "unit": ""},
                  {"key": "chg_12m", "label": "12m Δ", "unit": ""}, {"key": "pctile", "label": "Percentile", "unit": "% of history"}],
                 rows, notes=["The global EPU index is published with a lag of several months."])


def _gscpi() -> Dict[str, Series]:
    import xlrd
    raw = _get("https://www.newyorkfed.org/medialibrary/research/interactives/gscpi/downloads/gscpi_data.xlsx").content
    sh = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
    out = {}
    for i in range(1, sh.nrows):
        d, v = sh.cell_value(i, 0), sh.cell_value(i, 1)
        try:
            out[datetime.strptime(str(d), "%d-%b-%Y").strftime("%Y-%m")] = float(v)
        except (ValueError, TypeError):
            continue
    return {"gscpi": out}


def _epu() -> Dict[str, Series]:
    import openpyxl
    raw = _get("https://www.policyuncertainty.com/media/Global_Policy_Uncertainty_Data.xlsx").content
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out = {}
    for r in wb.worksheets[0].iter_rows(values_only=True):
        if isinstance(r[0], (int, float)) and isinstance(r[1], (int, float)) and len(r) > 3 and r[3] is not None:
            out[f"{int(r[0]):04d}-{int(r[1]):02d}"] = float(r[3])          # GEPU_ppp
    return {"epu": out}


def stress(today: Optional[date] = None) -> Dict[str, Any]:
    errors, g, e = {}, {}, {}
    try:
        g = _cached("gscpi", _gscpi).get("gscpi") or {}
    except Exception as ex:                                        # noqa: BLE001
        errors["GSCPI"] = str(ex)[:160]
    try:
        e = _cached("epu", _epu).get("epu") or {}
    except Exception as ex:                                        # noqa: BLE001
        errors["GEPU"] = str(ex)[:160]
    out = build_stress(g, e, today or date.today())
    out["errors"] = errors
    return out


# ── 3. Job postings ───────────────────────────────────────────────────────────
INDEED = {"US": "United States", "GB": "United Kingdom", "CA": "Canada", "AU": "Australia", "DE": "Germany",
          "FR": "France", "IT": "Italy", "ES": "Spain", "NL": "Netherlands", "IE": "Ireland", "EA": "Euro area"}


def parse_indeed(text: str) -> Series:
    """Indeed aggregate postings CSV → {date: seasonally adjusted index} for total postings."""
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        if (r.get("variable") or "total postings") != "total postings":
            continue
        v = r.get("indeed_job_postings_index_SA") or r.get("indeed_job_postings_index")
        if r.get("date") and v not in (None, ""):
            out[r["date"]] = float(v)
    return out


def build_postings(series: Dict[str, Series], today: date) -> Dict[str, Any]:
    rows = []
    for code, name in INDEED.items():
        s = series.get(code) or {}
        if not s:
            continue
        p = max(s)
        rows.append({"code": code, "name": name, "period": p,
                     "status": "FRESH" if (today - date.fromisoformat(p)).days <= 21 else "LAGGING" if (today - date.fromisoformat(p)).days <= 45 else "STALE",
                     "cells": {"index": round(s[p], 1), "chg_4w": pct(s[p], value_ago(s, p, days=28)),
                               "chg_12m": pct(s[p], value_ago(s, p, days=365)), "vs_prepandemic": round(s[p] - 100, 1)},
                     "history": history(s, 52, every=7)})
    rows.sort(key=lambda r: r["cells"]["chg_12m"] if r["cells"]["chg_12m"] is not None else -999, reverse=True)
    return table("job-postings", "Job postings (Indeed)",
                 "Daily index of job postings on Indeed, seasonally adjusted, 1 February 2020 = 100 — labour demand "
                 "weeks ahead of official vacancy and payroll data.",
                 "Indeed Hiring Lab (github.com/hiring-lab/job_postings_tracker, CC BY 4.0)",
                 [{"key": "index", "label": "Index", "unit": "Feb 2020 = 100"}, {"key": "chg_4w", "label": "4w Δ", "unit": "%"},
                  {"key": "chg_12m", "label": "12m Δ", "unit": "%"}, {"key": "vs_prepandemic", "label": "vs Feb 2020", "unit": "pts"}],
                 rows, notes=["Indeed's coverage of the labour market differs by country; compare changes, not levels."])


def _indeed() -> Dict[str, Series]:
    base = "https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/master/{c}/aggregate_job_postings_{c}.csv"
    out = {}
    for c in INDEED:
        try:
            out[c] = parse_indeed(_get(base.format(c=c), timeout=60).text)
        except Exception as e:                                     # noqa: BLE001 — one country missing is fine
            logger.warning("[global-data] indeed %s: %s", c, e)
    return out


def postings(today: Optional[date] = None) -> Dict[str, Any]:
    return build_postings(_cached("indeed", _indeed), today or date.today())


# ── 4. Real effective exchange rates ──────────────────────────────────────────
def bis_csv(text: str) -> Dict[str, Series]:
    """BIS SDMX CSV → {REF_AREA: {TIME_PERIOD: value}}."""
    out: Dict[str, Series] = {}
    for r in csv.DictReader(io.StringIO(text)):
        v = r.get("OBS_VALUE")
        if v not in (None, "", "NaN"):
            out.setdefault(r["REF_AREA"], {})[r["TIME_PERIOD"]] = float(v)
    return out


def _names() -> Dict[str, str]:
    from api.markets import COUNTRIES
    return {**{c: m["name"] for c, m in COUNTRIES.items()}, "XM": "Euro area"}


def build_reer(series: Dict[str, Series], today: date, names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    names = names or _names()
    rows = []
    for code, s in series.items():
        if code not in names or not s:
            continue
        p = max(s)
        window = [v for k, v in s.items() if 0 <= months_between(k, p) < 120]
        avg = sum(window) / len(window) if len(window) >= 60 else None
        rows.append({"code": code, "name": names[code], "period": p, "status": grade(p, today, 2, 3),
                     "cells": {"index": round(s[p], 1), "vs_10y": pct(s[p], avg), "chg_12m": pct(s[p], value_ago(s, p, 12)),
                               "chg_3m": pct(s[p], value_ago(s, p, 3))},
                     "history": history(s, 36)})
    rows.sort(key=lambda r: r["cells"]["vs_10y"] if r["cells"]["vs_10y"] is not None else 0)
    return table("fx-valuation", "Currency valuation (real effective exchange rates)",
                 "Each currency's trade-weighted value against 64 economies, adjusted for relative consumer prices. Above "
                 "its 10-year average = expensive in real terms; below = cheap.",
                 "Bank for International Settlements, effective exchange rates (WS_EER, real, broad basket)",
                 [{"key": "index", "label": "REER", "unit": "2020 = 100"}, {"key": "vs_10y", "label": "vs 10y avg", "unit": "%"},
                  {"key": "chg_3m", "label": "3m Δ", "unit": "%"}, {"key": "chg_12m", "label": "12m Δ", "unit": "%"}],
                 rows, notes=["Sorted cheapest first. A real exchange rate can stay away from its average for years."])


def _reer() -> Dict[str, Series]:
    codes = sorted(set(_names()) - {"EA"})
    start = f"{date.today().year - 11}-01"
    text = _get(f"https://stats.bis.org/api/v1/data/WS_EER/M.R.B.{'+'.join(codes)}",
                {"startPeriod": start, "format": "csv"}, timeout=120).text
    return bis_csv(text)


def reer(today: Optional[date] = None) -> Dict[str, Any]:
    return build_reer(_cached("bis_reer", _reer), today or date.today())


# ── 5. House prices ───────────────────────────────────────────────────────────
def build_houses(real: Dict[str, Series], nominal: Dict[str, Series], today: date,
                 names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    names = names or _names()
    rows = []
    for code, s in real.items():
        if code not in names or not s:
            continue
        p = max(s)
        n = nominal.get(code) or {}
        rows.append({"code": code, "name": names[code], "period": p, "status": grade(p, today, 6, 9),
                     "cells": {"real_yoy": round(s[p], 1), "nominal_yoy": round(n[p], 1) if p in n else None,
                               "real_prev": round(s[sorted(s)[-2]], 1) if len(s) > 1 else None},
                     "history": history(s, 20)})
    rows.sort(key=lambda r: r["cells"]["real_yoy"], reverse=True)
    return table("house-prices", "Residential property prices",
                 "Year-on-year change in house prices, in real terms (deflated by consumer prices) and nominal.",
                 "Bank for International Settlements, selected residential property prices (WS_SPP)",
                 [{"key": "real_yoy", "label": "Real y/y", "unit": "%"}, {"key": "nominal_yoy", "label": "Nominal y/y", "unit": "%"},
                  {"key": "real_prev", "label": "Real y/y, prior qtr", "unit": "%"}],
                 rows, notes=["Quarterly, published with a lag of about a quarter; national definitions differ (coverage, dwelling types)."])


def _spp() -> Dict[str, Series]:
    codes = sorted(set(_names()) - {"EA"})
    start = f"{date.today().year - 6}-Q1"
    real = bis_csv(_get(f"https://stats.bis.org/api/v1/data/WS_SPP/Q.{'+'.join(codes)}.R.771",
                        {"startPeriod": start, "format": "csv"}, timeout=120).text)
    nom = bis_csv(_get(f"https://stats.bis.org/api/v1/data/WS_SPP/Q.{'+'.join(codes)}.N.771",
                       {"startPeriod": start, "format": "csv"}, timeout=120).text)
    return {**{f"R:{k}": v for k, v in real.items()}, **{f"N:{k}": v for k, v in nom.items()}}


def houses(today: Optional[date] = None) -> Dict[str, Any]:
    raw = _cached("bis_spp", _spp)
    real = {k[2:]: v for k, v in raw.items() if k.startswith("R:")}
    nom = {k[2:]: v for k, v in raw.items() if k.startswith("N:")}
    return build_houses(real, nom, today or date.today())


# ── 6. Commodity prices (World Bank Pink Sheet) ───────────────────────────────
PINK = ["Crude oil, Brent", "Crude oil, WTI", "Natural gas, Europe", "Natural gas, US", "Liquefied natural gas, Japan",
        "Coal, Australian", "Aluminum", "Copper", "Iron ore, cfr spot", "Nickel", "Zinc", "Gold", "Silver", "Platinum",
        "Wheat, US HRW", "Maize", "Rice, Thai 5%", "Soybeans", "Palm oil", "Sugar, world", "Coffee, Arabica", "Cocoa",
        "Cotton, A Index", "Urea", "DAP", "Potassium chloride **"]


def parse_pink(rows: List[tuple]) -> Tuple[Dict[str, Series], Dict[str, str]]:
    """'Monthly Prices' sheet rows → ({commodity: {YYYY-MM: price}}, {commodity: unit})."""
    header = next((r for r in rows if r and len(r) > 1 and r[1] and "Crude oil" in str(r[1])), None)
    if header is None:
        raise ValueError("Pink Sheet: header row not found")
    hi = rows.index(header)
    units_row = rows[hi + 1]
    names = [str(c).strip() if c else "" for c in header]
    units = {names[i]: str(units_row[i]).strip("()") for i in range(1, len(names)) if names[i]}
    out: Dict[str, Series] = {}
    for r in rows[hi + 2:]:
        m = re.fullmatch(r"(\d{4})M(\d{2})", str(r[0] or ""))
        if not m:
            continue
        p = f"{m.group(1)}-{m.group(2)}"
        for i in range(1, len(names)):
            v = r[i] if i < len(r) else None
            if names[i] and isinstance(v, (int, float)):
                out.setdefault(names[i], {})[p] = float(v)
    return out, units


def build_commodities(prices: Dict[str, Series], units: Dict[str, str], today: date) -> Dict[str, Any]:
    rows = []
    for name in PINK:
        s = prices.get(name) or {}
        if not s:
            continue
        p = max(s)
        rows.append({"code": name, "name": name.replace(" **", ""), "period": p, "status": grade(p, today, 2, 3),
                     "cells": {"price": round(s[p], 2), "unit": units.get(name, ""), "chg_1m": pct(s[p], value_ago(s, p, 1)),
                               "chg_12m": pct(s[p], value_ago(s, p, 12))},
                     "history": history(s, 36)})
    return table("commodity-prices", "Commodity prices (World Bank Pink Sheet)",
                 "Monthly average prices across energy, metals, agriculture and fertilisers — including series without a "
                 "liquid futures quote (LNG Japan, iron ore, fertilisers, rice).",
                 "World Bank Commodity Price Data (The Pink Sheet), monthly, nominal USD",
                 [{"key": "price", "label": "Price", "unit": "unit per row"}, {"key": "chg_1m", "label": "1m Δ", "unit": "%"},
                  {"key": "chg_12m", "label": "12m Δ", "unit": "%"}],
                 rows, notes=["Monthly averages, published early in the following month; live futures are on the Commodities panel."])


def _pink() -> Dict[str, Series]:
    import openpyxl
    page = _get("https://www.worldbank.org/en/research/commodity-markets").text
    m = re.search(r"https://thedocs\.worldbank\.org[^\"']+CMO-Historical-Data-Monthly\.xlsx", page)
    if not m:
        raise ValueError("World Bank page: Pink Sheet link not found")
    wb = openpyxl.load_workbook(io.BytesIO(_get(m.group(0), timeout=120).content), read_only=True, data_only=True)
    prices, units = parse_pink(list(wb["Monthly Prices"].iter_rows(values_only=True)))
    return {**prices, "__units__": {k: 0.0 for k in units}, **{f"__unit__{k}": {u: 0.0} for k, u in units.items()}}


def commodities(today: Optional[date] = None) -> Dict[str, Any]:
    raw = _cached("pink", _pink)
    units = {k[len("__unit__"):]: next(iter(v)) for k, v in raw.items() if k.startswith("__unit__") and v}
    prices = {k: v for k, v in raw.items() if not k.startswith("__")}
    return build_commodities(prices, units, today or date.today())


# ── 7. Fiscal positions (IMF) ─────────────────────────────────────────────────
def build_fiscal(debt: Dict[str, Series], balance: Dict[str, Series], year: int, names: Dict[str, str],
                 iso3: Dict[str, str], today: date) -> Dict[str, Any]:
    """Government debt and overall balance, % of GDP, this year and next, and the projected 5-year change in debt.
    `debt`/`balance` are {ISO3: {year: value}} from the IMF DataMapper. Pure."""
    rows = []
    for code, name in names.items():
        a3 = iso3.get(code)
        d, b = debt.get(a3) or {}, balance.get(a3) or {}
        y, y1, y5 = str(year), str(year + 1), str(year + 5)
        if y not in d and y not in b:
            continue
        rows.append({"code": code, "name": name, "period": f"{year}", "status": "FRESH",
                     "cells": {"debt": d.get(y), "debt_next": d.get(y1),
                               "debt_5y": round(d[y5] - d[y], 1) if y5 in d and y in d else None,
                               "balance": b.get(y), "balance_next": b.get(y1)},
                     "history": [{"period": k, "value": d[k]} for k in sorted(d) if int(k) >= year - 10 and int(k) <= year + 5]})
    rows.sort(key=lambda r: r["cells"]["debt"] if r["cells"]["debt"] is not None else -1, reverse=True)
    return table("fiscal", "Government debt and deficits (IMF)",
                 "General-government gross debt and overall balance (net lending/borrowing), % of GDP, for this year and "
                 "next, and the change in debt the IMF projects over five years. The trend line runs ten years back and "
                 "five forward.",
                 "IMF World Economic Outlook via the IMF DataMapper API (GGXWDG_NGDP, GGXCNL_NGDP)",
                 [{"key": "debt", "label": f"Debt {year}", "unit": "% GDP"}, {"key": "debt_next", "label": f"Debt {year + 1}", "unit": "% GDP"},
                  {"key": "debt_5y", "label": "Debt Δ 5y (proj.)", "unit": "pp"},
                  {"key": "balance", "label": f"Balance {year}", "unit": "% GDP"}, {"key": "balance_next", "label": f"Balance {year + 1}", "unit": "% GDP"}],
                 rows, notes=["IMF estimates and projections from the latest WEO vintage; national definitions of general "
                              "government differ. Balance below zero = deficit."])


def _imf_fiscal() -> Dict[str, Series]:
    out = {}
    for ind in ("GGXWDG_NGDP", "GGXCNL_NGDP"):
        y = date.today().year
        j = _get(f"https://www.imf.org/external/datamapper/api/v1/{ind}",
                 {"periods": ",".join(str(x) for x in range(y - 10, y + 6))}, timeout=60, browser_ua=False).json()
        for a3, vals in (j.get("values", {}).get(ind) or {}).items():
            out[f"{ind}:{a3}"] = {k: float(v) for k, v in vals.items() if v is not None}
    return out


def fiscal(today: Optional[date] = None) -> Dict[str, Any]:
    from api.business_cycle import ISO3
    today = today or date.today()
    raw = _cached("imf_fiscal", _imf_fiscal)
    debt = {k.split(":")[1]: v for k, v in raw.items() if k.startswith("GGXWDG_NGDP:")}
    bal = {k.split(":")[1]: v for k, v in raw.items() if k.startswith("GGXCNL_NGDP:")}
    names = {c: n for c, n in _names().items() if c in ISO3}
    return build_fiscal(debt, bal, today.year, names, ISO3, today)


# ── 8. US federal finances ────────────────────────────────────────────────────
def build_us_fiscal(deficit_m: Series, gdp_q: Series, debt_daily: Series, avg_rate: Series, interest_q: Series,
                    today: date) -> Dict[str, Any]:
    """US federal finances: 12-month deficit (and % of GDP), debt outstanding, average rate on marketable debt,
    federal interest payments. Inputs in $mn (deficit), $bn (GDP, interest, SAAR), $ (debt), % (rate). Pure."""
    rows = []
    if len(deficit_m) >= 24:
        keys = sorted(deficit_m)
        last12, prev12 = sum(deficit_m[k] for k in keys[-12:]) / 1e3, sum(deficit_m[k] for k in keys[-24:-12]) / 1e3
        g = gdp_q[max(gdp_q)] if gdp_q else None
        roll = {keys[i]: sum(deficit_m[k] for k in keys[i - 11:i + 1]) / 1e3 for i in range(11, len(keys))}
        rows.append({"code": "DEFICIT", "name": "Federal deficit, last 12 months ($bn)", "period": keys[-1][:7],
                     "status": grade(keys[-1][:7], today, 2, 3),
                     "cells": {"value": round(last12, 0), "chg_12m": round(last12 - prev12, 0),
                               "pct_gdp": round(last12 / g * 100, 1) if g else None},
                     "history": [{"period": k[:7], "value": round(v, 0)} for k, v in sorted(roll.items())[-24:]]})
    if debt_daily:
        p = max(debt_daily)
        a = value_ago(debt_daily, p, days=365)
        g = gdp_q[max(gdp_q)] if gdp_q else None
        rows.append({"code": "DEBT", "name": "Total public debt outstanding ($bn)", "period": p,
                     "status": "FRESH" if (today - date.fromisoformat(p)).days <= 10 else "STALE",
                     "cells": {"value": round(debt_daily[p] / 1e9, 0), "chg_12m": round((debt_daily[p] - a) / 1e9, 0) if a else None,
                               "pct_gdp": round(debt_daily[p] / 1e9 / g * 100, 1) if g else None},
                     "history": history({k: v / 1e9 for k, v in debt_daily.items()}, 24)})
    if avg_rate:
        p = max(avg_rate)
        rows.append({"code": "RATE", "name": "Average interest rate on marketable debt (%)", "period": p[:7],
                     "status": grade(p[:7], today, 1, 2),
                     "cells": {"value": avg_rate[p], "chg_12m": diff(avg_rate[p], value_ago(avg_rate, p, days=365)), "pct_gdp": None},
                     "history": history(avg_rate, 24)})
    if interest_q:
        p = max(interest_q)
        g = gdp_q.get(p) if gdp_q else None
        rows.append({"code": "INTEREST", "name": "Federal interest payments, annualised ($bn)", "period": p[:7],
                     "status": grade(p[:7], today, 5, 7),
                     "cells": {"value": round(interest_q[p], 0), "chg_12m": round(interest_q[p] - (value_ago(interest_q, p, 12) or interest_q[p]), 0),
                               "pct_gdp": round(interest_q[p] / g * 100, 1) if g else None},
                     "history": history(interest_q, 16)})
    return table("us-fiscal", "US federal finances",
                 "The numbers a rates desk watches for supply: the rolling 12-month deficit, debt outstanding, the "
                 "average rate the Treasury pays and federal interest payments.",
                 "US Treasury Fiscal Data API (debt to the penny, average interest rates); Monthly Treasury Statement and "
                 "BEA via FRED (MTSDS133FMS, A091RC1Q027SBEA, GDP)",
                 [{"key": "value", "label": "Latest", "unit": ""}, {"key": "chg_12m", "label": "12m Δ", "unit": ""},
                  {"key": "pct_gdp", "label": "% of GDP", "unit": "%"}],
                 rows, notes=["The deficit is the sum of the last 12 Monthly Treasury Statements, in Treasury's sign convention "
                              "(negative = deficit). GDP is the latest quarter, annualised."])


def _treasury() -> Dict[str, Series]:
    base = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
    since = (date.today() - timedelta(days=800)).isoformat()
    debt = _get(f"{base}/v2/accounting/od/debt_to_penny",
                {"filter": f"record_date:gte:{since}", "page[size]": 1000, "fields": "record_date,tot_pub_debt_out_amt"}).json()
    rate = _get(f"{base}/v2/accounting/od/avg_interest_rates",
                {"filter": f"record_date:gte:{since},security_desc:eq:Total Marketable", "page[size]": 100,
                 "fields": "record_date,avg_interest_rate_amt"}).json()
    return {"debt": {r["record_date"]: float(r["tot_pub_debt_out_amt"]) for r in debt.get("data", [])
                     if r.get("tot_pub_debt_out_amt") not in (None, "null")},
            "rate": {r["record_date"]: float(r["avg_interest_rate_amt"]) for r in rate.get("data", [])
                     if r.get("avg_interest_rate_amt") not in (None, "null")}}


async def us_fiscal(today: Optional[date] = None) -> Dict[str, Any]:
    import asyncio
    from api.handlers.macro_inputs import load_fred_series
    fred = await load_fred_series(["MTSDS133FMS", "A091RC1Q027SBEA", "GDP"], days=1000)
    f = {k: dict(zip(v.dates, v.values)) for k, v in fred.items() if v}
    errors, tr = {}, {}
    try:
        tr = await asyncio.to_thread(_cached, "treasury", _treasury)
    except Exception as e:                                         # noqa: BLE001
        errors["Treasury"] = str(e)[:160]
    out = build_us_fiscal(f.get("MTSDS133FMS", {}), f.get("GDP", {}), tr.get("debt", {}), tr.get("rate", {}),
                          f.get("A091RC1Q027SBEA", {}), today or date.today())
    out["errors"] = errors
    return out


# ── registry ──────────────────────────────────────────────────────────────────
DATASETS = {"global-liquidity": liquidity, "supply-uncertainty": stress, "job-postings": postings,
            "fx-valuation": reer, "house-prices": houses, "commodity-prices": commodities, "fiscal": fiscal,
            "us-fiscal": us_fiscal}


async def dataset(name: str) -> Dict[str, Any]:
    import asyncio
    import inspect
    fn = DATASETS.get(name)
    if fn is None:
        return {"id": name, "available": False, "reason": f"unknown dataset '{name}'"}
    try:
        return await fn() if inspect.iscoroutinefunction(fn) else await asyncio.to_thread(fn)
    except Exception as e:                                         # noqa: BLE001 — the panel says why
        logger.warning("[global-data] %s: %s", name, e)
        return {"id": name, "available": False, "reason": str(e)[:200]}
