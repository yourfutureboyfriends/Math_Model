"""
CFTC Commitments of Traders — non-commercial (speculative) positioning, legacy futures-only
report (publicreporting.cftc.gov dataset 6dca-aqww).

Contracts are selected by CFTC contract-market code. Matching by name (LIKE '%GOLD%') mixed
different markets — micro contracts, other exchanges — so the "latest" and "prior" rows
could come from different contracts: gold showed net SHORT 619 when speculators were net
long ~219,000, and week-on-week changes were differences between unrelated markets.

Extremes use the standard COT index: where the current net position sits within its own
3-year (156-week) range, 0-100. >= 90 = crowded long, <= 10 = crowded short. (A fixed
±200,000-contract threshold was applied to every market regardless of size.)
"""
from __future__ import annotations

from typing import Dict, List, Optional

DATASET = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
CONTRACTS = [
    ("E-mini S&P 500", "13874A", "Equity"),
    ("10-Year T-Note", "043602", "Rates"),
    ("Euro FX", "099741", "FX"),
    ("Gold (COMEX)", "088691", "Commodities"),
    ("WTI Crude (NYMEX)", "067651", "Commodities"),
]
LOOKBACK_WEEKS = 156
EXTREME_HIGH, EXTREME_LOW = 90.0, 10.0


def cot_index(net_history: List[float]) -> Optional[float]:
    """Current net (last element) as a 0-100 percentile of its range over the history."""
    if len(net_history) < 20:
        return None
    lo, hi = min(net_history), max(net_history)
    if hi == lo:
        return 50.0
    return round((net_history[-1] - lo) / (hi - lo) * 100, 1)


def summarize(name: str, code: str, asset_class: str, rows: List[Dict]) -> Optional[Dict]:
    """rows: newest first, as returned by the CFTC API."""
    rows = [r for r in rows if r.get("cftc_contract_market_code") == code]
    if not rows:
        return None
    def _net(r):
        return int(r["noncomm_positions_long_all"]) - int(r["noncomm_positions_short_all"])
    latest = rows[0]
    longs, shorts = int(latest["noncomm_positions_long_all"]), int(latest["noncomm_positions_short_all"])
    oi = int(latest.get("open_interest_all") or 0)
    net = longs - shorts
    history = [_net(r) for r in reversed(rows[:LOOKBACK_WEEKS])]
    idx = cot_index(history)
    return {
        "name": name, "code": code, "asset_class": asset_class,
        "market": latest.get("market_and_exchange_names"),
        "report_date": latest.get("report_date_as_yyyy_mm_dd", "")[:10],
        "speculator_longs": longs, "speculator_shorts": shorts, "net_position": net,
        "net_change": net - _net(rows[1]) if len(rows) > 1 else None,
        "open_interest": oi,
        "net_speculative_pct": round(net / oi * 100, 1) if oi else None,
        "cot_index": idx, "weeks_of_history": len(history),
        "positioning": "NET_LONG" if net > 0 else "NET_SHORT",
        "extreme_long": idx is not None and idx >= EXTREME_HIGH,
        "extreme_short": idx is not None and idx <= EXTREME_LOW,
        "extreme": idx is not None and (idx >= EXTREME_HIGH or idx <= EXTREME_LOW),
        # crowded positioning is read contrarian: a crowded short tends to be covered (fade it), a crowded long unwound
        "contrarian_signal": ("FADE_SHORT" if idx is not None and idx <= EXTREME_LOW else
                              "FADE_LONG" if idx is not None and idx >= EXTREME_HIGH else "NEUTRAL"),
    }


def fetch_cot() -> Dict:
    """CFTC Commitments of Traders positioning for the tracked futures contracts (Socrata API), summarised per
    contract.
    """
    import requests
    from concurrent.futures import ThreadPoolExecutor

    def _one(spec):
        name, code, ac = spec
        r = requests.get(DATASET, params={"cftc_contract_market_code": code, "$limit": LOOKBACK_WEEKS,
                                          "$order": "report_date_as_yyyy_mm_dd DESC"}, timeout=20)
        r.raise_for_status()
        return summarize(name, code, ac, r.json())

    with ThreadPoolExecutor(max_workers=len(CONTRACTS)) as pool:
        results = [x for x in pool.map(_one, CONTRACTS) if x]
    return {
        "report_date": max((c["report_date"] for c in results), default=None),
        "contracts": results,
        "extreme_positions": sum(1 for c in results if c["extreme"]),
        "methodology": ("Non-commercial positions, CFTC legacy futures-only report. COT index = current "
                        f"net position as a percentile of its {LOOKBACK_WEEKS}-week range; >= {EXTREME_HIGH:.0f} "
                        f"crowded long, <= {EXTREME_LOW:.0f} crowded short."),
        "source": "CFTC Public Reporting (dataset 6dca-aqww)",
    }


# ── Institutional Macro COT: TFF (gpe5-46if) + Disaggregated Commodities (72hh-3qpy) ──
TFF_DATASET = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
DISAGG_DATASET = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"

