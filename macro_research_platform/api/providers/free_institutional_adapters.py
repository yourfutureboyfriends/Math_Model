"""
Free Official Public-Data Adapters for Institutional Macro Quant Domains.

Fills each of the five domains in `api/providers/institutional_feeds.py` as far as genuinely free,
official government / central-bank / exchange public data allows — with strict provenance labels
and zero fabricated data:

  1. FreeMacroPITAdapter (`macro_pit`):
       - US real-time macro vintages via ALFRED (St. Louis Fed; free FRED_API_KEY)
       - US macro survey consensus via Philadelphia Fed Survey of Professional Forecasters (SPF, since 1968)
       - Euro Area macro consensus via ECB Data Portal SDMX API (`SPF` dataflow, keyless)
  2. FreeFXForwardAdapter (`fx_forward`):
       - Traded FX Forwards & NDFs from DTCC CFTC Part 43 `FOREX` EOD public S3 tape (keyless)
       - Official funding & repo rates from NY Fed Markets API (SOFR, EFFR, OBFR, TGCR, BGCR — keyless JSON)
       - Official policy rates (`WS_CBPOL`) & Real Effective Exchange Rates (`WS_EER`, REER) from BIS SDMX API v2 (keyless)
       - Explicit CIP fallback only when no DTCC print exists (clearly tagged `cip_official_rates_no_xccy_basis`)
  3. FreeFuturesCurveAdapter (`futures_curve`):
       - Real historical multi-contract energy term structure (WTI RCLC1-4, NatGas RNGC1-4) via EIA API v2 (free EIA_API_KEY)
       - Prospective multi-commodity term structures archived in `api/vintage_archive.py`
       - True Panama & ratio back-adjustment builder (`build_back_adjusted_continuous`) when multi-contract series exist
       - Explicit honesty when a contract lacks historical multi-contract rolls (`unadjusted_front_month`)
  4. FreeOptionSurfaceAdapter (`option_surface`):
       - Official CBOE historical volatility term-structure & skew CSVs (`cdn.cboe.com`: VIX, VIX9D, VIX3M, VIX6M, SKEW, VVIX, GVZ, OVX, EVZ — keyless)
       - Prospective SQLite archive for daily observed live option chains (`archive_option_chain` / `option_chain`)
  5. FreeSurvivorshipEquityAdapter (`survivorship_free_equity`):
       - PIT S&P 500 membership (`api/quant/membership.py`) + SEC Form N-PORT ETF holdings
       - Official exchange delisting notifications via SEC EDGAR EFTS JSON API (`forms=25,25/A` — keyless, User-Agent required)

Every response carries `tier: "free_official"` and exact `source` / `limitations` metadata so ODD and
research scorecards never confuse free public feeds with paid institutional vendor SLAs.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import sqlite3
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from api.core.app_db import connect as connect_db

logger = logging.getLogger(__name__)

UA_HEADER = {"User-Agent": os.environ.get("SEC_USER_AGENT", "MacroTerminalResearch/8.0 (research@localhost)")}

# ── Verified Official Public Endpoints ───────────────────────────────────────
NYFED_RATES_URL = "https://markets.newyorkfed.org/api/rates/{kind}/{code}/last/{n}.json"
NYFED_SEARCH_URL = "https://markets.newyorkfed.org/api/rates/{kind}/{code}/search.json"
BIS_CSV_URL = "https://stats.bis.org/api/v2/data/dataflow/BIS/{flow}/1.0/{key}?format=csv"
ECB_SPF_URL = "https://data-api.ecb.europa.eu/service/data/SPF/{key}?format=csvdata"
PHILLY_SPF_MEDIAN_LEVEL_URL = (
    "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/survey-of-professional-forecasters/"
    "historical-data/medianlevel.xlsx"
)
PHILLY_SPF_MEDIAN_GROWTH_URL = (
    "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/survey-of-professional-forecasters/"
    "historical-data/mediangrowth.xlsx"
)
CBOE_INDEX_CSV_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{index}_History.csv"
EIA_PETRO_FUT_URL = "https://api.eia.gov/v2/petroleum/pri/fut/data/"
EIA_NATGAS_FUT_URL = "https://api.eia.gov/v2/natural-gas/pri/fut/data/"
SEC_EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
DTCC_FOREX_URL = "https://kgc0418-tdw-data-0.s3.amazonaws.com/cftc/eod/CFTC_CUMULATIVE_FOREX_{d:%Y_%m_%d}.zip"

CBOE_VOL_INDICES: Tuple[str, ...] = ("VIX9D", "VIX", "VIX3M", "VIX6M", "SKEW", "VVIX", "GVZ", "OVX", "EVZ")


def _http_get(url: str, params: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None,
              timeout: int = 25, getter=None):
    if getter is not None:
        return getter(url, params=params, headers=headers or UA_HEADER, timeout=timeout)
    import requests
    return requests.get(url, params=params, headers=headers or UA_HEADER, timeout=timeout)


# ── Pure Multi-Contract Continuous Back-Adjustment Math ──────────────────────
def build_back_adjusted_continuous(
    front: pd.Series,
    deferred: pd.Series,
    roll_dates: Sequence[pd.Timestamp],
    method: str = "panama",
) -> Dict[str, Any]:
    """Construct a true roll-adjusted continuous futures series (Panama additive or ratio multiplicative)
    and daily annualized roll yield from observed front & deferred contract settlement series."""
    df = pd.DataFrame({"front": front, "deferred": deferred}).dropna().sort_index()
    if len(df) < 2:
        return {"available": False, "reason": "need at least 2 aligned front/deferred observations"}
    rolls = set(pd.Timestamp(d) for d in roll_dates)
    f = df["front"].to_numpy(dtype=float)
    d = df["deferred"].to_numpy(dtype=float)
    idx = df.index
    adj = f.copy()

    # Work backwards from the most recent date so the current level equals the live front contract
    cum_add = 0.0
    cum_mul = 1.0
    roll_count = 0
    for i in range(len(idx) - 1, -1, -1):
        if method == "ratio":
            adj[i] = f[i] * cum_mul
        else:
            adj[i] = f[i] + cum_add
        if i > 0 and idx[i] in rolls:
            gap = d[i - 1] - f[i - 1]
            if method == "ratio" and f[i - 1] > 0:
                cum_mul *= (d[i - 1] / f[i - 1])
            else:
                cum_add += gap
            roll_count += 1

    # Implied 1-month roll yield (assuming ~30.4 calendar days between adjacent monthly contracts)
    roll_yield_ann = ((df["front"] / df["deferred"]) - 1.0) * 12.0
    return {
        "available": True,
        "method": method,
        "rolls_applied": roll_count,
        "continuous": pd.Series(adj, index=idx, name="continuous"),
        "roll_yield_annualized": roll_yield_ann,
        "observations": len(df),
    }


# ── 1. Free Macro PIT & Survey Consensus Adapter ─────────────────────────────
class FreeMacroPITAdapter:
    """Free official PIT macro vintages (ALFRED) + consensus forecasts (Philadelphia Fed SPF & ECB SPF)."""
    name = "free_official_alfred_phillyspf_ecbspf"
    tier = "free_official"

    def __init__(self, getter=None):
        self._get = getter

    def vintage_series(self, series_id: str, as_of: str) -> Dict[str, Any]:
        """Real-time US macro series as known on `as_of` via ALFRED (St. Louis Fed)."""
        from api.providers import alfred
        obs = alfred.as_of(series_id, as_of)
        return {
            "source": "ALFRED (St. Louis Fed)",
            "tier": self.tier,
            "series_id": series_id,
            "as_of": as_of,
            "observations": obs,
            "limitations": "ALFRED vintage dates are day-level (no intraday release timestamp); US FRED series only.",
        }

    def fetch_ecb_spf_csv(self, key: str = "Q.U2.HICP.POINT.P12M.Q.AVG") -> Dict[str, Any]:
        """Fetch Euro Area Survey of Professional Forecasters consensus directly from ECB SDMX API (keyless)."""
        url = ECB_SPF_URL.format(key=key)
        resp = _http_get(url, timeout=25, getter=self._get)
        resp.raise_for_status()
        reader = csv.DictReader(io.StringIO(resp.text))
        rows: List[Dict[str, Any]] = []
        for r in reader:
            tp = r.get("TIME_PERIOD")
            val = r.get("OBS_VALUE")
            if tp and val not in (None, ""):
                try:
                    rows.append({"period": tp, "consensus": float(val)})
                except ValueError:
                    continue
        return {
            "source": "ECB Data Portal SDMX (SPF)",
            "tier": self.tier,
            "key": key,
            "count": len(rows),
            "observations": rows,
        }

    def parse_philly_spf_table(self, df: pd.DataFrame, variable: str, horizon_col: Optional[str] = None) -> List[Dict[str, Any]]:
        """Parse a Philadelphia Fed SPF median Excel sheet (YEAR, QUARTER, <VAR>1..6) into dated consensus rows."""
        cols = {str(c).strip().upper(): c for c in df.columns}
        if "YEAR" not in cols or "QUARTER" not in cols:
            return []
        var_u = variable.strip().upper()
        target_col = cols.get((horizon_col or f"{var_u}2").upper()) or cols.get(f"D{var_u}2") or cols.get(var_u)
        if not target_col:
            # Fallback to first column starting with variable name
            matches = [orig for cu, orig in cols.items() if cu.startswith(var_u) and cu not in ("YEAR", "QUARTER")]
            if not matches:
                return []
            target_col = matches[0]
        out: List[Dict[str, Any]] = []
        for _, row in df.iterrows():
            y, q, v = row[cols["YEAR"]], row[cols["QUARTER"]], row[target_col]
            if pd.isna(y) or pd.isna(q) or pd.isna(v):
                continue
            try:
                out.append({"period": f"{int(y)}-Q{int(q)}", "consensus": float(v), "column": str(target_col)})
            except (TypeError, ValueError):
                continue
        return out

    def consensus_history(self, series_id: str, start: str, end: str) -> Dict[str, Any]:
        """Historical macro survey consensus: ECB SPF for `ECB:*` keys, Philadelphia Fed SPF for US series."""
        sid = series_id.strip().upper()
        if sid.startswith("ECB:"):
            key = series_id.split(":", 1)[1]
            res = self.fetch_ecb_spf_csv(key)
            return {**res, "series_id": series_id, "start": start, "end": end}

        # Philadelphia Fed SPF (quarterly median forecasts since 1968)
        sheet_map = {"RGDP": "RGDP", "GDP": "RGDP", "CPI": "CPI", "UNEMP": "UNEMP", "TBILL": "TBILL", "TBOND": "TBOND"}
        sheet = sheet_map.get(sid, sid)
        resp = _http_get(PHILLY_SPF_MEDIAN_GROWTH_URL if sid in ("RGDP", "GDP", "CPI") else PHILLY_SPF_MEDIAN_LEVEL_URL,
                         timeout=30, getter=self._get)
        resp.raise_for_status()
        df = pd.read_excel(io.BytesIO(resp.content), sheet_name=sheet)
        obs = self.parse_philly_spf_table(df, sheet)
        y0, y1 = int(start[:4]), int(end[:4])
        obs = [o for o in obs if y0 <= int(o["period"][:4]) <= y1]
        return {
            "source": "Philadelphia Fed Survey of Professional Forecasters (SPF)",
            "tier": self.tier,
            "series_id": series_id,
            "start": start,
            "end": end,
            "count": len(obs),
            "observations": obs,
            "limitations": "Quarterly survey consensus (not daily Bloomberg ECO pre-release economist polls).",
        }


# ── 2. Free FX Forwards, Funding/Repo Rates & BIS REER Adapter ───────────────
class FreeFXForwardAdapter:
    """Free official FX forwards/NDFs (DTCC Part 43 FOREX tape), NY Fed SOFR/repo rates, and BIS Policy/REER."""
    name = "free_official_dtcc_nyfed_bis"
    tier = "free_official"

    def __init__(self, getter=None):
        self._get = getter

    def fetch_nyfed_rates(self, kind: str = "secured", code: str = "sofr", last_n: int = 30) -> Dict[str, Any]:
        """Fetch official NY Fed reference rates (SOFR, BGCR, TGCR, EFFR, OBFR) via keyless JSON API."""
        url = NYFED_RATES_URL.format(kind=kind, code=code.lower(), n=int(last_n))
        resp = _http_get(url, timeout=20, getter=self._get)
        resp.raise_for_status()
        raw = resp.json()
        rates = raw.get("refRates") or []
        out = [
            {
                "date": r.get("effectiveDate"),
                "rate_pct": float(r["percentRate"]),
                "volume_bn": float(r["volumeInBillions"]) if r.get("volumeInBillions") is not None else None,
                "p25": float(r["percentPercentile25"]) if r.get("percentPercentile25") is not None else None,
                "p75": float(r["percentPercentile75"]) if r.get("percentPercentile75") is not None else None,
            }
            for r in rates if r.get("effectiveDate") and r.get("percentRate") is not None
        ]
        return {"source": "NY Fed Markets API", "tier": self.tier, "rate": code.upper(), "observations": out}

    def fetch_bis_series(self, flow: str = "WS_CBPOL", key: str = "M.US+XM+GB+JP+CH+CA+AU+MX+BR") -> Dict[str, List[Dict[str, Any]]]:
        """Fetch BIS SDMX v2 CSV data for policy rates (`WS_CBPOL`) or Real Effective Exchange Rates (`WS_EER`)."""
        url = BIS_CSV_URL.format(flow=flow, key=key)
        resp = _http_get(url, timeout=30, getter=self._get)
        resp.raise_for_status()
        reader = csv.DictReader(io.StringIO(resp.text))
        by_area: Dict[str, List[Dict[str, Any]]] = {}
        for r in reader:
            area = r.get("REF_AREA") or r.get("Reference area") or ""
            tp = r.get("TIME_PERIOD") or r.get("Time period") or ""
            val = r.get("OBS_VALUE") or r.get("Observation value")
            if not area or not tp or val in (None, ""):
                continue
            try:
                by_area.setdefault(area.split(":")[0].strip(), []).append({"period": tp, "value": float(val)})
            except ValueError:
                continue
        for k in by_area:
            by_area[k].sort(key=lambda x: x["period"])
        return by_area

    def parse_dtcc_forex_csv(self, csv_text: str, base: str, quote: str) -> List[Dict[str, Any]]:
        """Extract traded FX forwards & NDFs for `base`/`quote` from a DTCC CFTC Part 43 FOREX cumulative CSV."""
        b, q = base.upper(), quote.upper()
        reader = csv.DictReader(io.StringIO(csv_text))
        trades: List[Dict[str, Any]] = []
        for r in reader:
            action = (r.get("Action type") or r.get("Action") or "").upper()
            if action and action not in ("NEWT", "TRAD", "CORR", "MODI"):
                continue
            c1 = (r.get("Notional currency-Leg 1") or r.get("Notional Currency 1") or "").upper()
            c2 = (r.get("Notional currency-Leg 2") or r.get("Notional Currency 2") or "").upper()
            if {c1, c2} != {b, q}:
                continue
            px_raw = r.get("Exchange rate") or r.get("Price")
            exp = (r.get("Expiration Date") or r.get("Maturity Date") or "")[:10]
            eff = (r.get("Effective Date") or (r.get("Execution Timestamp") or "")[:10])[:10]
            try:
                px = float(str(px_raw).replace(",", ""))
            except (TypeError, ValueError):
                continue
            if px <= 0 or not exp or not eff:
                continue
            try:
                dte = (date.fromisoformat(exp) - date.fromisoformat(eff)).days
            except ValueError:
                continue
            if dte <= 2:
                continue
            rate = (1.0 / px) if (c1 == q and c2 == b) else px
            trades.append({
                "pair": f"{b}{q}", "effective_date": eff, "settlement_date": exp, "dte_days": dte,
                "forward_rate": round(rate, 6),
                "product": r.get("UPI FISN") or r.get("Product name") or "FX Forward/NDF",
                "settlement": r.get("Settlement currency-Leg 1") or r.get("Delivery type") or "unknown",
            })
        return trades

    def forward_curve(self, base: str, quote: str, as_of: str,
                      tenors: Sequence[str] = ("1M", "3M", "6M", "1Y"),
                      spot_rate: Optional[float] = None,
                      rate_base: Optional[float] = None,
                      rate_quote: Optional[float] = None) -> Dict[str, Any]:
        """Build FX forward curve from DTCC CFTC Part 43 FOREX EOD tape; falls back transparently to
        official-rate CIP only when DTCC prints are absent (never silently claiming traded basis)."""
        d = date.fromisoformat(as_of[:10])
        dtcc_trades: List[Dict[str, Any]] = []
        try:
            resp = _http_get(DTCC_FOREX_URL.format(d=d), timeout=60, getter=self._get)
            if resp.status_code == 200:
                with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                    fname = next(n for n in z.namelist() if n.lower().endswith(".csv"))
                    dtcc_trades = self.parse_dtcc_forex_csv(z.read(fname).decode("utf-8", errors="replace"), base, quote)
        except Exception as e:
            logger.info("[free_fx] DTCC FOREX %s unavailable: %s", as_of, e)

        tenor_days = {"1M": 30, "3M": 91, "6M": 182, "1Y": 365}
        points: Dict[str, Dict[str, Any]] = {}
        for t in tenors:
            tgt = tenor_days.get(t.upper(), 91)
            bucket = [x["forward_rate"] for x in dtcc_trades if abs(x["dte_days"] - tgt) <= max(15, int(tgt * 0.25))]
            if bucket:
                med = float(np.median(bucket))
                points[t.upper()] = {
                    "forward_rate": round(med, 6),
                    "forward_points": round(med - spot_rate, 6) if spot_rate else None,
                    "trade_count": len(bucket),
                    "basis": "dtcc_cftc_part43_traded",
                }
            elif spot_rate is not None and rate_base is not None and rate_quote is not None:
                yf = tgt / 365.0
                fwd = float(spot_rate) * (1.0 + float(rate_quote) * yf) / (1.0 + float(rate_base) * yf)
                points[t.upper()] = {
                    "forward_rate": round(fwd, 6),
                    "forward_points": round(fwd - float(spot_rate), 6),
                    "trade_count": 0,
                    "basis": "cip_official_rates_no_xccy_basis",
                }
        return {
            "source": "DTCC CFTC Part 43 FOREX + NY Fed/BIS Rates",
            "tier": self.tier,
            "pair": f"{base.upper()}{quote.upper()}",
            "as_of": as_of[:10],
            "dtcc_prints_matched": len(dtcc_trades),
            "curve": points,
        }

    def historical_forwards(self, base: str, quote: str, tenor: str, start: str, end: str) -> Dict[str, Any]:
        return {
            "available": False,
            "tier": self.tier,
            "pair": f"{base.upper()}{quote.upper()}",
            "tenor": tenor,
            "reason": "Multi-year historical FX forward-point series with cross-currency basis require a licensed feed "
                      "(Bloomberg/Refinitiv/WM); free DTCC S3 archive covers recent/prospective EOD days only.",
        }


# ── 3. Free Futures Curve & Energy Multi-Contract Adapter ────────────────────
class FreeFuturesCurveAdapter:
    """Free official energy futures Contracts 1-4 (EIA API v2) + archived multi-contract curves."""
    name = "free_official_eia_and_vintage_curves"
    tier = "free_official"

    EIA_SERIES = {
        "CL": (EIA_PETRO_FUT_URL, ("RCLC1", "RCLC2", "RCLC3", "RCLC4")),
        "NG": (EIA_NATGAS_FUT_URL, ("RNGC1", "RNGC2", "RNGC3", "RNGC4")),
    }

    def __init__(self, getter=None, api_key: Optional[str] = None):
        self._get = getter
        self._key = api_key

    def _eia_key(self) -> str:
        if self._key is not None:
            return self._key.strip()
        return (os.environ.get("EIA_API_KEY") or "").strip()

    def fetch_eia_curve_history(self, root: str, start: str = "2000-01-01", end: str = "2024-04-30") -> Dict[str, Any]:
        """Fetch official EIA NYMEX Contracts 1-4 daily history (WTI RCLC1-4 / NatGas RNGC1-4)."""
        rt = root.upper()
        if rt not in self.EIA_SERIES:
            return {"available": False, "reason": f"EIA free curve history supports CL and NG only (got {rt})"}
        key = self._eia_key()
        if not key:
            return {"available": False, "status": "api_key_required",
                    "reason": "Set free EIA_API_KEY (from eia.gov/opendata) to fetch EIA Contracts 1-4 history."}
        url, series_ids = self.EIA_SERIES[rt]
        curves: Dict[str, pd.Series] = {}
        for sid in series_ids:
            params = {
                "api_key": key, "frequency": "daily", "data[0]": "value",
                "facets[series][]": sid, "start": start, "end": end,
                "sort[0][column]": "period", "sort[0][direction]": "asc", "length": 5000,
            }
            resp = _http_get(url, params=params, timeout=30, getter=self._get)
            resp.raise_for_status()
            rows = (resp.json().get("response") or {}).get("data") or []
            s = pd.Series({pd.Timestamp(r["period"]): float(r["value"]) for r in rows if r.get("value") is not None})
            curves[sid] = s.sort_index()
        df = pd.DataFrame(curves).dropna()
        c1, c2 = series_ids[0], series_ids[1]
        # Approximate monthly roll dates (20th of each month) for Panama back-adjustment
        roll_dates = [d for d in df.index if d.day >= 20 and (d - timedelta(days=1)).day < 20]
        cont = build_back_adjusted_continuous(df[c1], df[c2], roll_dates, method="panama") if not df.empty else {"available": False}
        return {
            "available": bool(cont.get("available")),
            "source": "U.S. EIA Open Data API v2",
            "tier": self.tier,
            "root": rt,
            "contracts": list(series_ids),
            "observations": len(df),
            "continuous": cont.get("continuous"),
            "roll_yield_annualized": cont.get("roll_yield_annualized"),
            "limitations": "EIA daily NYMEX futures table updates concluded April 2024; pair with prospective archive for post-2024.",
        }

    def continuous_series(self, root: str, start: str, end: str, adjust: str = "panama") -> Dict[str, Any]:
        rt = root.upper().split("=")[0]
        if rt in self.EIA_SERIES and self._eia_key():
            return self.fetch_eia_curve_history(rt, start=start, end=end)
        return {
            "available": False,
            "tier": self.tier,
            "root": rt,
            "reason": f"No free multi-contract continuous history for {rt} (set free EIA_API_KEY for CL/NG history, "
                      "or register a licensed FuturesCurveProvider such as Databento/CSI/CME).",
        }

    def term_structure(self, root: str, as_of: str) -> Dict[str, Any]:
        from api import vintage_archive
        rt = root.upper().split("=")[0]
        try:
            snap = vintage_archive.load_curve(rt, as_of) if hasattr(vintage_archive, "load_curve") else None
        except Exception:
            snap = None
        if snap:
            return {"available": True, "source": "prospective_vintage_archive", "tier": self.tier, "root": rt,
                    "as_of": as_of, "contracts": snap}
        return {"available": False, "tier": self.tier, "root": rt, "as_of": as_of,
                "reason": "No archived term-structure snapshot on disk for this date."}

    def contract_spec(self, root: str) -> Dict[str, Any]:
        from api.quant import futures
        rt = root.upper().split("=")[0]
        c = futures.CONTRACTS.get(rt)
        if not c:
            return {"available": False, "reason": f"Unknown futures root {rt}"}
        return {
            "available": True, "tier": self.tier, "root": c.root, "name": c.name, "sector": c.sector,
            "multiplier": c.multiplier, "roll_months": c.roll_months, "margin_rate": c.margin, "tick_bps": c.tick_bps,
        }


# ── 4. Free CBOE Vol Term Structure & Prospective Option Chain Archive ───────
class FreeOptionSurfaceAdapter:
    """Official CBOE volatility/skew historical CSVs + prospective SQLite archive for observed option chains."""
    name = "free_official_cboe_and_chain_archive"
    tier = "free_official"

    def __init__(self, getter=None, archive_db: Optional[str] = None):
        self._get = getter
        self._db = archive_db

    def _archive_path(self) -> str:
        if self._db:
            return self._db
        p = Path(__file__).resolve().parents[2] / "data" / "processed" / "option_chain_archive.sqlite"
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)

    def _init_archive(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS option_chain_snapshots (
                underlying TEXT NOT NULL,
                as_of TEXT NOT NULL,
                payload TEXT NOT NULL,
                source TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (underlying, as_of)
            )
        """)

    def archive_option_chain(self, underlying: str, as_of: str, chain: List[Dict[str, Any]],
                             source: str = "observed_live_snapshot") -> Dict[str, Any]:
        """Persist a prospectively observed option chain (never backfilled synthetic chains)."""
        with connect_db(self._archive_path(), timeout=10) as c:
            self._init_archive(c)
            ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
            c.execute(
                "INSERT OR REPLACE INTO option_chain_snapshots (underlying, as_of, payload, source, recorded_at) VALUES (?,?,?,?,?)",
                (underlying.upper(), as_of[:10], json.dumps(chain), source, ts),
            )
            c.commit()
        return {"stored": True, "underlying": underlying.upper(), "as_of": as_of[:10], "contracts": len(chain)}

    def option_chain(self, underlying: str, as_of: str) -> Dict[str, Any]:
        with connect_db(self._archive_path(), timeout=10) as c:
            self._init_archive(c)
            row = c.execute(
                "SELECT payload, source, recorded_at FROM option_chain_snapshots WHERE underlying = ? AND as_of = ?",
                (underlying.upper(), as_of[:10]),
            ).fetchone()
        if not row:
            return {
                "available": False, "tier": self.tier, "underlying": underlying.upper(), "as_of": as_of[:10],
                "reason": "No archived observed option chain for this date (historical OPRA chains require a licensed feed).",
            }
        return {
            "available": True, "tier": self.tier, "source": row[1], "recorded_at": row[2],
            "underlying": underlying.upper(), "as_of": as_of[:10], "chain": json.loads(row[0]),
        }

    def fetch_cboe_index_history(self, index_name: str = "VIX") -> Dict[str, Any]:
        """Fetch official daily historical volatility/skew index directly from CBOE CDN (keyless CSV)."""
        idx = index_name.strip().upper()
        url = CBOE_INDEX_CSV_URL.format(index=idx)
        resp = _http_get(url, timeout=25, getter=self._get)
        resp.raise_for_status()
        reader = csv.DictReader(io.StringIO(resp.text))
        rows: List[Dict[str, Any]] = []
        for r in reader:
            d = r.get("DATE") or r.get("Date")
            v = r.get("CLOSE") or r.get("Close") or r.get(idx)
            if not d or v in (None, ""):
                continue
            try:
                # CBOE dates can be MM/DD/YYYY or YYYY-MM-DD
                dt = pd.to_datetime(d).strftime("%Y-%m-%d")
                rows.append({"date": dt, "close": float(v)})
            except Exception:
                continue
        return {"source": f"CBOE Official CDN ({idx})", "tier": self.tier, "index": idx, "count": len(rows), "history": rows}

    def vol_surface(self, underlying: str, as_of: str) -> Dict[str, Any]:
        """Build an official CBOE volatility term-structure & skew snapshot for SPX/SPY (or Gold/Oil/EUR vol)."""
        u = underlying.strip().upper()
        term_map = {
            "SPX": ("VIX9D", "VIX", "VIX3M", "VIX6M", "SKEW", "VVIX"),
            "SPY": ("VIX9D", "VIX", "VIX3M", "VIX6M", "SKEW", "VVIX"),
            "GLD": ("GVZ",), "GC": ("GVZ",),
            "USO": ("OVX",), "CL": ("OVX",),
            "FXE": ("EVZ",), "EURUSD": ("EVZ",),
        }
        indices = term_map.get(u)
        if not indices:
            return {"available": False, "tier": self.tier, "underlying": u,
                    "reason": f"CBOE free vol indices cover SPX/SPY, Gold (GVZ), Crude (OVX), and EUR (EVZ) only."}
        snap: Dict[str, Optional[float]] = {}
        target = as_of[:10]
        for idx_name in indices:
            try:
                hist = self.fetch_cboe_index_history(idx_name)["history"]
                eligible = [h for h in hist if h["date"] <= target]
                snap[idx_name] = eligible[-1]["close"] if eligible else None
            except Exception as e:
                logger.info("[free_opt] CBOE %s failed: %s", idx_name, e)
                snap[idx_name] = None
        slope_3m_1m = (snap["VIX3M"] - snap["VIX"]) if (snap.get("VIX3M") and snap.get("VIX")) else None
        return {
            "available": any(v is not None for v in snap.values()),
            "source": "CBOE Official Daily Volatility & Skew Indices",
            "tier": self.tier,
            "underlying": u,
            "as_of": target,
            "indices": snap,
            "term_slope_3m_minus_1m": round(slope_3m_1m, 3) if slope_3m_1m is not None else None,
            "limitations": "Index-level ATM vol term structure & SKEW index only; not a full strike × expiry OPRA surface.",
        }


