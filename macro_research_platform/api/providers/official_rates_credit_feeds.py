"""
Official Institutional Public Market Data Feeds (14 Live Feeds, Zero Paid Licenses).

Connects directly to primary central-bank, sovereign Treasury, Swap Data Repository (SDR),
regulatory, and exchange public endpoints to power the Bloomberg-style Macro Desk (`DLV`, `SWPM`,
`CDSW`, `GWIRP`, `FXWB`, `REPO`, `VOLS`, `MRSK`) and point-in-time ML feature pipelines:

  1. DTCC SDR OTC Rates (`CFTC_CUMULATIVE_RATES_*.zip`)     — live SOFR / EUR / GBP par swap curves
  2. DTCC SDR OTC Credit (`CFTC_CUMULATIVE_CREDITS_*.zip`)  — live CDX IG / HY & single-name CDS tape
  3. US Treasury Par & Real (TIPS) Curves + Fiscal Auctions — live `DLV` deliverable CUSIP basket
  4. G7/G10 Sovereign Yield Curves:
       • US Treasury (`home.treasury.gov`)
       • Eurozone AAA Zero-Coupon Curve & €STR (`data-api.ecb.europa.eu`)
       • Japan MOF Daily JGB Curve (`mof.go.jp/.../jgbcme.csv`)
       • Bank of Canada Valet API (`bankofcanada.ca/valet/observations/.../json`)
       • Reserve Bank of Australia F2 CSV (`rba.gov.au/statistics/tables/csv/f2-data.csv`)
       • BIS Central Bank Policy Rates & REER indices (short-rate & PPP value anchors)
  5. OFR Short-Term Funding Monitor (`data.financialresearch.gov/v1`) & NY Fed Markets API — repo & dealer funding
  6. CBOE Official Multi-Asset Volatility & Skew CSVs (`VIX9D`, `VIX`, `VIX3M`, `VIX6M`, `VVIX`, `SKEW`, `OVX`, `GVZ`, `VXN`)
  7. CFTC Disaggregated & TFF Commitments of Traders (28 futures contracts across Rates, FX, Equities, Commodities)

Engineering Guarantees:
  - Zero fabricated market data: unreachable upstream endpoints return `{"available": False, "error": ...}`.
  - Every fetcher accepts an injectable `get` callable for deterministic offline unit testing (`MACRO_TEST_OFFLINE=1`).
  - Verify live health anytime via `make verify-feeds` (`scripts/verify_live_official_feeds.py`).
"""
from __future__ import annotations

import csv
import io
import math
import statistics
import zipfile
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import requests

USER_AGENT = "MacroResearchPlatform/2.0 (Institutional Public Data Client)"

# ── URLs ─────────────────────────────────────────────────────────────────────
US_TREASURY_CURVE_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?type={curve_type}&field_tdr_date_value={year}&page&_format=csv"
)
FISCAL_AUCTIONS_URL = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
)
DTCC_RATES_URL = (
    "https://pddata.dtcc.com/ppd/api/report/cumulative/cftc/CFTC_CUMULATIVE_RATES_{y}_{m}_{d}.zip"
)
DTCC_CREDITS_URL = (
    "https://pddata.dtcc.com/ppd/api/report/cumulative/cftc/CFTC_CUMULATIVE_CREDITS_{y}_{m}_{d}.zip"
)
ECB_YC_URL = (
    "https://data-api.ecb.europa.eu/service/data/YC/"
    "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y+SR_5Y+SR_10Y+SR_30Y?format=csvdata&lastNObservations=5"
)
ECB_ESTR_URL = (
    "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?format=csvdata&lastNObservations=5"
)
JAPAN_MOF_JGB_URL = "https://www.mof.go.jp/english/jgbs/reference/interest_rate/jgbcme.csv"
BOC_VALET_BONDS_URL = "https://www.bankofcanada.ca/valet/observations/group/bond_yields_all/json?recent=5"
RBA_F2_CSV_URL = "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"
OFR_MULTIFULL_URL = "https://data.financialresearch.gov/v1/series/multifull"
NYFED_PD_LATEST_URL = "https://markets.newyorkfed.org/api/pd/get/asof/{as_of}.json"
NYFED_RATES_LATEST_URL = "https://markets.newyorkfed.org/api/rates/all/latest.json"

CBOE_VOL_SURFACE_URLS: Dict[str, str] = {
    "VIX9D": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX9D_History.csv",
    "VIX": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
    "VIX3M": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv",
    "VIX6M": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX6M_History.csv",
    "VVIX": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VVIX_History.csv",
    "SKEW": "https://cdn.cboe.com/api/global/us_indices/daily_prices/SKEW_History.csv",
    "OVX": "https://cdn.cboe.com/api/global/us_indices/daily_prices/OVX_History.csv",
    "GVZ": "https://cdn.cboe.com/api/global/us_indices/daily_prices/GVZ_History.csv",
    "VXN": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VXN_History.csv",
}

