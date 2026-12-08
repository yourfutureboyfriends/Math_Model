"""
Futures in the Quant Lab: continuous front-month contracts on free data, roll-corrected where a spot reference exists.

QuantConnect trades futures from paid, roll-adjusted contract data. Yahoo's free continuous series (ES=F, CL=F …) follow
the front month and jump at every roll: on 2 Dec 2026 the eight largest daily gaps between ES=F and the S&P 500 (1.1–
2.6%, against a normal 0.2%) all fell on the Monday after the quarterly roll. So:

* Each contract becomes a collateralised total-return instrument: daily return = futures return + the account's cash
  rate (a futures position costs no cash, so the collateral keeps earning — the same construction as FX pairs).
* Contracts with a spot reference (equity indices; gold and silver through their spot ETFs) have their roll-day jumps
  replaced by the reference's return on that day: a day inside the roll window whose futures-minus-spot gap is far
  outside its normal range.
* Contracts without one (crude, gas, rates, grains, currencies) are used as quoted; each run says how many roll windows
  its history spans, so the reader knows the series is unadjusted there.

Margin: a per-contract maintenance fraction (exchange levels are higher in stress; this is typical, not live).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Contract:
    root: str
    name: str
    sector: str
    multiplier: float
    roll_months: Tuple[int, ...]       # months the front contract expires (the roll happens in the days before)
    proxy: Optional[str]               # a spot reference on Yahoo, for roll correction
    margin: float                      # maintenance margin as a fraction of notional (typical)
    tick_bps: float                    # half the usual bid–ask, in basis points of price


Q = (3, 6, 9, 12)
ALL = tuple(range(1, 13))
CONTRACTS: Dict[str, Contract] = {c.root: c for c in (
    Contract("ES", "E-mini S&P 500", "Equity index", 50, Q, "^GSPC", 0.06, 0.3),
    Contract("NQ", "E-mini Nasdaq-100", "Equity index", 20, Q, "^NDX", 0.07, 0.3),
    Contract("YM", "E-mini Dow", "Equity index", 5, Q, "^DJI", 0.06, 0.4),
    Contract("RTY", "E-mini Russell 2000", "Equity index", 50, Q, "^RUT", 0.07, 0.5),
    Contract("GC", "Gold", "Metals", 100, (2, 4, 6, 8, 10, 12), "GLD", 0.08, 0.5),
    Contract("SI", "Silver", "Metals", 5000, (3, 5, 7, 9, 12), "SLV", 0.10, 1.0),
    Contract("HG", "Copper", "Metals", 25000, (3, 5, 7, 9, 12), None, 0.08, 1.0),
    Contract("CL", "WTI crude oil", "Energy", 1000, ALL, None, 0.10, 1.0),
    Contract("NG", "Natural gas", "Energy", 10000, ALL, None, 0.15, 2.0),
    Contract("ZN", "10-year T-note", "Rates", 1000, Q, None, 0.025, 0.2),
    Contract("ZB", "30-year T-bond", "Rates", 1000, Q, None, 0.04, 0.3),
    Contract("ZF", "5-year T-note", "Rates", 1000, Q, None, 0.015, 0.2),
    Contract("ZT", "2-year T-note", "Rates", 2000, Q, None, 0.007, 0.2),
    Contract("ZC", "Corn", "Grains", 50, (3, 5, 7, 9, 12), None, 0.06, 2.0),
    Contract("ZW", "Wheat", "Grains", 50, (3, 5, 7, 9, 12), None, 0.07, 2.0),
    Contract("ZS", "Soybeans", "Grains", 50, (1, 3, 5, 7, 8, 9, 11), None, 0.06, 2.0),
    Contract("6E", "Euro FX", "Currencies", 125000, Q, None, 0.03, 0.5),
    Contract("6J", "Japanese yen", "Currencies", 12500000, Q, None, 0.04, 0.5),
)}

_FUT = re.compile(r"^([A-Z0-9]{1,4})=F$")


def yahoo(root_or_symbol: str) -> str:
    """'ES', 'es', 'ES=F' or a QuantConnect name ('SP500EMini', 'Futures.Indices.SP_500_E_MINI') → 'ES=F'."""
    s = str(root_or_symbol).strip()
    if _FUT.match(s.upper()):
        return s.upper()
    key = s.split(".")[-1].replace("_", "").upper()
    root = QC_NAMES.get(key, s.upper())
    if root not in CONTRACTS:
        raise ValueError(f"Unknown future '{root_or_symbol}'. Available: {', '.join(sorted(CONTRACTS))} "
                         "(continuous front month; free data).")
    return f"{root}=F"


def is_future(sym: str) -> bool:
    m = _FUT.match(str(sym).upper())
    return bool(m and m.group(1) in CONTRACTS)


def contract(sym: str) -> Contract:
    return CONTRACTS[_FUT.match(sym.upper()).group(1)]


# QuantConnect's Futures.* names (normalised: upper case, no underscores) → our roots
QC_NAMES = {
    "SP500EMINI": "ES", "NASDAQ100EMINI": "NQ", "DOW30EMINI": "YM", "RUSSELL2000EMINI": "RTY",
    "GOLD": "GC", "SILVER": "SI", "COPPER": "HG", "CRUDEOILWTI": "CL", "NATURALGAS": "NG",
    "Y10TREASURYNOTE": "ZN", "Y30TREASURYBOND": "ZB", "Y5TREASURYNOTE": "ZF", "Y2TREASURYNOTE": "ZT",
    "CORN": "ZC", "WHEAT": "ZW", "SOYBEANS": "ZS", "EUR": "6E", "JPY": "6J",
}


def in_roll_window(idx: pd.DatetimeIndex, months: Tuple[int, ...]) -> np.ndarray:
    """True on days from the 5th to the 28th of a contract month, and on the first trading days of the next month
    (Yahoo switches contracts on its own schedule inside that span)."""
    m = np.asarray(idx.month)
    d = np.asarray(idx.day)
    nxt = np.isin(((m - 2) % 12) + 1, months) & (d <= 3)
    return (np.isin(m, months) & (d >= 5) & (d <= 28)) | nxt


def roll_corrected(fut_ret: pd.Series, proxy_ret: Optional[pd.Series], months: Tuple[int, ...],
                   z: float = 6.0, floor: float = 0.004) -> Tuple[pd.Series, int]:
    """Futures returns with roll jumps replaced by the spot reference's return on those days.

    A day is a roll jump when it falls in the roll window and its futures-minus-spot gap exceeds `z` robust standard
    deviations of the gap (median absolute deviation × 1.4826), and at least `floor` in absolute terms. Returns the
    corrected series and the number of days replaced. Without a reference, the series is returned unchanged."""
    if proxy_ret is None:
        return fut_ret, 0
    p = proxy_ret.reindex(fut_ret.index)
    gap = fut_ret - p
    ok = gap.notna()
    if ok.sum() < 60:
        return fut_ret, 0
    g = gap[ok]
    scale = 1.4826 * float((g - g.median()).abs().median()) or float(g.std())
    jump = ok & (gap.abs() > max(z * scale, floor)) & pd.Series(in_roll_window(fut_ret.index, months), index=fut_ret.index)
    out = fut_ret.where(~jump, p)
    return out, int(jump.sum())


def roll_windows_spanned(idx: pd.DatetimeIndex, months: Tuple[int, ...]) -> int:
    """How many contract months (rolls) the history covers."""
    if not len(idx):
        return 0
    per = pd.PeriodIndex(idx, freq="M").unique()
    return int(sum(1 for p in per if p.month in months))


def is_roll_adjusted(sym: str) -> bool:
    """True when `sym` has roll-jump adjustment (spot proxy, a licensed FuturesCurveProvider, or
    free EIA multi-contract history for CL/NG when EIA_API_KEY is configured)."""
    if not is_future(sym):
        return False
    c = contract(sym)
    if c.proxy is not None:
        return True
    from api.providers.institutional_feeds import get_provider
    prov = get_provider("futures_curve")
    if prov is None:
        return False
    if getattr(prov, "tier", "licensed") == "free_official":
        return c.root in getattr(prov, "EIA_SERIES", {}) and bool(getattr(prov, "_eia_key", lambda: "")())
    return True


def promotion_eligible(sym: str) -> Tuple[bool, Optional[str]]:
    """Fail-closed check: unadjusted Yahoo front-month futures (`proxy=None` without a licensed
    FuturesCurveProvider) are `research_unadjusted_only` and blocked from promotion/handoff."""
    if not is_future(sym):
        return True, None
    if is_roll_adjusted(sym):
        return True, None
    return False, f"{sym} is research_unadjusted_only (unadjusted Yahoo front-month series without roll adjustment)"
