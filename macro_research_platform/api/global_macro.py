"""
Global macro monitor: Americas, Europe, Asia-Pacific and the major emerging markets (China,
India, Brazil, Mexico, Indonesia, South Africa, Turkey) on one page, from
official sources, every value dated and graded against its release calendar.

Sources (all free, no keys):
  * BIS WS_CBPOL — daily central-bank policy rates (Fed, ECB, BoE, SNB, Riksbank, Norges,
    BoJ, RBA, RBNZ, BoC, BoK, HKMA)
  * OECD SDMX — CPI (COICOP-2018 and 1999 datasets), harmonised unemployment, quarterly
    real GDP growth, monthly long-term (10Y) and 3-month interest rates
  * Eurostat — euro-area GDP (not in the OECD growth table)
  * FRED — US CPI / 10Y / 3M (daily, consistent with the rest of the platform)
  * Yahoo — equity indices and FX (FX re-dated to its NY session, api/market_dates.py)

Why not FRED for everything: the OECD Main Economic Indicators mirrored on FRED stopped
updating in early 2025 (UK/Canada CPI end 2025-03, Japan absent) — the old regional panel
showed 18-month-old values as current.

Results are cached on disk (6h); if a source fails, the last good copy is used and marked.
"""
from __future__ import annotations

import asyncio
import os
import csv
import io
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from api.calculations.global_macro import (
    currency_return, in_usd, latest_by_area, macro_quadrant, period_date, period_return, policy_stats,
    recent_moves)

logger = logging.getLogger(__name__)

OECD = "https://sdmx.oecd.org/public/rest/data"
BIS = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
_CSV = {"Accept": "application/vnd.sdmx.data+csv; charset=utf-8"}
_TTL = 6 * 3600

# code, name, region, OECD code(s), BIS policy code, central bank, inflation target (%),
# equity index, FX ticker, FX quoted as USD/xxx?
ECONOMIES: List[Dict[str, Any]] = [
    {"code": "US", "name": "United States", "region": "Americas", "oecd": "USA", "bis": "US",
     "cb": "Fed", "target": 2.0, "index": "^GSPC", "index_name": "S&P 500", "fx": None, "ccy": "USD"},
    {"code": "CA", "name": "Canada", "region": "Americas", "oecd": "CAN", "bis": "CA",
     "cb": "BoC", "target": 2.0, "index": "^GSPTSE", "index_name": "S&P/TSX", "fx": "USDCAD=X", "usd_base": True, "ccy": "CAD"},
    {"code": "EA", "name": "Euro area", "region": "Europe", "oecd": "EA", "oecd_fin": "EA20", "bis": "XM",
     "cb": "ECB", "target": 2.0, "index": "^STOXX50E", "index_name": "Euro Stoxx 50", "fx": "EURUSD=X", "usd_base": False, "ccy": "EUR"},
    {"code": "DE", "name": "Germany", "region": "Europe", "oecd": "DEU", "bis": "XM", "cb": "ECB", "target": 2.0,
     "index": "^GDAXI", "index_name": "DAX", "fx": "EURUSD=X", "usd_base": False, "ccy": "EUR"},
    {"code": "FR", "name": "France", "region": "Europe", "oecd": "FRA", "bis": "XM", "cb": "ECB", "target": 2.0,
     "index": "^FCHI", "index_name": "CAC 40", "fx": "EURUSD=X", "usd_base": False, "ccy": "EUR"},
    {"code": "IT", "name": "Italy", "region": "Europe", "oecd": "ITA", "bis": "XM", "cb": "ECB", "target": 2.0,
     "index": "FTSEMIB.MI", "index_name": "FTSE MIB", "fx": "EURUSD=X", "usd_base": False, "ccy": "EUR"},
    {"code": "ES", "name": "Spain", "region": "Europe", "oecd": "ESP", "bis": "XM", "cb": "ECB", "target": 2.0,
     "index": "^IBEX", "index_name": "IBEX 35", "fx": "EURUSD=X", "usd_base": False, "ccy": "EUR"},
    {"code": "NL", "name": "Netherlands", "region": "Europe", "oecd": "NLD", "bis": "XM", "cb": "ECB", "target": 2.0,
     "index": "^AEX", "index_name": "AEX", "fx": "EURUSD=X", "usd_base": False, "ccy": "EUR"},
    {"code": "GB", "name": "United Kingdom", "region": "Europe", "oecd": "GBR", "bis": "GB",
     "cb": "BoE", "target": 2.0, "index": "^FTSE", "index_name": "FTSE 100", "fx": "GBPUSD=X", "usd_base": False, "ccy": "GBP"},
    {"code": "CH", "name": "Switzerland", "region": "Europe", "oecd": "CHE", "bis": "CH",
     "cb": "SNB", "target": 1.0, "index": "^SSMI", "index_name": "SMI", "fx": "USDCHF=X", "usd_base": True, "ccy": "CHF"},
    {"code": "SE", "name": "Sweden", "region": "Europe", "oecd": "SWE", "bis": "SE",
     "cb": "Riksbank", "target": 2.0, "index": "^OMX", "index_name": "OMXS30", "fx": "USDSEK=X", "usd_base": True, "ccy": "SEK"},
    {"code": "NO", "name": "Norway", "region": "Europe", "oecd": "NOR", "bis": "NO",
     "cb": "Norges Bank", "target": 2.0, "index": "OSEBX.OL", "index_name": "OSEBX", "fx": "USDNOK=X", "usd_base": True, "ccy": "NOK"},
    {"code": "JP", "name": "Japan", "region": "Asia-Pacific", "oecd": "JPN", "bis": "JP",
     "cb": "BoJ", "target": 2.0, "index": "^N225", "index_name": "Nikkei 225", "fx": "USDJPY=X", "usd_base": True, "ccy": "JPY"},
    {"code": "AU", "name": "Australia", "region": "Asia-Pacific", "oecd": "AUS", "bis": "AU",
     "cb": "RBA", "target": 2.5, "index": "^AXJO", "index_name": "ASX 200", "fx": "AUDUSD=X", "usd_base": False, "ccy": "AUD"},
    {"code": "NZ", "name": "New Zealand", "region": "Asia-Pacific", "oecd": "NZL", "bis": "NZ",
     "cb": "RBNZ", "target": 2.0, "index": "^NZ50", "index_name": "NZX 50", "fx": "NZDUSD=X", "usd_base": False, "ccy": "NZD"},
    {"code": "KR", "name": "South Korea", "region": "Asia-Pacific", "oecd": "KOR", "bis": "KR",
     "cb": "BoK", "target": 2.0, "index": "^KS11", "index_name": "KOSPI", "fx": "USDKRW=X", "usd_base": True, "ccy": "KRW"},
    {"code": "HK", "name": "Hong Kong", "region": "Asia-Pacific", "oecd": None, "bis": "HK",
     "cb": "HKMA", "target": None, "index": "^HSI", "index_name": "Hang Seng", "fx": "USDHKD=X", "usd_base": True, "ccy": "HKD",
     "note": "USD peg: HKMA base rate tracks the Fed; macro data from the Census and Statistics Department"},
    {"code": "SG", "name": "Singapore", "region": "Asia-Pacific", "oecd": None, "bis": None,
     "cb": "MAS", "target": None, "index": "^STI", "index_name": "STI", "fx": "USDSGD=X", "usd_base": True, "ccy": "SGD",
     "note": "MAS steers the exchange rate, not a policy rate; macro data from SingStat"},
    # Emerging markets: OECD covers CPI and GDP for the G20 non-members (unemployment only
    # for Mexico and Turkey); BIS has every policy rate. Targets are the central banks'
    # stated inflation targets (point or midpoint).
    {"code": "CN", "name": "China", "region": "Emerging markets", "oecd": "CHN", "bis": "CN",
     "cb": "PBoC", "target": 2.0, "index": "000001.SS", "index_name": "Shanghai Composite", "fx": "USDCNY=X", "usd_base": True, "ccy": "CNY",
     "note": "Policy rate = BIS series for China (1-year loan prime rate); CPI target 'around 2%' (2025 NPC work report)"},
    {"code": "IN", "name": "India", "region": "Emerging markets", "oecd": "IND", "bis": "IN",
     "cb": "RBI", "target": 4.0, "index": "^NSEI", "index_name": "Nifty 50", "fx": "USDINR=X", "usd_base": True, "ccy": "INR"},
    {"code": "BR", "name": "Brazil", "region": "Emerging markets", "oecd": "BRA", "bis": "BR",
     "cb": "BCB", "target": 3.0, "index": "^BVSP", "index_name": "Ibovespa", "fx": "USDBRL=X", "usd_base": True, "ccy": "BRL"},
    {"code": "MX", "name": "Mexico", "region": "Emerging markets", "oecd": "MEX", "bis": "MX",
     "cb": "Banxico", "target": 3.0, "index": "^MXX", "index_name": "S&P/BMV IPC", "fx": "USDMXN=X", "usd_base": True, "ccy": "MXN"},
    {"code": "ID", "name": "Indonesia", "region": "Emerging markets", "oecd": "IDN", "bis": "ID",
     "cb": "BI", "target": 2.5, "index": "^JKSE", "index_name": "Jakarta Composite", "fx": "USDIDR=X", "usd_base": True, "ccy": "IDR"},
    {"code": "ZA", "name": "South Africa", "region": "Emerging markets", "oecd": "ZAF", "bis": "ZA",
     "cb": "SARB", "target": 3.0, "index": "^J203.JO", "index_name": "JSE All Share", "fx": "USDZAR=X", "usd_base": True, "ccy": "ZAR"},
    {"code": "TR", "name": "Turkey", "region": "Emerging markets", "oecd": "TUR", "bis": "TR",
     "cb": "CBRT", "target": 5.0, "index": "XU100.IS", "index_name": "BIST 100", "fx": "USDTRY=X", "usd_base": True, "ccy": "TRY"},
]
REGIONS = ("Americas", "Europe", "Asia-Pacific", "Emerging markets")
# Long-run potential growth (% y/y), used only to label a growth quadrant. Round, consensus-
# style figures — an assumption shown with the result, not a measured value.
TREND_GROWTH = {"US": 2.0, "CA": 1.8, "EA": 1.2, "DE": 1.0, "FR": 1.1, "IT": 0.7, "ES": 1.7, "NL": 1.4,
                "GB": 1.4, "CH": 1.6, "SE": 1.9, "NO": 1.6, "JP": 0.6, "AU": 2.4, "NZ": 2.2, "KR": 2.0,
                "CN": 4.5, "IN": 6.5, "BR": 2.0, "MX": 2.0, "ID": 5.0, "ZA": 1.0, "TR": 3.5}