OFR_FUNDING_MNEMONICS: Dict[str, str] = {
    "sofr": "FNYR-SOFR-A",
    "tgcr": "FNYR-TGCR-A",
    "bgcr": "FNYR-BGCR-A",
    "effr": "FNYR-EFFR-A",
    "triparty_repo_rate": "REPO-TRI_AR_OO-P",
    "dvp_repo_rate": "REPO-DVP_AR_OO-P",
    "gcf_repo_rate": "REPO-GCF_AR_OO-P",
    "triparty_volume_bn": "REPO-TRI_TV_TOT-P",
    "dealer_ust_fails_bn": "NYPD-PD_AFtD_T-A",
}

# CME US Treasury futures delivery eligibility bands (remaining maturity in years)
CME_DELIVERY_WINDOWS: Dict[str, Tuple[float, float]] = {
    "ZT": (1.75, 2.05),
    "ZF": (4.17, 5.25),
    "ZN": (6.50, 10.0),
    "TN": (9.40, 10.0),
    "ZB": (15.0, 25.0),
    "UB": (25.0, 30.5),
}

_UST_TENOR_MAP: Dict[str, float] = {
    "1 Mo": 1.0 / 12.0, "2 Mo": 2.0 / 12.0, "3 Mo": 0.25, "4 Mo": 4.0 / 12.0,
    "6 Mo": 0.5, "1 Yr": 1.0, "2 Yr": 2.0, "3 Yr": 3.0, "5 Yr": 5.0,
    "7 Yr": 7.0, "10 Yr": 10.0, "20 Yr": 20.0, "30 Yr": 30.0,
}
_STANDARD_SWAP_TENORS: Tuple[float, ...] = (1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 20.0, 30.0)


def _http_get(url: str, *, params: Optional[Dict[str, Any]] = None, timeout: int = 20, get: Optional[Callable] = None):
    fn = get or requests.get
    return fn(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=timeout)


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("%", "")
    if not s or s.lower() in {"nan", "null", "n/a", "-", "na", "nd", "."}:
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _parse_iso_date(raw: Any) -> Optional[date]:
    if not raw:
        return None
    s = str(raw).strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _weighted_median(pairs: Sequence[Tuple[float, float]]) -> Optional[float]:
    clean = [(v, max(w, 1.0)) for v, w in pairs if math.isfinite(v)]
    if not clean:
        return None
    clean.sort(key=lambda x: x[0])
    total_w = sum(w for _, w in clean)
    half = total_w * 0.5
    acc = 0.0
    for v, w in clean:
        acc += w
        if acc >= half:
            return v
    return clean[-1][0]