TFF_CONTRACTS = [
    ("3M SOFR", "134741", "Rates"),
    ("2-Year T-Note", "042601", "Rates"),
    ("5-Year T-Note", "044601", "Rates"),
    ("10-Year T-Note", "043602", "Rates"),
    ("30-Year T-Bond", "020601", "Rates"),
    ("E-mini S&P 500", "13874A", "Equity"),
    ("E-mini Nasdaq-100", "209742", "Equity"),
    ("E-mini Russell 2000", "239742", "Equity"),
    ("VIX Futures", "1170E1", "Volatility"),
    ("Euro FX", "099741", "FX"),
    ("Japanese Yen", "097741", "FX"),
    ("British Pound", "096742", "FX"),
    ("Swiss Franc", "092741", "FX"),
    ("Australian Dollar", "232741", "FX"),
    ("Canadian Dollar", "090741", "FX"),
    ("Mexican Peso", "095741", "FX"),
    ("Brazilian Real", "102741", "FX"),
]

DISAGG_CONTRACTS = [
    ("WTI Crude (NYMEX)", "067651", "Energy"),
    ("Henry Hub NatGas", "023651", "Energy"),
    ("RBOB Gasoline", "111659", "Energy"),
    ("ULSD Heating Oil", "022651", "Energy"),
    ("Gold (COMEX)", "088691", "Metals"),
    ("Silver (COMEX)", "084691", "Metals"),
    ("Copper (COMEX)", "085692", "Metals"),
    ("Corn (CBOT)", "002602", "Grains"),
    ("Wheat (CBOT)", "001602", "Grains"),
    ("Soybeans (CBOT)", "005602", "Grains"),
    ("Coffee C (ICE)", "083731", "Softs"),
]


def summarize_institutional(name: str, code: str, asset_class: str, rows: List[Dict], report_kind: str) -> Optional[Dict]:
    """Summarize CFTC TFF (Leveraged Funds + Asset Managers) or Disaggregated (Managed Money + Producer) positioning."""
    rows = [r for r in rows if r.get("cftc_contract_market_code") == code]
    if not rows:
        return None
    if report_kind == "tff":
        l_col, s_col = "lev_money_positions_long", "lev_money_positions_short"
        alt_l, alt_s = "asset_mgr_positions_long", "asset_mgr_positions_short"
        primary_label, secondary_label = "leveraged_funds", "asset_managers"
    else:
        l_col, s_col = "m_money_positions_long_all", "m_money_positions_short_all"
        alt_l, alt_s = "prod_merc_positions_long", "prod_merc_positions_short"
        primary_label, secondary_label = "managed_money", "producers_merchants"

    def _net(r, lc, sc):
        return int(r.get(lc) or 0) - int(r.get(sc) or 0)

    latest = rows[0]
    oi = int(latest.get("open_interest_all") or 0)
    net = _net(latest, l_col, s_col)
    sec_net = _net(latest, alt_l, alt_s)
    hist = [_net(r, l_col, s_col) for r in reversed(rows[:LOOKBACK_WEEKS])]
    idx = cot_index(hist)
    return {
        "name": name, "code": code, "asset_class": asset_class, "report_kind": report_kind,
        "report_date": str(latest.get("report_date_as_yyyy_mm_dd") or "")[:10],
        "primary_group": primary_label, "net_position": net,
        "net_change": net - _net(rows[1], l_col, s_col) if len(rows) > 1 else None,
        "secondary_group": secondary_label, "secondary_net": sec_net,
        "open_interest": oi, "net_pct_oi": round(net / oi * 100.0, 1) if oi else None,
        "cot_index": idx, "weeks_of_history": len(hist),
        "extreme_long": idx is not None and idx >= EXTREME_HIGH,
        "extreme_short": idx is not None and idx <= EXTREME_LOW,
        "extreme": idx is not None and (idx >= EXTREME_HIGH or idx <= EXTREME_LOW),
        "contrarian_signal": ("FADE_SHORT" if idx is not None and idx <= EXTREME_LOW else
                              "FADE_LONG" if idx is not None and idx >= EXTREME_HIGH else "NEUTRAL"),
    }


def fetch_cot_institutional(getter=None) -> Dict:
    """Fetch expanded 28-contract macro COT across CFTC TFF (rates/FX/equities/VIX) and
    Disaggregated Commodities (energy/metals/grains/softs) via keyless CFTC Socrata APIs."""
    from concurrent.futures import ThreadPoolExecutor
    if getter is None:
        import requests
        getter = requests.get

    tasks = [(TFF_DATASET, "tff", n, c, ac) for n, c, ac in TFF_CONTRACTS] + [
        (DISAGG_DATASET, "disaggregated", n, c, ac) for n, c, ac in DISAGG_CONTRACTS
    ]

    def _one(spec):
        url, kind, name, code, ac = spec
        r = getter(url, params={"cftc_contract_market_code": code, "$limit": LOOKBACK_WEEKS,
                                "$order": "report_date_as_yyyy_mm_dd DESC"}, timeout=20)
        r.raise_for_status()
        return summarize_institutional(name, code, ac, r.json(), kind)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = [x for x in pool.map(_one, tasks) if x]
    return {
        "report_date": max((c["report_date"] for c in results), default=None),
        "contract_count": len(results),
        "contracts": results,
        "extreme_positions": sum(1 for c in results if c["extreme"]),
        "sources": ["CFTC TFF Futures-Only (gpe5-46if)", "CFTC Disaggregated Futures-Only (72hh-3qpy)"],
    }