# ── HTTP + cache ─────────────────────────────────────────────────────────────
def _get(url: str, params: Optional[dict] = None, headers: Optional[dict] = None, timeout: float = 60):
    import requests
    r = requests.get(url, params=params, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r


def _cached(name: str, fetch, ttl: float = _TTL) -> Tuple[Any, Dict]:
    """(payload, meta) — fresh from disk cache, else fetched, else the last good copy."""
    from api.handlers.macro_inputs import _disk_load, _disk_save
    # Test-only fault injection (isolated acceptance runs): MACRO_FAULT_INJECT="gdp,rates" makes those sources fail
    # here, without contacting any provider, so the stale-copy path can be exercised. Inert when unset.
    injected = name.split("_")[0] in {x.strip() for x in os.environ.get("MACRO_FAULT_INJECT", "").split(",") if x.strip()}
    fresh = None if injected else _disk_load(f"gm_{name}", max_age=ttl)
    if fresh is not None:
        return fresh.get("data"), {"source_status": "ok", "fetched_at": fresh.get("fetched_at")}
    try:
        if injected:
            raise RuntimeError("injected fault (MACRO_FAULT_INJECT)")
        data = fetch()
        _disk_save(f"gm_{name}", {"data": data, "fetched_at": time.time()})
        return data, {"source_status": "ok", "fetched_at": time.time()}
    except Exception as e:
        logger.warning("[global_macro] %s fetch failed: %s", name, e)
        stale = _disk_load(f"gm_{name}")
        if stale is not None:
            return stale.get("data"), {"source_status": "stale-cache", "fetched_at": stale.get("fetched_at"),
                                       "error": str(e)[:120]}
        return None, {"source_status": "unavailable", "error": str(e)[:120]}


def _oecd(flow: str, key: str, start: str) -> List[Dict]:
    r = _get(f"{OECD}/{flow}/{key}", {"startPeriod": start, "dimensionAtObservation": "AllDimensions"},
             headers=_CSV, timeout=120)
    return list(csv.DictReader(io.StringIO(r.text)))


def _bis_policy(codes: List[str], start: str) -> Dict[str, List[Tuple[str, float]]]:
    r = _get(f"{BIS}/D.{'+'.join(codes)}", {"startPeriod": start, "format": "csv"}, timeout=120)
    out: Dict[str, List[Tuple[str, float]]] = {}
    for row in csv.DictReader(io.StringIO(r.text)):
        try:
            v = float(row["OBS_VALUE"])
        except (KeyError, ValueError):
            continue
        if v == v:                                   # BIS sends literal NaN for some days
            out.setdefault(row["REF_AREA"], []).append((row["TIME_PERIOD"], v))
    return out


def _eurostat(dataset: str, params: Dict[str, str]) -> Dict[str, float]:
    r = _get(f"{EUROSTAT}/{dataset}", {**params, "format": "JSON", "lang": "EN"})
    j = r.json()
    idx = j.get("dimension", {}).get("time", {}).get("category", {}).get("index", {})
    inv = {v: k for k, v in idx.items()}
    return {inv[int(k)]: float(v) for k, v in (j.get("value") or {}).items() if int(k) in inv}


def _eurostat_geos(dataset: str, params: Dict[str, str]) -> Dict[str, Dict[str, float]]:
    """{geo: {period: value}} for every geo a JSON-stat query returns (one series per geo)."""
    j = _get(f"{EUROSTAT}/{dataset}", {**params, "format": "JSON", "lang": "EN"}).json()
    dims = j["dimension"]
    geo = {v: k for k, v in dims["geo"]["category"]["index"].items()}
    tim = {v: k for k, v in dims["time"]["category"]["index"].items()}
    nt = len(tim)
    out: Dict[str, Dict[str, float]] = {}
    for k, v in (j.get("value") or {}).items():
        i = int(k)
        if v is not None:
            out.setdefault(geo[i // nt], {})[tim[i % nt]] = float(v)
    return out


def _boc_core() -> Dict[str, float]:
    """Bank of Canada CPI-trim (its preferred core measure), % y/y, {YYYY-MM: value}."""
    j = _get("https://www.bankofcanada.ca/valet/observations/CPI_TRIM/json", {"recent": 30}).json()
    return {o["d"][:7]: float(o["CPI_TRIM"]["v"]) for o in j.get("observations", [])
            if (o.get("CPI_TRIM") or {}).get("v") not in (None, "")}


def _ibge_unemployment() -> Dict[str, float]:
    """Brazil unemployment (IBGE PNAD Contínua, rolling three months, 14+), {YYYY-MM of the quarter's last month: %}."""
    rows = _get("https://apisidra.ibge.gov.br/values/t/6381/n1/all/v/4099/p/last%2030").json()[1:]
    return {f"{r['D3C'][:4]}-{r['D3C'][4:6]}": float(r["V"]) for r in rows if r.get("V") not in (None, "", "...", "-")}


# Wage growth: (data key, source, measure) per economy; Eurostat's labour cost index for the euro area and members.
EUROSTAT_WAGES = {"EA": ("EA21", "EA20", "EA"), "DE": ("DE",), "FR": ("FR",), "IT": ("IT",), "ES": ("ES",), "NL": ("NL",),
                  "SE": ("SE",), "NO": ("NO",)}


def wage_source(code: str, data: Dict[str, Any], us_wages: Optional[Dict[str, float]] = None
                ) -> Optional[Tuple[Dict[str, float], str, str]]:
    """({period: wage growth y/y}, source, measure) for an economy, or None. Pure."""
    if code == "US" and us_wages:
        return us_wages, "Atlanta Fed Wage Growth Tracker (FRED)", "Median hourly wage growth of individuals, 3-month average"
    if code == "GB" and data.get("wages_gb"):
        return data["wages_gb"], "ONS (KAI9)", "Average weekly earnings, regular pay, 3-month average"
    if code == "CA" and data.get("wages_ca"):
        return data["wages_ca"], "Statistics Canada (LFS)", "Average hourly wage, all employees 15+ (not seasonally adjusted)"
    if code == "AU" and data.get("wages_au"):
        return data["wages_au"], "ABS Wage Price Index", "Hourly rates of pay excl. bonuses, all sectors (SA)"
    candidates = [(max(pts), pts) for g in EUROSTAT_WAGES.get(code, ()) if (pts := (data.get("wages_eu") or {}).get(g))]
    if candidates:                                    # euro area: whichever aggregate (EA21/EA20/EA) is most recent
        return max(candidates, key=lambda c: c[0])[1], "Eurostat labour cost index (lc_lci_r2_q)", \
            "Hourly wages and salaries, business economy (calendar adjusted)"
    return None


# Economies outside the OECD feeds that get headline CPI, unemployment and GDP from their own statistics office.
NATIONAL = {"HK": ("hk_stats", "Census and Statistics Department"), "SG": ("sg_stats", "SingStat")}

# Core inflation: which source each economy's core measure comes from (first match wins).
EUROSTAT_CORE = {"EA": "EA", "DE": "DE", "FR": "FR", "IT": "IT", "ES": "ES", "NL": "NL", "SE": "SE", "NO": "NO",
                 "CH": "CH", "TR": "TR"}


def core_cpi_source(code: str, oecd: Optional[str], data: Dict[str, Any],
                    us_core: Optional[Dict[str, float]] = None) -> Optional[Tuple[Dict[str, float], str, str]]:
    """({YYYY-MM: core y/y}, source, measure) for an economy, or None. Pure: picks from already-fetched data."""
    if code == "US" and us_core:
        return us_core, "FRED CPILFESL (SA)", "CPI-U less food and energy"
    if code == "JP" and (data.get("core_jp") or {}).get("core_core"):
        return data["core_jp"]["core_core"], "Statistics Bureau of Japan (e-Stat)", "CPI less fresh food and energy (core-core)"
    if code == "BR" and data.get("core_br"):
        return data["core_br"], "Banco Central do Brasil (SGS 4466)", "IPCA-MS, trimmed-mean core (smoothed), 12-month"
    if code == "CN" and (data.get("cn_nbs") or {}).get("core_cpi"):
        return data["cn_nbs"]["core_cpi"], "National Bureau of Statistics (press release)", "CPI excluding food and energy"
    if code == "HK" and (data.get("hk_stats") or {}).get("core"):
        return data["hk_stats"]["core"], "Census and Statistics Department", "Underlying composite CPI (netting out one-off relief measures)"
    if code == "SG" and (data.get("sg_stats") or {}).get("core"):
        return data["sg_stats"]["core"], "SingStat (MAS core inflation)", "MAS core inflation (excl. accommodation and private transport)"
    if code == "CA" and data.get("core_ca"):
        return data["core_ca"], "Bank of Canada (Valet CPI_TRIM)", "CPI-trim (Bank of Canada preferred core)"
    geo = EUROSTAT_CORE.get(code)
    if geo and (data.get("core_eu") or {}).get(geo):
        return data["core_eu"][geo], "Eurostat HICP (prc_hicp_minr)", "HICP excl. energy, food, alcohol & tobacco"
    if oecd:
        pts = {r["TIME_PERIOD"]: float(r["OBS_VALUE"]) for r in (data.get("core_oecd") or [])
               if r.get("REF_AREA") == oecd and r.get("OBS_VALUE") not in (None, "", "NaN") and "-Q" not in r.get("TIME_PERIOD", "")}
        if pts:
            return pts, "OECD", "CPI excl. food and energy (national)"
    return None


def _ns():
    from api.marketdata import national_stats
    return national_stats


def _areas(key: str = "oecd") -> str:
    return "+".join(sorted({e.get(key) or e.get("oecd") for e in ECONOMIES if e.get("oecd")}))


# ── Fetch every source (blocking; run in a thread) ───────────────────────────
def _fetch_all(today: date) -> Dict[str, Any]:
    y2 = (today - timedelta(days=760)).isoformat()
    m_start = f"{today.year - 1}-{today.month:02d}"
    q_start = f"{today.year - 2}-Q1"
    areas, areas_fin = _areas(), _areas("oecd_fin")
    jobs = {
        "policy": lambda: _bis_policy(sorted({e["bis"] for e in ECONOMIES if e["bis"]}), y2),
        "cpi18": lambda: _oecd("OECD.SDD.TPS,DSD_PRICES_COICOP2018@DF_PRICES_C2018_ALL,1.0",
                               f"{areas}.M+Q.N+HICP.CPI.PA...GY", m_start),
        "cpi99": lambda: _oecd("OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0",
                               f"{areas}.M+Q.N.CPI.PA._T.N.GY", m_start),
        "unemp": lambda: _oecd("OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,1.0",
                               f"{areas}.UNE_LF_M.PT_LF_SUB._Z.Y._T.Y_GE15._Z.M+Q", m_start),
        "gdp": lambda: _oecd("OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD,1.1",
                             f"Q..{areas}...B1GQ......GY+G1.", q_start),
        "rates": lambda: _oecd("OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0", f"{areas_fin}.M.IRLT+IR3TIB.PA.....", m_start),
        "core_eu": lambda: _eurostat_geos("prc_hicp_minr", {"coicop18": "TOT_X_NRG_FOOD", "unit": "RCH_A",
                                                             "sinceTimePeriod": m_start}),
        "core_oecd": lambda: _oecd("OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0",
                                   f"{areas}.M.N.CPI.PA._TXCP01_NRG.N.GY", m_start),
        "core_ca": _boc_core,
        "unemp_br": _ibge_unemployment,
        "core_jp": lambda: _ns().japan_core_cpi(),
        "core_br": lambda: _ns().brazil_core_cpi(),
        "cn_nbs": lambda: _ns().china_releases(),
        "unemp_in": lambda: _ns().india_unemployment(),
        "hk_stats": lambda: _ns().hong_kong(),
        "wages_eu": lambda: _eurostat_geos("lc_lci_r2_q", {"lcstruct": "D11", "nace_r2": "B-S", "unit": "PCH_SM",
                                                            "s_adj": "CA", "sinceTimePeriod": q_start}),
        "wages_gb": lambda: _ns().uk_regular_pay(),
        "wages_ca": lambda: _ns().canada_hourly_wages(),
        "wages_au": lambda: _ns().australia_wpi(),
        "wages_ewt": lambda: _ns().ecb_wage_tracker(),
        "sg_stats": lambda: _ns().singapore(),
        "ea_gdp": lambda: {"GY": _eurostat("namq_10_gdp", {"geo": "EA20", "unit": "CLV_PCH_SM", "s_adj": "SCA",
                                                            "na_item": "B1GQ", "sinceTimePeriod": q_start}),
                           "G1": _eurostat("namq_10_gdp", {"geo": "EA20", "unit": "CLV_PCH_PRE", "s_adj": "SCA",
                                                            "na_item": "B1GQ", "sinceTimePeriod": q_start})},
    }
    # Cache key includes the economy list, so adding a country refetches instead of serving a
    # cached response that lacks it for up to the cache TTL.
    import hashlib
    tag = hashlib.sha1(",".join(e["code"] for e in ECONOMIES).encode()).hexdigest()[:8]
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {k: pool.submit(_cached, f"{k}_{tag}", fn) for k, fn in jobs.items()}
        return {k: f.result() for k, f in futures.items()}


# ── Release-calendar grading for each value ──────────────────────────────────
# (frequency, publication lag after the period ends, grace) for the international sources.
_CAL = {"wage_m": ("M", 45, 30), "wage_q": ("Q", 75, 30), "policy": ("D", 3, 5), "cpi": ("M", 20, 25), "cpi_q": ("Q", 30, 20), "unemp": ("M", 35, 30),
        "unemp_q": ("Q", 60, 30), "gdp": ("Q", 60, 30), "rate_m": ("M", 10, 20)}


def _grade(kind: str, period: Optional[str], today: date) -> Dict:
    from api.release_calendar import SeriesSpec, assess
    if not period:
        return {"state": "UNAVAILABLE", "status": "UNKNOWN"}
    freq, lag, grace = _CAL[kind]
    spec = SeriesSpec(kind, kind, kind, freq, lag, grace, "Global")
    a = assess(spec, date.fromisoformat(period_date(period)), today)
    return {"state": a["state"], "status": a["status"], "next_expected_release": a["next_expected_release"]}


# Unit contract of every cell (api/macro_units.py). OECD CPI is not seasonally adjusted; the US FRED CPI is.
_DESC = {
    "cpi": ("pct_change", "yoy", "nsa"), "cpi_us": ("pct_change", "yoy", "sa"),
    "unemp": ("pct", "level", "sa"), "wage": ("pct_change", "yoy", "sa"), "gdp": ("pct_change", "yoy", "sa"), "rate": ("pct", "level", "n/a"),
}


def _desc(key: str, measure: Optional[str] = None) -> Dict:
    from api.macro_units import descriptor
    units, transformation, adjustment = _DESC[key]
    return descriptor(units, transformation, adjustment, basis="real" if key == "gdp" else "nominal", measure=measure)


def latest_common(a: List[Dict[str, Any]], b: List[Dict[str, Any]], max_lag: int = 3):
    """(period, value_a, value_b) at the latest month both histories have, provided it is within `max_lag` months of
    the newer series' latest month (a stale side is not paired with a current one); else None."""
    monthly = re.compile(r"^\d{4}-\d{2}$")
    va = {p["period"]: p["value"] for p in a if p.get("value") is not None and monthly.match(str(p.get("period")))}
    vb = {p["period"]: p["value"] for p in b if p.get("value") is not None and monthly.match(str(p.get("period")))}
    common = sorted(set(va) & set(vb))
    if not common:
        return None
    newest = max(max(va), max(vb))
    months = lambda p: int(p[:4]) * 12 + int(p[5:7])                    # noqa: E731
    if months(newest) - months(common[-1]) > max_lag:
        return None
    return common[-1], va[common[-1]], vb[common[-1]]


def cpi_yoy_fallback(cell: Dict, history: List[Dict[str, Any]], released: str) -> Dict:
    """The latest month is released but its y/y can't be computed (no index a year earlier: October 2025 CPI was never
    published, 2025 shutdown). Show the latest computable y/y with its own month (`value_period`) and say why, so the
    real policy rate, inflation gap and quadrant built on it aren't all blanked (§130). Changes `cell` in place."""
    if cell.get("value") is not None or not history:
        return cell
    fb = history[-1]
    year_before = f"{int(released[:4]) - 1}{released[4:7]}"
    why = " (October 2025 was never published, 2025 shutdown)" if year_before == "2025-10" else ""
    cell.update(value=fb["value"], value_period=fb["period"],
                note=f"{released} y/y not computable: no CPI index for {year_before}{why}; showing {fb['period']}.")
    return cell


def _cell(value: Optional[float], period: Optional[str], kind: str, today: date, source: str,
          digits: int = 2, desc: Optional[Dict] = None, **extra) -> Dict:
    from api.macro_units import finite
    v = finite(value)
    return {"value": None if v is None else round(v, digits), "period": period, "source": source,
            **({"unit": desc} if desc else {}), **_grade(kind, period, today), **extra}


# ── Build the monitor ────────────────────────────────────────────────────────
def _cpi_index(rows18, rows99, measures: Optional[Dict[str, str]] = None):
    """{area: (period, value)} of headline CPI y/y. `measures` (if given) is filled with the measure each value
    came from: national CPI (METHODOLOGY N) or the EU-harmonised HICP — they are not the same index."""
    prefer = {e["oecd"]: [("METHODOLOGY", "N"), ("METHODOLOGY", "HICP")] for e in ECONOMIES if e.get("oecd")}
    tot = [r for r in (rows18 or []) if r.get("EXPENDITURE") in ("_T", "CP00", "TOTAL")]
    out = latest_by_area(tot, prefer=prefer)
    if measures is not None:
        for area, (p, v) in out.items():
            row = next((r for r in tot if r.get("REF_AREA") == area and r.get("TIME_PERIOD") == p
                        and _same(r.get("OBS_VALUE"), v)), {})
            measures[area] = "HICP" if row.get("METHODOLOGY") == "HICP" else "National CPI"
    for area, pv in latest_by_area(rows99 or []).items():        # GBR / AUS / KOR / NZL / USA
        if area not in out or period_date(pv[0]) > period_date(out[area][0]):
            out[area] = pv
            if measures is not None:
                measures[area] = "National CPI"
    return out


def month_end_history(points, months: int = 24) -> List[Dict[str, Any]]:
    """Last value of each calendar month from a dated daily series: [{"period": "YYYY-MM", "value"}], oldest first."""
    from api.macro_units import finite
    last: Dict[str, float] = {}
    for d, v in sorted(points or []):
        fv = finite(v)
        if fv is not None:
            last[str(d)[:7]] = fv
    return [{"period": k, "value": last[k]} for k in sorted(last)[-months:]]


def area_history(rows, area: str, methodology: Optional[str] = None, monthly_only: bool = True) -> List[Dict[str, Any]]:
    """Monthly observations of one OECD area (optionally one METHODOLOGY), oldest first; quarterly rows excluded so a
    history never mixes frequencies."""
    from api.macro_units import finite
    out: Dict[str, float] = {}
    for r in rows or []:
        if r.get("REF_AREA") != area or (methodology and r.get("METHODOLOGY") not in (None, methodology)):
            continue
        p = r.get("TIME_PERIOD") or ""
        if monthly_only and "-Q" in p:
            continue
        v = finite(r.get("OBS_VALUE"))
        if v is not None:
            out[p] = v
    return [{"period": k, "value": out[k]} for k in sorted(out)]


def history_like(rows, area: str, latest_period: Optional[str], months: int = 24) -> List[Dict[str, Any]]:
    """Bounded history of one area from the SAME already-filtered rows as its latest value, in the latest value's
    frequency only (monthly rows for a monthly latest, quarterly for a quarterly one) — never a mixed series."""
    if not latest_period:
        return []
    quarterly = "-Q" in latest_period
    h = [x for x in area_history(rows, area, monthly_only=False) if ("-Q" in x["period"]) == quarterly]
    return h[-months:]


def _same(raw, v: float) -> bool:
    try:
        return abs(float(raw) - v) < 1e-12
    except (TypeError, ValueError):
        return False


async def build_global_macro(today: Optional[date] = None) -> Dict[str, Any]:
    """The global macro view: growth, inflation, policy rates and markets by economy, from FRED and market data."""
    from api.handlers.macro_inputs import load_fred_series
    from api.handlers.market_handler import _fetch_dated_closes_literal

    today = today or date.today()
    raw = await asyncio.to_thread(_fetch_all, today)
    data = {k: v[0] for k, v in raw.items()}
    sources = {k: v[1] for k, v in raw.items()}

    fred = await load_fred_series(["FRBATLWGT3MMAUMHWGO", "CPIAUCSL", "CPILFESL", "DGS10", "DGS3MO", "UNRATE", "A191RL1Q225SBEA"])
    from api.macro_units import yoy_by_date
    us_wages = None
    if fred.get("FRBATLWGT3MMAUMHWGO"):
        sw = fred["FRBATLWGT3MMAUMHWGO"]
        us_wages = {d[:7]: v for d, v in zip(sw.dates, sw.values)}
    us_core = None
    if fred.get("CPILFESL"):
        lv = {d[:7]: v for d, v in zip(fred["CPILFESL"].dates, fred["CPILFESL"].values)}
        us_core = {k: round(y, 2) for k in sorted(lv) if (y := yoy_by_date(lv, k)) is not None}
    tickers = sorted({e["index"] for e in ECONOMIES} | {e["fx"] for e in ECONOMIES if e["fx"]})
    closes = dict(zip(tickers, await asyncio.gather(*[_fetch_dated_closes_literal(t) for t in tickers])))

    policy_series = data["policy"] or {}
    cpi_measures: Dict[str, str] = {}
    cpi = _cpi_index(data["cpi18"], data["cpi99"], cpi_measures)
    unemp = latest_by_area(data["unemp"] or [])
    gdp_rows = data["gdp"] or []
    gdp_yy = latest_by_area([r for r in gdp_rows if r.get("TRANSFORMATION") == "GY"])
    gdp_qq = latest_by_area([r for r in gdp_rows if r.get("TRANSFORMATION") == "G1"])
    rate_rows = data["rates"] or []
    ten = latest_by_area([r for r in rate_rows if r.get("MEASURE") == "IRLT"])
    three = latest_by_area([r for r in rate_rows if r.get("MEASURE") == "IR3TIB"])
    ea = data["ea_gdp"] or {}

    us_policy = policy_stats(policy_series.get("US", []), today)
    ytd_start = f"{today.year - 1}-12-31"
    m1_start = (today - timedelta(days=30)).isoformat()
    rows = []
    for e in ECONOMIES:
        o, of = e.get("oecd"), e.get("oecd_fin") or e.get("oecd")
        row: Dict[str, Any] = {k: e.get(k) for k in ("code", "name", "region", "cb", "target", "ccy", "note")}

        # Policy rate (BIS daily)
        pol = policy_stats(policy_series.get(e["bis"], []), today) if e["bis"] else {"available": False}
        row["policy"] = ({**pol, **_grade("policy", pol["as_of"], today), "source": "BIS"} if pol.get("available")
                         else {"available": False, "reason": e.get("note") or "no policy-rate series"})
        row["history"] = {"policy": month_end_history(policy_series.get(e["bis"], [])) if e["bis"] else [],
                          "policy_unit": "% (level, month-end)", "cpi": [], "cpi_unit": "% y/y"}

        # CPI y/y
        if e["code"] == "US" and fred.get("CPIAUCSL"):
            s = fred["CPIAUCSL"]
            # Match the same month a year earlier BY DATE: FRED has no Oct-2025 CPI (not
            # published during the 2025 shutdown), so counting back 12 rows spans 13 months.
            last = s.latest_date
            prior = f"{int(last[:4]) - 1}{last[4:]}"
            base = dict(zip(s.dates, s.values)).get(prior)
            yoy = (s.latest / base - 1) * 100 if base else None
            from api.macro_units import yoy_by_date
            lv = {d[:7]: v for d, v in zip(s.dates, s.values)}
            row["history"]["cpi"] = [{"period": k, "value": round(y, 2)} for k in sorted(lv)[-24:]
                                     if (y := yoy_by_date(lv, k)) is not None]
            row["cpi"] = _cell(yoy, s.latest_date[:7], "cpi", today, "FRED CPIAUCSL (SA)",
                              desc=_desc("cpi_us", "National CPI (CPI-U)"))
            cpi_yoy_fallback(row["cpi"], row["history"]["cpi"], s.latest_date[:7])
        elif o and o in cpi:
            p, v = cpi[o]
            meas = cpi_measures.get(o, "National CPI")
            tot = [r for r in (data["cpi18"] or []) if r.get("EXPENDITURE") in ("_T", "CP00", "TOTAL")]
            hist = area_history(tot, o, "HICP" if meas == "HICP" else "N") or area_history(data["cpi99"] or [], o)
            row["history"]["cpi"] = hist
            row["cpi"] = _cell(v, p, "cpi_q" if "-Q" in p else "cpi", today, "OECD",
                              desc=_desc("cpi", cpi_measures.get(o, "National CPI")))
        elif e["code"] in NATIONAL and (data.get(NATIONAL[e["code"]][0]) or {}).get("cpi"):
            key, src_n = NATIONAL[e["code"]]
            pts = data[key]["cpi"]
            p = max(pts)
            row["cpi"] = _cell(pts[p], p, "cpi", today, src_n, desc=_desc("cpi", "National CPI (composite / all items)"))
            row["history"]["cpi"] = [{"period": k, "value": pts[k]} for k in sorted(pts)[-24:]]
        else:
            row["cpi"] = _cell(None, None, "cpi", today, "—", desc=_desc("cpi"))

        # Core CPI y/y (each economy's own core definition; the measure is stated on the cell)
        core = core_cpi_source(e["code"], o, data, us_core)
        if core:
            pts, src, measure = core
            p = max(pts)
            row["core_cpi"] = _cell(pts[p], p, "cpi", today, src,
                                    desc=_desc("cpi_us" if e["code"] == "US" else "cpi", measure))
            row["history"]["core_cpi"] = [{"period": k, "value": round(pts[k], 2)} for k in sorted(pts)[-24:]]
            released = fred["CPILFESL"].latest_date[:7] if e["code"] == "US" and fred.get("CPILFESL") else None
            if released and released > p:      # released, but its y/y needs the never-published Oct-2025 index
                row["core_cpi"] = cpi_yoy_fallback(
                    _cell(None, released, "cpi", today, src, desc=_desc("cpi_us", measure)),
                    row["history"]["core_cpi"], released)
        else:
            row["core_cpi"] = _cell(None, None, "cpi", today, "—", desc=_desc("cpi"))

        # Unemployment
        national_unemp = {
            "BR": (data.get("unemp_br"), "IBGE PNAD Contínua", "National definition (IBGE, 14+, rolling three months)"),
            "CN": ((data.get("cn_nbs") or {}).get("unemployment"), "National Bureau of Statistics (press release)",
                   "Urban surveyed unemployment rate (NBS)"),
            "IN": (data.get("unemp_in"), "MoSPI PLFS", "PLFS current weekly status, 15+, rural + urban"),
            "HK": ((data.get("hk_stats") or {}).get("unemployment"), "Census and Statistics Department",
                   "Seasonally adjusted, three-month moving period (dated by its last month)"),
            "SG": ((data.get("sg_stats") or {}).get("unemployment"), "SingStat", "Overall unemployment rate, seasonally adjusted"),
        }.get(e["code"])
        if national_unemp and national_unemp[0]:
            ub, src_u, meas_u = national_unemp
            p = max(ub)
            row["unemployment"] = _cell(ub[p], p, "unemp_q" if "-Q" in p else "unemp", today, src_u, 1, desc=_desc("unemp", meas_u))
            row["history"]["unemployment"] = [{"period": k, "value": ub[k]} for k in sorted(ub)[-24:]]
        elif e["code"] == "US" and fred.get("UNRATE"):
            s_ = fred["UNRATE"]
            row["unemployment"] = _cell(s_.latest, s_.latest_date[:7], "unemp", today, "FRED UNRATE", 1,
                                       desc=_desc("unemp", "National definition (BLS CPS, 16+)"))
            row["history"]["unemployment"] = [{"period": d[:7], "value": v} for d, v in zip(s_.dates, s_.values)
                                              if v is not None and v == v][-24:]
        elif o and o in unemp:
            p, v = unemp[o]
            row["unemployment"] = _cell(v, p, "unemp_q" if "-Q" in p else "unemp", today, "OECD harmonised", 1,
                                       desc=_desc("unemp", "OECD harmonised (ILO, 15+)"))
            row["history"]["unemployment"] = history_like(data["unemp"], o, p)
        else:
            row["unemployment"] = _cell(None, None, "unemp", today, "—", desc=_desc("unemp"))

        # Wage growth y/y (each economy's own measure, stated on the value)
        w = wage_source(e["code"], data, us_wages)
        if w:
            pts, src_w, meas_w = w
            p = max(pts)
            row["wages"] = _cell(pts[p], p, "wage_q" if "-Q" in p else "wage_m", today, src_w, 1, desc=_desc("wage", meas_w))
            row["history"]["wages"] = [{"period": k, "value": round(pts[k], 2)} for k in sorted(pts)[-24:]]
            if e["code"] == "EA" and data.get("wages_ewt"):
                fwd = sorted(k for k in data["wages_ewt"] if k > p)
                if fwd:
                    row["wages"]["note"] = (f"ECB wage tracker (negotiated wages, signed agreements): {data['wages_ewt'][fwd[0]]:.1f}% "
                                            f"y/y for {fwd[0]}, {data['wages_ewt'][fwd[-1]]:.1f}% for {fwd[-1]}")
        else:
            row["wages"] = _cell(None, None, "wage_m", today, "—", desc=_desc("wage"))

        # Real GDP growth
        if e["code"] == "EA" and ea.get("GY"):
            p = max(ea["GY"])
            row["gdp"] = _cell(ea["GY"][p], p, "gdp", today, "Eurostat", 1, qoq=ea.get("G1", {}).get(p),
                              desc=_desc("gdp", "Real GDP, chain-linked volumes (EA20)"))
            row["history"]["gdp"] = [{"period": k, "value": ea["GY"][k]} for k in sorted(ea["GY"])][-8:]
        elif e["code"] in NATIONAL and (data.get(NATIONAL[e["code"]][0]) or {}).get("gdp"):
            key, src_n = NATIONAL[e["code"]]
            g = data[key]["gdp"]
            p = max(g)
            row["gdp"] = _cell(g[p], p, "gdp", today, src_n, 1, qoq=(data[key].get("gdp_qoq") or {}).get(p),
                              desc=_desc("gdp", "Real GDP, chained volumes (national accounts)"))
            row["history"]["gdp"] = [{"period": k, "value": g[k]} for k in sorted(g)[-8:]]
        elif o and o in gdp_yy:
            p, v = gdp_yy[o]
            row["gdp"] = _cell(v, p, "gdp", today, "OECD", 1, qoq=round(gdp_qq[o][1], 2) if o in gdp_qq else None,
                              desc=_desc("gdp", "Real GDP (OECD quarterly national accounts)"))
            row["history"]["gdp"] = history_like([r for r in gdp_rows if r.get("TRANSFORMATION") == "GY"], o, p, 8)
        else:
            row["gdp"] = _cell(None, None, "gdp", today, "—", desc=_desc("gdp"))

        # 10Y and 3M (monthly averages, comparable across countries); US also live daily.
        row["ten_year"] = _cell(ten[of][1], ten[of][0], "rate_m", today, "OECD monthly avg",
                                desc=_desc("rate", "Long-term government bond yield, monthly average")) if of in ten \
            else _cell(None, None, "rate_m", today, "—", desc=_desc("rate"))
        row["three_month"] = _cell(three[of][1], three[of][0], "rate_m", today, "OECD monthly avg",
                                   desc=_desc("rate", "3-month interbank rate, monthly average")) if of in three \
            else _cell(None, None, "rate_m", today, "—", desc=_desc("rate"))
        row["history"]["ten_year"] = history_like([r for r in rate_rows if r.get("MEASURE") == "IRLT"], of, row["ten_year"]["period"])
        row["history"]["three_month"] = history_like([r for r in rate_rows if r.get("MEASURE") == "IR3TIB"], of, row["three_month"]["period"])
        row["history_window"] = {"monthly_from": f"{today.year - 1}-{today.month:02d}", "quarterly_from": f"{today.year - 2}-Q1",
                                 "note": "Bounded history from the same source query (same definition, units and adjustment) "
                                         "as the latest value; FRED for US unemployment."}
        if e["code"] == "US" and fred.get("DGS10"):
            row["ten_year_live"] = {"value": fred["DGS10"].latest, "date": fred["DGS10"].latest_date, "source": "FRED DGS10"}

        # Derived
        pv, cv = row["policy"].get("rate"), row["cpi"]["value"]
        row["real_policy_rate"] = None if pv is None or cv is None else round(pv - cv, 2)
        # Ex-post real rate: today's policy rate less the LATEST published CPI y/y (a past period), not expected
        # inflation over the policy horizon.
        row["real_policy_rate_basis"] = (None if row["real_policy_rate"] is None else
                                         f"policy rate as of {row['policy'].get('as_of')} minus CPI y/y for {row['cpi'].get('value_period') or row['cpi']['period']}")
        row["policy_vs_fed_bp"] = (None if pv is None or not us_policy.get("available")
                                   else round((pv - us_policy["rate"]) * 100))
        row["inflation_gap"] = None if cv is None or e.get("target") is None else round(cv - e["target"], 2)
        # spreads at the latest month both series have (same month only; never pairing a stale side), not only when
        # their latest months happen to coincide: DE's 10-year was November and its 3-month October, so both cells
        # were blank although October has both (§131)
        us_ten_hist = history_like([r for r in rate_rows if r.get("MEASURE") == "IRLT"], "USA", (ten.get("USA") or (None,))[0])
        vs = latest_common(row["history"].get("ten_year") or [], us_ten_hist) if e["code"] != "US" else None
        row["ten_year_vs_us_bp"] = round((vs[1] - vs[2]) * 100) if vs else None
        row["ten_year_vs_us_period"] = vs[0] if vs else None
        row["trend_growth"] = TREND_GROWTH.get(e["code"])
        row["quadrant"] = macro_quadrant(row["gdp"]["value"], cv, row["trend_growth"], e.get("target"))
        cv_ = latest_common(row["history"].get("ten_year") or [], row["history"].get("three_month") or [])
        row["curve_bp"] = round((cv_[1] - cv_[2]) * 100) if cv_ else None
        row["curve_period"] = cv_[0] if cv_ else None

        # Markets: local and USD returns
        eq, fx = closes.get(e["index"]) or {}, closes.get(e["fx"]) or {} if e["fx"] else {}
        ccy_1m = currency_return(fx, m1_start, e.get("usd_base", False)) if e["fx"] else 0.0
        ccy_ytd = currency_return(fx, ytd_start, e.get("usd_base", False)) if e["fx"] else 0.0
        eq_1m, eq_ytd = period_return(eq, m1_start), period_return(eq, ytd_start)
        days = sorted(eq)
        row["equity"] = {
            "index": e["index_name"], "ticker": e["index"],
            "level": round(eq[days[-1]], 2) if days else None, "as_of": days[-1] if days else None,
            "change_1d": round((eq[days[-1]] / eq[days[-2]] - 1) * 100, 2) if len(days) > 1 else None,
            "return_1m": _pct(eq_1m), "return_ytd": _pct(eq_ytd),
            "return_ytd_usd": _pct(in_usd(eq_ytd, ccy_ytd)),
        }
        fdays = sorted(fx)
        row["fx"] = None if not e["fx"] else {
            "pair": e["fx"].replace("=X", ""), "spot": round(fx[fdays[-1]], 4) if fdays else None,
            "as_of": fdays[-1] if fdays else None,
            "ccy_vs_usd_1m": _pct(ccy_1m), "ccy_vs_usd_ytd": _pct(ccy_ytd),
        }
        rows.append(row)

    # A value taken from a source that failed this time (served from its last good copy) is marked retained, with the
    # copy's original fetch time — it must not read as freshly retrieved.
    _src_of = {"wages": ("wages_eu", "wages_gb", "wages_ca", "wages_au"), "cpi": ("cpi18", "cpi99"), "unemployment": ("unemp",), "core_cpi": ("core_eu", "core_oecd", "core_ca"), "gdp": ("gdp", "ea_gdp"),
               "ten_year": ("rates",), "three_month": ("rates",)}
    for row in rows:
        for field, keys in _src_of.items():
            cell = row.get(field) or {}
            if cell.get("value") is None or cell.get("source") in ("FRED CPIAUCSL (SA)", "FRED UNRATE", "FRED CPILFESL (SA)"):
                continue
            keys = ("ea_gdp",) if (field == "gdp" and row["code"] == "EA") else keys
            if field == "wages":
                keys = {"Eurostat labour cost index (lc_lci_r2_q)": ("wages_eu",), "ONS (KAI9)": ("wages_gb",),
                        "Statistics Canada (LFS)": ("wages_ca",), "ABS Wage Price Index": ("wages_au",)}.get(cell.get("source"), ())
            if field == "core_cpi":
                keys = {"Eurostat HICP (prc_hicp_minr)": ("core_eu",), "OECD": ("core_oecd",),
                        "Statistics Bureau of Japan (e-Stat)": ("core_jp",), "Banco Central do Brasil (SGS 4466)": ("core_br",),
                        "National Bureau of Statistics (press release)": ("cn_nbs",)}.get(cell.get("source"), ("core_ca",))
            if field == "unemployment" and row["code"] in ("BR", "CN", "IN", "HK", "SG"):
                keys = {"BR": ("unemp_br",), "CN": ("cn_nbs",), "IN": ("unemp_in",), "HK": ("hk_stats",), "SG": ("sg_stats",)}[row["code"]]
            if row["code"] in NATIONAL and field in ("cpi", "gdp", "core_cpi"):
                keys = (NATIONAL[row["code"]][0],)
            bad = [(k, sources.get(k) or {}) for k in keys if (sources.get(k) or {}).get("source_status") != "ok"]
            if bad:
                k, meta = bad[0]
                cell["retained"] = {"source": k, "source_status": meta.get("source_status"), "fetched_at": meta.get("fetched_at"),
                                    "reason": meta.get("error")}
        if row["policy"].get("available") and (sources.get("policy") or {}).get("source_status") != "ok":
            row["policy"]["retained"] = {"source": "policy", **{k: (sources.get("policy") or {}).get(k) for k in ("source_status", "fetched_at")}}

    moves = recent_moves({e["cb"]: policy_series.get(e["bis"], []) for e in ECONOMIES
                          if e["bis"] and e["code"] in ("US", "EA", "GB", "CH", "SE", "NO", "JP", "AU", "NZ", "CA", "KR", "HK")},
                         since=(today - timedelta(days=120)).isoformat())
    return {
        "available": any(r["policy"].get("available") for r in rows),
        "as_of": today.isoformat(),
        "regions": list(REGIONS),
        "economies": rows,
        "recent_policy_moves": moves,
        "sources": sources,
        "definitions": DEFINITIONS,
        "coverage": _coverage(rows),
        "notes": ["10Y/3M are OECD monthly averages so cross-country spreads compare the same month; "
                  "the US latest daily 10Y close is shown separately.",
                  "Quadrant = real GDP growth vs an assumed trend rate (shown) and CPI vs the "
                  "central bank's target (+0.5pp band).",
                  "Equity USD returns combine the local index with the currency's move vs USD.",
                  "Each value is graded against its release calendar (CURRENT / DUE / LATE / MISSING)."],
    }


# What each column measures and why cross-country comparisons need care.
DEFINITIONS = {
    "cpi": "Headline CPI, % y/y. OECD values are not seasonally adjusted; the US value is FRED CPI-U (SA). Euro-area "
           "members report the EU-harmonised HICP where no national CPI is published — HICP and national CPI differ "
           "in coverage (e.g. owner-occupied housing). Australia and New Zealand publish quarterly.",
    "core_cpi": "Core inflation, % y/y, each economy's own published core measure (stated per value): US CPI less food "
                "and energy (SA); Canada CPI-trim (Bank of Canada); European economies and Turkey HICP excluding energy, "
                "food, alcohol and tobacco (Eurostat); Japan CPI less fresh food and energy (Statistics Bureau); China CPI "
                "excluding food and energy (NBS); Brazil IPCA-MS trimmed-mean core (BCB); others OECD CPI excluding food "
                "and energy. Definitions differ across sources, so compare levels with care. India publishes no official "
                "core measure; Mexico (INEGI/Banxico) and Indonesia (BPS) need a registered API key.",
    "unemployment": "Unemployment rate, % of labour force. OECD harmonised (ILO definition, 15+) except the US "
                    "(BLS CPS, 16+), Brazil (IBGE PNAD Contínua, 14+, rolling three months, dated by the last month), "
                    "China (NBS urban surveyed rate) and India (MoSPI PLFS, current weekly status, 15+). Some economies "
                    "publish quarterly.",
    "wages": "Wage growth, % y/y, each economy's own measure (stated per value): US Atlanta Fed median wage tracker; UK "
             "regular average weekly earnings; Canada LFS average hourly wage; Australia Wage Price Index; euro area and "
             "members Eurostat hourly wages and salaries (labour cost index, quarterly). Measures differ (individual "
             "median vs average vs fixed-basket index), so compare direction more than level. Japan and the emerging "
             "markets have no free current machine-readable wage series here.",
    "gdp": "Real GDP growth, % y/y (same quarter a year earlier), seasonally adjusted. The q/q figure in the tooltip "
           "is NOT annualised; the US GDP nowcast elsewhere in the app IS annualised (q/q saar) — do not compare them.",
    "policy": "Central-bank policy rate (BIS WS_CBPOL, daily). Definitions differ (target range midpoint/upper bound, "
              "deposit facility, repo rate). Rates in % level; moves in basis points.",
    "ten_year": "Long-term (10-year) government bond yield, OECD monthly average, % level.",
    "three_month": "3-month interbank / money-market rate, OECD monthly average, % level.",
    "real_policy_rate": "Ex-post: policy rate minus the latest published CPI y/y (a past period), in percentage points.",
    "equity_usd": "Common-currency return = (1 + local return)(1 + currency return vs USD) − 1.",
}


def _coverage(rows: List[Dict]) -> Dict[str, Any]:
    """Which economies lack which indicators — shown, never filled from another source."""
    fields = ("policy", "cpi", "core_cpi", "unemployment", "wages", "gdp", "ten_year", "three_month")
    missing = {}
    for r in rows:
        gaps = [f for f in fields if not ((r.get(f) or {}).get("available") if f == "policy" else (r.get(f) or {}).get("value") is not None)]
        if gaps:
            missing[r["code"]] = gaps
    return {"economies": len(rows), "indicators": list(fields), "missing": missing,
            "unsupported_note": "Economies outside this list (e.g. Russia, Saudi Arabia, Argentina) are not covered by "
                                "the free official sources used here."}


def _pct(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(x * 100, 2)