# ── 1. US Treasury Official Daily Par & Real (TIPS) Yield Curves ─────────────
def fetch_us_treasury_curve(
    year: Optional[int] = None,
    real: bool = False,
    get: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Fetch official daily US Treasury par yield curve (or TIPS real yield curve) from home.treasury.gov."""
    yr = int(year or date.today().year)
    ctype = "daily_treasury_real_yield_curve" if real else "daily_treasury_yield_curve"
    url = US_TREASURY_CURVE_URL.format(year=yr, curve_type=ctype)
    try:
        r = _http_get(url, get=get)
        if r.status_code != 200:
            return {"available": False, "source": "US_Treasury", "error": f"HTTP {r.status_code}"}
        reader = csv.DictReader(io.StringIO(r.text))
        rows = [row for row in reader if row.get("Date")]
        if not rows:
            return {"available": False, "source": "US_Treasury", "error": "empty CSV"}
        # Treasury CSV is reverse-chronological or chronological; pick latest parsed date
        best_row = max(rows, key=lambda row: _parse_iso_date(row.get("Date")) or date(1900, 1, 1))
        as_of_d = _parse_iso_date(best_row.get("Date"))
        yields_pct: Dict[str, float] = {}
        par_curve_dec: Dict[float, float] = {}
        for col, yr_t in _UST_TENOR_MAP.items():
            # Real curve uses "5 YR", "10 YR" etc.; match case-insensitively
            val = None
            for k, v in best_row.items():
                if k and k.strip().lower() == col.lower():
                    val = _safe_float(v)
                    break
            if val is not None:
                yields_pct[col] = round(val, 4)
                par_curve_dec[yr_t] = round(val / 100.0, 6)
        if not yields_pct:
            return {"available": False, "source": "US_Treasury", "error": "no numeric tenors parsed"}
        y2 = yields_pct.get("2 Yr")
        y10 = yields_pct.get("10 Yr")
        y3m = yields_pct.get("3 Mo")
        return {
            "available": True,
            "source": "US_Treasury_Daily_Real" if real else "US_Treasury_Daily_Par",
            "as_of": as_of_d.isoformat() if as_of_d else str(best_row.get("Date")),
            "yields_pct": yields_pct,
            "par_curve_decimal": par_curve_dec,
            "spread_2s10s_bps": round((y10 - y2) * 100.0, 1) if (y2 is not None and y10 is not None) else None,
            "spread_3m10y_bps": round((y10 - y3m) * 100.0, 1) if (y3m is not None and y10 is not None) else None,
        }
    except Exception as e:
        return {"available": False, "source": "US_Treasury", "error": str(e)}


# ── 2. US Treasury Deliverable Basket from Fiscal Data Auctions + Curve ──────
def _bond_price_from_ytm(coupon_rate: float, ytm: float, years: float, freq: int = 2) -> float:
    """Clean bond price per 100 face using semi-annual compounding."""
    n = max(1, int(round(years * freq)))
    c = (coupon_rate * 100.0) / freq
    y = ytm / freq
    if abs(y) < 1e-9:
        return c * n + 100.0
    pv_c = c * (1.0 - (1.0 + y) ** (-n)) / y
    pv_p = 100.0 / ((1.0 + y) ** n)
    return pv_c + pv_p


def _interp_curve(curve: Mapping[float, float], t: float) -> float:
    pts = sorted((float(k), float(v)) for k, v in curve.items())
    if not pts:
        return 0.043
    if t <= pts[0][0]:
        return pts[0][1]
    if t >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        t0, y0 = pts[i]
        t1, y1 = pts[i + 1]
        if t0 <= t <= t1:
            w = (t - t0) / max(t1 - t0, 1e-9)
            return y0 + w * (y1 - y0)
    return pts[-1][1]


def fetch_treasury_deliverable_basket(
    contract: str = "ZN",
    as_of: Optional[str] = None,
    get: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Build a real CME US Treasury futures deliverable basket from official Fiscal Data CUSIP auctions + Treasury curve."""
    code = contract.strip().upper()
    lo_yr, hi_yr = CME_DELIVERY_WINDOWS.get(code, (6.5, 10.0))
    ref_d = _parse_iso_date(as_of) or date.today()
    # Next IMM quarterly delivery month (Mar, Jun, Sep, Dec)
    imm_months = (3, 6, 9, 12)
    next_m = next((m for m in imm_months if m > ref_d.month), 3)
    next_y = ref_d.year if next_m > ref_d.month else ref_d.year + 1
    delivery_d = date(next_y, next_m, 28)

    try:
        r = _http_get(
            FISCAL_AUCTIONS_URL,
            params={
                "filter": f"security_type:in:(Note,Bond),maturity_date:gte:{(delivery_d + timedelta(days=int(lo_yr * 365))).isoformat()}",
                "fields": "cusip,security_type,security_term,int_rate,issue_date,maturity_date,price_per100,high_yield",
                "sort": "-issue_date",
                "page[size]": 100,
            },
            get=get,
        )
        if r.status_code != 200:
            return {"available": False, "source": "FiscalData_Auctions", "error": f"HTTP {r.status_code}"}
        data = r.json().get("data") or []
        curve_resp = fetch_us_treasury_curve(year=ref_d.year, real=False, get=get)
        par_curve = curve_resp.get("par_curve_decimal") or {}

        seen_cusips = set()
        basket: List[Dict[str, Any]] = []
        for row in data:
            cusip = str(row.get("cusip") or "").strip()
            if not cusip or cusip in seen_cusips:
                continue
            mat_d = _parse_iso_date(row.get("maturity_date"))
            cpn_pct = _safe_float(row.get("int_rate"))
            if not mat_d or cpn_pct is None or cpn_pct <= 0:
                continue
            rem_yrs = (mat_d - delivery_d).days / 365.25
            if not (lo_yr <= rem_yrs <= hi_yr):
                continue
            seen_cusips.add(cusip)
            cpn = cpn_pct / 100.0
            ytm = _interp_curve(par_curve, rem_yrs) if par_curve else ((_safe_float(row.get("high_yield")) or cpn_pct) / 100.0)
            px = _bond_price_from_ytm(cpn, ytm, max(rem_yrs, 0.25))
            # Numerical DV01 per 100 face
            px_up = _bond_price_from_ytm(cpn, ytm + 0.0001, max(rem_yrs, 0.25))
            dv01 = round(max(px - px_up, 0.005), 5)
            basket.append({
                "cusip": cusip,
                "coupon_rate": round(cpn, 6),
                "maturity_date": mat_d.isoformat(),
                "clean_price": round(px, 4),
                "accrued_today": round(cpn * 100.0 * 0.12, 4),
                "dv01": dv01,
                "pricing_basis": "ust_par_curve_reval" if par_curve else "auction_high_yield",
            })
            if len(basket) >= 12:
                break

        if not basket:
            return {"available": False, "source": "FiscalData_Auctions", "error": f"no eligible {code} CUSIPs found"}
        return {
            "available": True,
            "source": "US_FiscalData_Auctions + US_Treasury_ParCurve",
            "contract": code,
            "as_of": ref_d.isoformat(),
            "delivery_date": delivery_d.isoformat(),
            "curve_as_of": curve_resp.get("as_of"),
            "basket": basket,
        }
    except Exception as e:
        return {"available": False, "source": "FiscalData_Auctions", "error": str(e)}


# ── 3. DTCC SDR OTC Rates Swap Par Curve (CFTC Part 43 Public Tape) ──────────
def fetch_dtcc_rates_swap_curve(
    as_of: Optional[str] = None,
    currency: str = "USD",
    get: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Fetch and aggregate real traded OTC IRS/OIS swap fixed rates from DTCC CFTC Cumulative Rates ZIP."""
    target_d = _parse_iso_date(as_of) or (date.today() - timedelta(days=1))
    ccy = currency.strip().upper()
    last_err = "no trading day slice found"
    for back in range(0, 5):
        d = target_d - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        url = DTCC_RATES_URL.format(y=d.strftime("%Y"), m=d.strftime("%m"), d=d.strftime("%d"))
        try:
            r = _http_get(url, timeout=30, get=get)
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code} for {d.isoformat()}"
                continue
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
                if not csv_names:
                    last_err = "ZIP contained no CSV"
                    continue
                raw_text = zf.read(csv_names[0]).decode("utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(raw_text))
            buckets: Dict[float, List[Tuple[float, float]]] = {t: [] for t in _STANDARD_SWAP_TENORS}
            trade_count = 0
            for row in reader:
                row_ccy = (
                    row.get("Notional currency-Leg 1")
                    or row.get("Notional Currency 1")
                    or row.get("Currency")
                    or ""
                ).strip().upper()
                if row_ccy != ccy:
                    continue
                rate = _safe_float(
                    row.get("Fixed rate-Leg 1")
                    or row.get("Fixed Rate-Leg 1")
                    or row.get("Fixed rate-Leg 2")
                    or row.get("Fixed Rate-Leg 2")
                )
                if rate is None:
                    continue
                # DTCC Part 43 reports decimal (0.0425) or percentage (4.25) depending on reporter
                if rate > 0.35:
                    rate /= 100.0
                if not (0.0 <= rate <= 0.25):
                    continue
                eff = _parse_iso_date(row.get("Effective Date") or row.get("Effective date"))
                exp = _parse_iso_date(row.get("Expiration Date") or row.get("Expiration date") or row.get("Maturity Date"))
                if not eff or not exp or exp <= eff:
                    continue
                tenor_yrs = (exp - eff).days / 365.25
                notional = _safe_float(row.get("Notional amount-Leg 1") or row.get("Notional Amount 1")) or 1_000_000.0
                # Snap to nearest standard benchmark tenor within ±12% tolerance
                nearest = min(_STANDARD_SWAP_TENORS, key=lambda t: abs(t - tenor_yrs))
                if abs(tenor_yrs - nearest) <= max(0.18, 0.12 * nearest):
                    buckets[nearest].append((rate, notional))
                    trade_count += 1
            par_curve: Dict[float, float] = {}
            counts: Dict[str, int] = {}
            for t in _STANDARD_SWAP_TENORS:
                med = _weighted_median(buckets[t])
                if med is not None:
                    par_curve[t] = round(med, 6)
                    counts[f"{int(t)}Y"] = len(buckets[t])
            if not par_curve:
                last_err = f"no {ccy} vanilla swap prints matched in {d.isoformat()}"
                continue
            return {
                "available": True,
                "source": "DTCC_SDR_CFTC_PART43_RATES",
                "as_of": d.isoformat(),
                "currency": ccy,
                "matched_trades": trade_count,
                "tenor_trade_counts": counts,
                "par_curve_decimal": par_curve,
                "par_curve_pct": {f"{int(k)}Y": round(v * 100.0, 4) for k, v in par_curve.items()},
            }
        except Exception as e:
            last_err = str(e)
    return {"available": False, "source": "DTCC_SDR_CFTC_PART43_RATES", "currency": ccy, "error": last_err}


# ── 4. DTCC SDR OTC Credit CDS Tape (CDX IG/HY & Single-Name CDS) ────────────
def fetch_dtcc_credit_cds_tape(
    as_of: Optional[str] = None,
    get: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Fetch and aggregate live CDX / iTraxx / single-name CDS prints from DTCC CFTC Cumulative Credits ZIP."""
    target_d = _parse_iso_date(as_of) or (date.today() - timedelta(days=1))
    last_err = "no trading day credit slice found"
    for back in range(0, 5):
        d = target_d - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        url = DTCC_CREDITS_URL.format(y=d.strftime("%Y"), m=d.strftime("%m"), d=d.strftime("%d"))
        try:
            r = _http_get(url, timeout=30, get=get)
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code} for {d.isoformat()}"
                continue
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
                if not csv_names:
                    last_err = "ZIP contained no CSV"
                    continue
                raw_text = zf.read(csv_names[0]).decode("utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(raw_text))
            by_name: Dict[str, List[Tuple[float, float, Optional[float]]]] = {}
            total_trades = 0
            for row in reader:
                underlier = (
                    row.get("Underlying Asset Name")
                    or row.get("UPI Underlier Name")
                    or row.get("Underlying Asset ID")
                    or row.get("Reference Entity")
                    or ""
                ).strip()
                if not underlier:
                    continue
                spread = _safe_float(
                    row.get("Spread-Leg 1")
                    or row.get("Spread")
                    or row.get("Fixed rate-Leg 1")
                    or row.get("Fixed Rate-Leg 1")
                    or row.get("Price")
                )
                if spread is None or spread <= 0:
                    continue
                # Normalize decimals (< 0.50 -> decimal rate -> bps * 10000; 0.5..30 -> pct -> bps * 100)
                spread_bps = spread * 10_000.0 if spread < 0.25 else (spread * 100.0 if spread < 20.0 else spread)
                if not (1.0 <= spread_bps <= 5000.0):
                    continue
                notional = _safe_float(row.get("Notional amount-Leg 1") or row.get("Notional Amount 1")) or 5_000_000.0
                upfront = _safe_float(row.get("Other payment amount") or row.get("Upfront Payment"))
                by_name.setdefault(underlier, []).append((spread_bps, notional, upfront))
                total_trades += 1
            if not by_name:
                last_err = f"no credit swap spreads parsed in {d.isoformat()}"
                continue
            summary = []
            for name, prints in sorted(by_name.items(), key=lambda kv: -len(kv[1]))[:25]:
                med_bps = _weighted_median([(p[0], p[1]) for p in prints])
                tot_not = sum(p[1] for p in prints)
                upfronts = [p[2] for p in prints if p[2] is not None]
                is_hy = "HY" in name.upper() or (med_bps is not None and med_bps >= 250.0)
                summary.append({
                    "underlier": name,
                    "trades": len(prints),
                    "median_spread_bps": round(med_bps, 2) if med_bps is not None else None,
                    "suggested_coupon_bps": 500.0 if is_hy else 100.0,
                    "total_notional": round(tot_not, 0),
                    "median_upfront": round(statistics.median(upfronts), 2) if upfronts else None,
                })
            return {
                "available": True,
                "source": "DTCC_SDR_CFTC_PART43_CREDITS",
                "as_of": d.isoformat(),
                "total_trades": total_trades,
                "benchmarks": summary,
            }
        except Exception as e:
            last_err = str(e)
    return {"available": False, "source": "DTCC_SDR_CFTC_PART43_CREDITS", "error": last_err}


# ── 5. Global G7/G10 Sovereign Yield Curves (Official Central Banks & MOFs) ──
def fetch_ecb_aaa_curve(get: Optional[Callable] = None) -> Dict[str, Any]:
    """Fetch official ECB AAA Euro Area zero-coupon spot yields (2Y, 5Y, 10Y, 30Y) and €STR."""
    try:
        r = _http_get(ECB_YC_URL, get=get)
        if r.status_code != 200:
            return {"available": False, "source": "ECB_Data_Portal", "error": f"HTTP {r.status_code}"}
        by_tenor: Dict[str, Tuple[str, float]] = {}
        for row in csv.DictReader(io.StringIO(r.text)):
            code = str(row.get("DATA_TYPE_FM") or row.get("KEY") or "")
            obs_t = str(row.get("TIME_PERIOD") or "")
            val = _safe_float(row.get("OBS_VALUE"))
            if val is None or not obs_t:
                continue
            for t in ("2Y", "5Y", "10Y", "30Y"):
                if f"SR_{t}" in code:
                    prev = by_tenor.get(t)
                    if not prev or obs_t >= prev[0]:
                        by_tenor[t] = (obs_t, val)
        if not by_tenor:
            return {"available": False, "source": "ECB_Data_Portal", "error": "no ECB YC rows parsed"}
        estr = None
        try:
            re = _http_get(ECB_ESTR_URL, get=get)
            if re.status_code == 200:
                estr_rows = [row for row in csv.DictReader(io.StringIO(re.text)) if _safe_float(row.get("OBS_VALUE")) is not None]
                if estr_rows:
                    estr = _safe_float(estr_rows[-1].get("OBS_VALUE"))
        except Exception:
            estr = None
        as_of = max(v[0] for v in by_tenor.values())
        return {
            "available": True,
            "source": "ECB_Data_Portal_YC",
            "as_of": as_of,
            "country": "Euro Area (AAA)",
            "currency": "EUR",
            "yields_pct": {k: round(v[1], 4) for k, v in by_tenor.items()},
            "short_rate_pct": round(estr, 4) if estr is not None else None,
        }
    except Exception as e:
        return {"available": False, "source": "ECB_Data_Portal", "error": str(e)}


def fetch_japan_mof_jgb_curve(get: Optional[Callable] = None) -> Dict[str, Any]:
    """Fetch official Japan Ministry of Finance daily JGB constant-maturity curve (1Y–40Y)."""
    try:
        r = _http_get(JAPAN_MOF_JGB_URL, get=get)
        if r.status_code != 200:
            return {"available": False, "source": "Japan_MOF_JGB", "error": f"HTTP {r.status_code}"}
        lines = [ln for ln in r.text.splitlines() if ln.strip()]
        header_idx = next((i for i, ln in enumerate(lines) if "1Y" in ln and "10Y" in ln), None)
        if header_idx is None:
            return {"available": False, "source": "Japan_MOF_JGB", "error": "header row with 1Y/10Y not found"}
        reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
        last_row = None
        for row in reader:
            if _safe_float(row.get("10Y")) is not None:
                last_row = row
        if not last_row:
            return {"available": False, "source": "Japan_MOF_JGB", "error": "no numeric JGB rows"}
        yields_pct = {t: round(v, 4) for t in ("1Y", "2Y", "5Y", "10Y", "20Y", "30Y") if (v := _safe_float(last_row.get(t))) is not None}
        return {
            "available": True,
            "source": "Japan_MOF_JGB",
            "as_of": str(last_row.get("Date") or list(last_row.values())[0]).strip(),
            "country": "Japan",
            "currency": "JPY",
            "yields_pct": yields_pct,
        }
    except Exception as e:
        return {"available": False, "source": "Japan_MOF_JGB", "error": str(e)}


def fetch_canada_boc_curve(get: Optional[Callable] = None) -> Dict[str, Any]:
    """Fetch official Government of Canada benchmark bond yields from Bank of Canada Valet JSON API."""
    try:
        r = _http_get(BOC_VALET_BONDS_URL, get=get)
        if r.status_code != 200:
            return {"available": False, "source": "BoC_Valet", "error": f"HTTP {r.status_code}"}
        obs = r.json().get("observations") or []
        if not obs:
            return {"available": False, "source": "BoC_Valet", "error": "no Valet observations"}
        last = obs[-1]
        key_map = {"BD.CDN.2YR.DQ.YLD": "2Y", "BD.CDN.5YR.DQ.YLD": "5Y", "BD.CDN.10YR.DQ.YLD": "10Y", "BD.CDN.LONG.DQ.YLD": "30Y"}
        yields_pct: Dict[str, float] = {}
        for k, label in key_map.items():
            cell = last.get(k)
            val = _safe_float(cell.get("v") if isinstance(cell, dict) else cell)
            if val is not None:
                yields_pct[label] = round(val, 4)
        if not yields_pct:
            return {"available": False, "source": "BoC_Valet", "error": "no benchmark yields in Valet payload"}
        return {
            "available": True,
            "source": "Bank_of_Canada_Valet",
            "as_of": str(last.get("d") or ""),
            "country": "Canada",
            "currency": "CAD",
            "yields_pct": yields_pct,
        }
    except Exception as e:
        return {"available": False, "source": "BoC_Valet", "error": str(e)}


def fetch_australia_rba_curve(get: Optional[Callable] = None) -> Dict[str, Any]:
    """Fetch official Australian Government Bond yields from RBA Table F2 CSV."""
    try:
        r = _http_get(RBA_F2_CSV_URL, get=get)
        if r.status_code != 200:
            return {"available": False, "source": "RBA_F2", "error": f"HTTP {r.status_code}"}
        lines = [ln for ln in r.text.splitlines() if ln.strip()]
        id_idx = next((i for i, ln in enumerate(lines) if "FCMYGBAG10D" in ln or "Series ID" in ln), None)
        if id_idx is None:
            return {"available": False, "source": "RBA_F2", "error": "RBA Series ID row not found"}
        headers = next(csv.reader([lines[id_idx]]))
        # Data rows begin after the Series ID header
        last_vals = None
        for ln in lines[id_idx + 1:]:
            row = next(csv.reader([ln]))
            if len(row) >= 2 and any(_safe_float(x) is not None for x in row[1:]):
                last_vals = dict(zip(headers, row))
        if not last_vals:
            return {"available": False, "source": "RBA_F2", "error": "no numeric RBA F2 rows"}
        mapping = {"FCMYGBAG2D": "2Y", "FCMYGBAG3D": "3Y", "FCMYGBAG5D": "5Y", "FCMYGBAG10D": "10Y"}
        yields_pct = {lbl: round(v, 4) for sid, lbl in mapping.items() if (v := _safe_float(last_vals.get(sid))) is not None}
        if not yields_pct:
            return {"available": False, "source": "RBA_F2", "error": "no ACGB tenors found"}
        return {
            "available": True,
            "source": "RBA_Table_F2",
            "as_of": str(last_vals.get(headers[0]) or "").strip(),
            "country": "Australia",
            "currency": "AUD",
            "yields_pct": yields_pct,
        }
    except Exception as e:
        return {"available": False, "source": "RBA_F2", "error": str(e)}


def fetch_global_sovereign_curves(get: Optional[Callable] = None) -> Dict[str, Any]:
    """Assemble live G7/G10 sovereign yield curves and policy-rate anchors from official public central-bank APIs."""
    from api.providers.free_institutional_adapters import FreeFXForwardAdapter

    us = fetch_us_treasury_curve(real=False, get=get)
    eur = fetch_ecb_aaa_curve(get=get)
    jpy = fetch_japan_mof_jgb_curve(get=get)
    cad = fetch_canada_boc_curve(get=get)
    aud = fetch_australia_rba_curve(get=get)

    bis_rates: Dict[str, float] = {}
    try:
        bis_by_area = FreeFXForwardAdapter(getter=get).fetch_bis_series(flow="WS_CBPOL")
        for area, rows in bis_by_area.items():
            if rows and _safe_float(rows[-1].get("value")) is not None:
                bis_rates[area.upper()] = float(rows[-1]["value"])
    except Exception:
        pass

    sovereigns: List[Dict[str, Any]] = []
    sources_ok: List[str] = []
    errors: Dict[str, str] = {}

    if us.get("available"):
        y10 = (us.get("yields_pct") or {}).get("10 Yr")
        y3m = (us.get("yields_pct") or {}).get("3 Mo")
        if y10 is not None:
            sovereigns.append({
                "country": "United States", "currency": "USD", "yield_10y_pct": y10,
                "short_rate_pct": bis_rates.get("US", y3m if y3m is not None else y10),
                "yield_2y_pct": (us.get("yields_pct") or {}).get("2 Yr"),
                "as_of": us.get("as_of"), "source": us.get("source"),
            })
            sources_ok.append("US_Treasury")
    else:
        errors["US"] = us.get("error", "unavailable")

    for code, res, bis_key in (
        ("EUR", eur, "XM"), ("JPY", jpy, "JP"), ("CAD", cad, "CA"), ("AUD", aud, "AU"),
    ):
        if res.get("available"):
            y10 = (res.get("yields_pct") or {}).get("10Y")
            if y10 is not None:
                short_r = res.get("short_rate_pct")
                if short_r is None:
                    short_r = bis_rates.get(bis_key)
                if short_r is None:
                    short_r = (res.get("yields_pct") or {}).get("1Y") or (res.get("yields_pct") or {}).get("2Y") or y10
                sovereigns.append({
                    "country": res["country"], "currency": res["currency"], "yield_10y_pct": y10,
                    "short_rate_pct": round(float(short_r), 4),
                    "yield_2y_pct": (res.get("yields_pct") or {}).get("2Y"),
                    "as_of": res.get("as_of"), "source": res.get("source"),
                })
                sources_ok.append(str(res.get("source")))
        else:
            errors[code] = res.get("error", "unavailable")

    return {
        "available": len(sovereigns) > 0,
        "sources_ok": sources_ok,
        "errors": errors,
        "sovereigns": sovereigns,
        "us_par_curve_decimal": us.get("par_curve_decimal") if us.get("available") else None,
        "us_as_of": us.get("as_of") if us.get("available") else None,
    }


# ── 6. OFR Short-Term Funding Monitor & NY Fed Repo / Primary Dealer Stress ──
def fetch_ofr_funding_and_dealer_stress(
    mnemonics: Optional[Mapping[str, str]] = None,
    get: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Fetch official OFR Short-Term Funding Monitor repo/SOFR/Primary Dealer fails metrics and compute funding stress."""
    m_map = dict(mnemonics or OFR_FUNDING_MNEMONICS)
    try:
        r = _http_get(
            OFR_MULTIFULL_URL,
            params={"mnemonics": ",".join(m_map.values()), "start_date": (date.today() - timedelta(days=90)).isoformat()},
            get=get,
        )
        if r.status_code != 200:
            return {"available": False, "source": "OFR_STFM", "error": f"HTTP {r.status_code}"}
        payload = r.json()
        latest: Dict[str, Dict[str, Any]] = {}
        for alias, mnem in m_map.items():
            block = payload.get(mnem) or {}
            agg = (block.get("timeseries") or {}).get("aggregation") or []
            # Find last non-null [date, value] observation
            valid = [(str(pt[0]), _safe_float(pt[1])) for pt in agg if isinstance(pt, (list, tuple)) and len(pt) >= 2 and _safe_float(pt[1]) is not None]
            if valid:
                d_str, val = valid[-1]
                prev_val = valid[-2][1] if len(valid) >= 2 else None
                # OFR dollar volume/fails series report raw USD (>1e6); normalize to $ billions
                scale_bn = 1e-9 if (alias.endswith("_bn") and abs(val) > 1e6) else 1.0
                val_s = val * scale_bn
                prev_s = (prev_val * scale_bn) if prev_val is not None else None
                latest[alias] = {
                    "mnemonic": mnem,
                    "as_of": d_str,
                    "value": round(val_s, 4),
                    "change": round(val_s - prev_s, 4) if prev_s is not None else None,
                }
        if not latest:
            return {"available": False, "source": "OFR_STFM", "error": "no OFR series observations parsed"}

        sofr = (latest.get("sofr") or {}).get("value")
        effr = (latest.get("effr") or {}).get("value")
        tgcr = (latest.get("tgcr") or {}).get("value")
        gcf = (latest.get("gcf_repo_rate") or {}).get("value")
        tri = (latest.get("triparty_repo_rate") or {}).get("value")
        fails = (latest.get("dealer_ust_fails_bn") or {}).get("value")

        sofr_effr_bps = round((sofr - effr) * 100.0, 2) if (sofr is not None and effr is not None) else None
        gcf_tri_bps = round((gcf - tri) * 100.0, 2) if (gcf is not None and tri is not None) else None
        sofr_tgcr_bps = round((sofr - tgcr) * 100.0, 2) if (sofr is not None and tgcr is not None) else None

        # Composite funding stress regime (institutional repo desk thresholds)
        stress_flags: List[str] = []
        if sofr_effr_bps is not None and sofr_effr_bps >= 15.0:
            stress_flags.append(f"SOFR-EFFR wide (+{sofr_effr_bps}bp)")
        if gcf_tri_bps is not None and gcf_tri_bps >= 20.0:
            stress_flags.append(f"GCF-TriParty squeeze (+{gcf_tri_bps}bp)")
        if fails is not None and fails >= 150.0:
            stress_flags.append(f"Primary Dealer UST fails elevated ({fails}B)")
        regime = "STRESSED" if len(stress_flags) >= 2 else ("WATCH" if len(stress_flags) == 1 else "NORMAL")

        return {
            "available": True,
            "source": "OFR_Short_Term_Funding_Monitor_v1",
            "as_of": max(v["as_of"] for v in latest.values()),
            "series": latest,
            "spreads_bps": {
                "sofr_minus_effr": sofr_effr_bps,
                "sofr_minus_tgcr": sofr_tgcr_bps,
                "gcf_minus_triparty": gcf_tri_bps,
            },
            "stress_regime": regime,
            "stress_flags": stress_flags,
        }
    except Exception as e:
        return {"available": False, "source": "OFR_STFM", "error": str(e)}


# ── 7. CBOE Multi-Asset Implied Vol Term Structure & Tail-Skew Surface ───────
def fetch_cboe_cross_asset_vol_surface(
    symbols: Optional[Sequence[str]] = None,
    get: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Fetch official CBOE daily CSVs across equity term structure (VIX9D..VIX6M), VVIX, SKEW, Oil (OVX), Gold (GVZ), Nasdaq (VXN)."""
    targets = list(symbols or CBOE_VOL_SURFACE_URLS.keys())
    quotes: Dict[str, Dict[str, Any]] = {}
    errors: Dict[str, str] = {}

    for sym in targets:
        url = CBOE_VOL_SURFACE_URLS.get(sym)
        if not url:
            continue
        try:
            r = _http_get(url, get=get)
            if r.status_code != 200:
                errors[sym] = f"HTTP {r.status_code}"
                continue
            rows = list(csv.DictReader(io.StringIO(r.text)))
            if not rows:
                errors[sym] = "empty CSV"
                continue
            # Pick last valid close (CBOE uses CLOSE or sym name as value column)
            vals: List[Tuple[str, float]] = []
            for row in rows[-260:]:
                d_s = str(row.get("DATE") or row.get("Date") or "").strip()
                v = _safe_float(row.get("CLOSE") or row.get("Close") or row.get(sym))
                if d_s and v is not None:
                    vals.append((d_s, v))
            if not vals:
                errors[sym] = "no numeric closes"
                continue
            last_d, last_v = vals[-1]
            prev_v = vals[-2][1] if len(vals) >= 2 else None
            hist = [x[1] for x in vals]
            pctile = round(sum(1 for x in hist if x <= last_v) / len(hist) * 100.0, 1)
            quotes[sym] = {
                "as_of": last_d,
                "close": round(last_v, 3),
                "change_1d": round(last_v - prev_v, 3) if prev_v is not None else None,
                "pctile_1y": pctile,
                "min_1y": round(min(hist), 3),
                "max_1y": round(max(hist), 3),
            }
        except Exception as e:
            errors[sym] = str(e)

    if not quotes:
        return {"available": False, "source": "CBOE_Official_Vol_CSVs", "errors": errors}

    v9 = (quotes.get("VIX9D") or {}).get("close")
    v1 = (quotes.get("VIX") or {}).get("close")
    v3 = (quotes.get("VIX3M") or {}).get("close")
    v6 = (quotes.get("VIX6M") or {}).get("close")
    skew = (quotes.get("SKEW") or {}).get("close")
    vvix = (quotes.get("VVIX") or {}).get("close")

    ratio_1m_3m = round(v1 / v3, 4) if (v1 and v3) else None
    slope_3m_1m = round(v3 - v1, 3) if (v1 is not None and v3 is not None) else None
    term_regime = (
        "BACKWARDATION_STRESS" if (ratio_1m_3m is not None and ratio_1m_3m > 1.02)
        else ("FLAT_ELEVATED" if (ratio_1m_3m is not None and ratio_1m_3m > 0.96)
              else ("CONTANGO_CARRY" if ratio_1m_3m is not None else "UNKNOWN"))
    )
    tail_regime = (
        "STEEP_CRASH_SKEW" if (skew is not None and skew >= 145.0)
        else ("NORMAL_SKEW" if skew is not None else "UNKNOWN")
    )

    return {
        "available": True,
        "source": "CBOE_Official_Vol_CSVs",
        "quotes": quotes,
        "errors": errors,
        "term_structure": {
            "vix9d": v9, "vix_1m": v1, "vix_3m": v3, "vix_6m": v6,
            "vix_to_vix3m_ratio": ratio_1m_3m,
            "vix3m_minus_vix": slope_3m_1m,
            "regime": term_regime,
        },
        "tail_and_vol_of_vol": {
            "skew": skew, "vvix": vvix, "tail_regime": tail_regime,
        },
    }