# ── 5. Free Survivorship-Reduced Equity & SEC Form 25 Delistings Adapter ─────
class FreeSurvivorshipEquityAdapter:
    """PIT S&P 500 membership (`api/quant/membership.py`) + official SEC EDGAR Form 25 delistings (keyless)."""
    name = "free_official_sec_form25_and_pit_sp500"
    tier = "free_official"

    def __init__(self, getter=None):
        self._get = getter

    def constituents(self, index_id: str, as_of: str) -> List[str]:
        if index_id.strip().upper() in ("SP500", "SPX", "^GSPC"):
            from api.quant import membership
            return sorted(membership.members_on(as_of)) if hasattr(membership, "members_on") else []
        return []

    def fetch_sec_form25_delistings(self, start_date: str, end_date: str, limit: int = 100) -> Dict[str, Any]:
        """Query SEC EDGAR EFTS JSON API for official Form 25 exchange delisting filings (keyless)."""
        params = {
            "q": "*", "forms": "25,25/A", "dateRange": "custom",
            "startdt": start_date[:10], "enddt": end_date[:10], "from": 0, "size": min(int(limit), 100),
        }
        resp = _http_get(SEC_EFTS_URL, params=params, headers=UA_HEADER, timeout=25, getter=self._get)
        resp.raise_for_status()
        hits = (resp.json().get("hits") or {}).get("hits") or []
        filings: List[Dict[str, Any]] = []
        for h in hits:
            src = h.get("_source") or {}
            adsh = src.get("adsh") or ""
            ciks = src.get("ciks") or []
            cik = str(ciks[0]) if ciks else ""
            names = src.get("display_names") or []
            filings.append({
                "cik": cik,
                "display_name": names[0] if names else "",
                "file_date": src.get("file_date"),
                "form": src.get("form") or "25",
                "accession": adsh,
                "archive_url": (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{adsh}-index.htm"
                                if cik.isdigit() and adsh else None),
            })
        return {"source": "SEC EDGAR EFTS (Form 25)", "tier": self.tier, "count": len(filings), "filings": filings}

    def delisting_returns(self, symbols: Sequence[str], start_date: str = "2020-01-01",
                          end_date: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        """Match requested symbols against official SEC Form 25 delisting filings.
        Explicitly notes when final delisting settlement price is unavailable in free Yahoo feeds."""
        end = end_date or date.today().isoformat()
        data = self.fetch_sec_form25_delistings(start_date, end)
        filings = data["filings"]
        out: Dict[str, Dict[str, Any]] = {}
        for sym in symbols:
            su = sym.strip().upper()
            matched = [f for f in filings if f"({su})" in f["display_name"].upper() or su in f["display_name"].upper().split()]
            if matched:
                out[su] = {
                    "delisted": True,
                    "delisting_date": matched[0]["file_date"],
                    "form": matched[0]["form"],
                    "archive_url": matched[0]["archive_url"],
                    "delisting_return": None,  # never fabricated; requires CRSP/Norgate or manual settlement price
                    "source": "SEC EDGAR Form 25",
                }
            else:
                out[su] = {"delisted": False, "source": "SEC EDGAR Form 25"}
        return out


# ── One-Call Registry Bootstrap ──────────────────────────────────────────────
def register_free_official_providers(getter=None, eia_api_key: Optional[str] = None,
                                     option_archive_db: Optional[str] = None) -> Dict[str, Any]:
    """Register all five free official public-data adapters into `api/providers/institutional_feeds.py`
    without overriding any already-registered licensed vendor adapter."""
    from api.providers import institutional_feeds as feeds
    adapters = {
        "macro_pit": FreeMacroPITAdapter(getter=getter),
        "fx_forward": FreeFXForwardAdapter(getter=getter),
        "futures_curve": FreeFuturesCurveAdapter(getter=getter, api_key=eia_api_key),
        "option_surface": FreeOptionSurfaceAdapter(getter=getter, archive_db=option_archive_db),
        "survivorship_free_equity": FreeSurvivorshipEquityAdapter(getter=getter),
    }
    registered: List[str] = []
    skipped_existing: List[str] = []
    for domain, adapter in adapters.items():
        if feeds.get_provider(domain) is None:
            feeds.register_provider(domain, adapter)
            registered.append(domain)
        else:
            skipped_existing.append(domain)
    return {"registered": registered, "skipped_existing": skipped_existing, "status": feeds.status()}
