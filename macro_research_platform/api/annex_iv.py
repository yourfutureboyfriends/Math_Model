"""
AIFMD Annex IV transparency return — a draft compiled from the fund's own data, for compliance to check and file.

An alternative investment fund manager reports each fund to its regulator periodically (AIFMD art. 24 and Annex IV of
the Level 2 Regulation; in the UK through the FCA's RegData, for small registered managers annually). This module
compiles the main sections from what the platform holds; it does not file anything and the figures must be checked
against the regulator's current form before submission.

  identification   fund, base currency, reporting period, NAV, assets under management (gross value of positions)
  instruments      main instruments by asset class; principal exposures (top 10 names) and the five largest
                   concentrations (asset classes), each as % of NAV
  geography        % of NAV by Annex IV region — by listing exchange (an ETF counts where it is listed: check
                   look-through exposure)
  investors        number of investors and the share held by the five largest (the capital register)
  portfolio        % of the portfolio that could be sold within each Annex IV period (≤1 day, 2–7, 8–30, 31–90,
  liquidity        91–180, 181–365 days, longer) at 20% of average daily volume (api/liquidity_stress.py's model)
  investor         % of NAV investors could redeem within each period: all of it at the next monthly dealing date
  liquidity        (8–30 days) under the fund's terms
  leverage         gross and commitment methods (exposure ÷ NAV, cash excluded). The book holds no derivatives, so both
                   are the sum of positions' values; netting and hedging are not modelled — said in the gaps.
  gaps             everything the draft could not establish (no asset class, no volume, an unknown region …)

  workflow         the PM (or compliance) prepares a finished period; compliance — not the preparer — approves it for
                   filing, which freezes it. Filing itself happens on the regulator's system.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

PERIOD_RE = r"^\d{4}(-H[12]|-Q[1-4])?$"
LIQ_BUCKETS = [("≤ 1 day", 0, 1), ("2–7 days", 1, 7), ("8–30 days", 7, 30), ("31–90 days", 30, 90), ("91–180 days", 90, 180),
               ("181–365 days", 180, 365), ("> 365 days", 365, None)]
EEA = set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE NO IS LI".split())
EUROPE_OTHER = set("GB CH TR RU UA RS JE GG IM".split())
MIDDLE_EAST = set("SA AE IL QA KW BH OM JO LB".split())
AFRICA = set("ZA EG NG MA KE GH TN".split())
NORTH_AMERICA = {"US", "CA", "MX"}
SOUTH_AMERICA = set("BR AR CL CO PE UY VE".split())
DEALING_DAYS = 21                 # monthly dealing, no notice: redeemable within the 8–30 day period
_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def period_end(period: str) -> date:
    if not re.match(PERIOD_RE, period or ""):
        raise ValueError("period is YYYY (a year), YYYY-H1/H2 or YYYY-Q1…Q4")
    y = int(period[:4])
    if len(period) == 4:
        return date(y, 12, 31)
    if period[5] == "H":
        return date(y, 6, 30) if period[6] == "1" else date(y, 12, 31)
    q = int(period[6])
    return {1: date(y, 3, 31), 2: date(y, 6, 30), 3: date(y, 9, 30), 4: date(y, 12, 31)}[q]


def region(symbol: str) -> Optional[str]:
    from api.marketdata.countries import country_of_symbol
    s = (symbol or "").upper()
    if s.endswith("=X") or s.startswith("^"):
        return None                                   # FX and indices: no single region
    c = country_of_symbol(s) or ("US" if "." not in s else "")
    if not c:
        return None
    if c in EEA:
        return "EEA"
    if c in EUROPE_OTHER:
        return "Europe (non-EEA)"
    if c in MIDDLE_EAST:
        return "Middle East"
    if c in AFRICA:
        return "Africa"
    if c in NORTH_AMERICA:
        return "North America"
    if c in SOUTH_AMERICA:
        return "South America"
    return "Asia and Pacific"


def _pct(v: float, nav: float) -> Optional[float]:
    return round(v / nav, 4) if nav else None


def compile_return(period: str, fund: Dict[str, Any], positions: List[Dict[str, Any]], cash: float, nav: float,
                   adv: Dict[str, Optional[float]], balances: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The draft return. positions: [{symbol, quantity, market_value, asset_class}] in the base currency."""
    from api import liquidity
    gaps: List[str] = []
    held = [p for p in positions if p.get("market_value") is not None]
    gross = sum(abs(float(p["market_value"])) for p in held)
    # instruments and concentrations
    by_class: Dict[str, float] = {}
    for p in held:
        k = p.get("asset_class") or "Unassigned"
        by_class[k] = by_class.get(k, 0.0) + abs(float(p["market_value"]))
    if "Unassigned" in by_class:
        gaps.append("Some positions have no asset class: set one on each position.")
    names: Dict[str, float] = {}
    for p in held:
        s = str(p["symbol"]).upper()
        names[s] = names.get(s, 0.0) + float(p["market_value"])
    exposures = [{"symbol": s, "position": "long" if v >= 0 else "short", "value": round(v, 2), "pct_nav": _pct(abs(v), nav)}
                 for s, v in sorted(names.items(), key=lambda kv: -abs(kv[1]))[:10]]
    classes = [{"asset_class": k, "value": round(v, 2), "pct_nav": _pct(v, nav)} for k, v in sorted(by_class.items(), key=lambda kv: -kv[1])]
    # geography
    geo: Dict[str, float] = {}
    for s, v in names.items():
        r = region(s)
        if r is None:
            gaps.append(f"{s}: no region (FX or index) — not in the geographical breakdown.")
            continue
        geo[r] = geo.get(r, 0.0) + abs(v)
    geography = [{"region": k, "pct_nav": _pct(v, nav)} for k, v in sorted(geo.items(), key=lambda kv: -kv[1])]
    # investors
    held_inv = sorted((b for b in balances if (b.get("balance") or 0) > 0), key=lambda b: -b["balance"])
    total_inv = sum(b["balance"] for b in held_inv)
    investors = {"count": len(held_inv), "top5_share": round(sum(b["balance"] for b in held_inv[:5]) / total_inv, 4) if total_inv else None}
    if not held_inv:
        gaps.append("No investors in the capital register: investor concentration can't be reported.")
    # portfolio liquidity: share of the portfolio (gross value) sold within each period, at 20% of volume
    sold_by: List[float] = []
    days: Dict[str, Optional[float]] = {}
    for s, v in names.items():
        if v < 0:
            continue
        q = sum(float(p.get("quantity") or 0) for p in held if str(p["symbol"]).upper() == s)
        if liquidity.no_exchange_volume(s):
            days[s] = 1.0
        elif adv.get(s):
            days[s] = max(q / (liquidity.PARTICIPATION * adv[s]), 0.0)
        else:
            days[s] = None
            gaps.append(f"{s}: no volume data — counted in the longest liquidity period.")
    longs = {s: v for s, v in names.items() if v >= 0}
    base = sum(longs.values()) + max(cash, 0.0)
    prev = 0.0
    portfolio_liq = []
    for label, _, hi in LIQ_BUCKETS:
        if hi is None:
            cum = base
        else:
            cum = max(cash, 0.0) + sum(v * (min(1.0, hi / days[s]) if days[s] else 1.0) if days[s] is not None else 0.0
                                       for s, v in longs.items())
        portfolio_liq.append({"period": label, "pct": round((cum - prev) / base, 4) if base else None})
        prev = cum
    investor_liq = [{"period": label, "pct": 1.0 if lo < DEALING_DAYS <= (hi or 1e9) else 0.0} for label, lo, hi in LIQ_BUCKETS]
    # True AIFMD Gross & Commitment leverage across cash and derivatives:
    #   Gross = sum(|market_value| or derivative delta-adjusted notional), excluding base-currency cash
    #   Commitment = nets opposing directional exposures on identical underlying & deducts FX forward hedges
    deriv_gross = 0.0
    hedge_offset = 0.0
    has_derivs = False
    for p in held:
        ac = str(p.get("asset_class") or "").lower()
        mv = float(p.get("market_value") or 0.0)
        if ac in ("future", "option", "swap", "fx_forward", "ndf"):
            has_derivs = True
            meta = p.get("instrument_meta") or {}
            delta = float(meta.get("delta") if isinstance(meta, dict) and meta.get("delta") is not None else 1.0)
            adj_notional = abs(mv * delta)
            deriv_gross += adj_notional
            if ac in ("fx_forward", "ndf") and (isinstance(meta, dict) and meta.get("hedge", True)):
                hedge_offset += adj_notional
    cash_gross = sum(abs(float(p.get("market_value") or 0.0)) for p in held
                     if str(p.get("asset_class") or "").lower() not in ("future", "option", "swap", "fx_forward", "ndf"))
    aifmd_gross = cash_gross + deriv_gross
    aifmd_commitment = max(0.0, cash_gross + deriv_gross - hedge_offset)
    leverage = {
        "gross": round(aifmd_gross / nav, 4) if nav else None,
        "commitment": round(aifmd_commitment / nav, 4) if nav else None,
    }
    leverage_detail = {"derivatives_included": has_derivs, "hedging_offset": round(hedge_offset, 2)}
    if not has_derivs:
        gaps.append("Leverage: no derivative positions currently held; commitment method equals the gross method.")
    gaps.append("Geography is by listing exchange: an ETF counts where it is listed — check look-through exposure.")
    return {"period": period, "period_end": period_end(period).isoformat(),
            "identification": {"fund": fund.get("name"), "base_currency": fund.get("currency"), "nav": round(nav, 2),
                               "aum": round(aifmd_gross, 2), "positions": len(names)},
            "instruments": classes[:5], "principal_exposures": exposures, "concentrations": classes[:5],
            "geography": geography, "investors": investors, "portfolio_liquidity": portfolio_liq,
            "investor_liquidity": investor_liq, "leverage": leverage, "leverage_detail": leverage_detail,
            "gaps": list(dict.fromkeys(gaps)), "compiled_at": _now()}


def export_esma_xml(compiled: Dict[str, Any]) -> str:
    """Serialize a compiled Annex IV return into ESMA/FCA-structured XML (draft for RegData submission)."""
    from xml.sax.saxutils import escape
    ident = compiled.get("identification") or {}
    lev = compiled.get("leverage") or {}
    inv = compiled.get("investors") or {}
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<AIFReportingInfo ReportingMemberState="GB" Version="1.2">',
        '  <AIFRecordInfo>',
        f'    <ReportingPeriod>{escape(str(compiled.get("period") or ""))}</ReportingPeriod>',
        f'    <ReportingPeriodEndDate>{escape(str(compiled.get("period_end") or ""))}</ReportingPeriodEndDate>',
        f'    <AIFName>{escape(str(ident.get("fund") or ""))}</AIFName>',
        f'    <BaseCurrency>{escape(str(ident.get("base_currency") or "USD"))}</BaseCurrency>',
        f'    <AIFNetAssetValue>{ident.get("nav") or 0}</AIFNetAssetValue>',
        f'    <AUMAmountInBaseCurrency>{ident.get("aum") or 0}</AUMAmountInBaseCurrency>',
        '    <LeverageAIF>',
        f'      <GrossMethodRate>{lev.get("gross") if lev.get("gross") is not None else 0}</GrossMethodRate>',
        f'      <CommitmentMethodRate>{lev.get("commitment") if lev.get("commitment") is not None else 0}</CommitmentMethodRate>',
        '    </LeverageAIF>',
        '    <InvestorConcentration>',
        f'      <InvestorCount>{inv.get("count") or 0}</InvestorCount>',
        f'      <TopFiveBeneficialOwnersShare>{inv.get("top5_share") if inv.get("top5_share") is not None else 0}</TopFiveBeneficialOwnersShare>',
        '    </InvestorConcentration>',
        '  </AIFRecordInfo>',
        '</AIFReportingInfo>',
    ]
    return "\n".join(lines)


# ── workflow ────────────────────────────────────────────────────────────────
@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("CREATE TABLE IF NOT EXISTS annex_iv_returns (period TEXT PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL "
                      "DEFAULT 'draft', prepared_by TEXT NOT NULL, prepared_at TEXT NOT NULL, approved_by TEXT, approved_at TEXT, note TEXT)")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def get(period: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM annex_iv_returns WHERE period = ?", (period,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["data"] = json.loads(d["data"])
    return d


def prepare(period: str, by: str, data: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    end = period_end(period)
    if (today or date.today()) <= end:
        raise ValueError(f"{period} ends {end.isoformat()}: prepare it after the period")
    old = get(period)
    if old and old["status"] == "approved":
        raise ValueError(f"{period} is already approved for filing")
    with _conn() as c:
        c.execute("INSERT INTO annex_iv_returns (period, data, prepared_by, prepared_at) VALUES (?,?,?,?) ON CONFLICT(period) DO UPDATE SET "
                  "data = excluded.data, prepared_by = excluded.prepared_by, prepared_at = excluded.prepared_at",
                  (period, json.dumps(data), by, _now()))
    return get(period)


def approve(period: str, by: str, note: str) -> Dict[str, Any]:
    r = get(period)
    if not r:
        raise ValueError(f"no return prepared for {period}")
    if r["status"] == "approved":
        raise ValueError(f"{period} is already approved for filing")
    if by == r["prepared_by"]:
        raise PermissionError("the person who prepared the return can't approve it")
    if not (note or "").strip():
        raise ValueError("note what was checked (and the gaps' treatment) before approving")
    with _conn() as c:
        c.execute("UPDATE annex_iv_returns SET status = 'approved', approved_by = ?, approved_at = ?, note = ? WHERE period = ?",
                  (by, _now(), note.strip(), period))
    return get(period)


def listing() -> List[Dict[str, Any]]:
    with _conn() as c:
        return [{k: r[k] for k in ("period", "status", "prepared_by", "prepared_at", "approved_by", "approved_at", "note")}
                for r in c.execute("SELECT * FROM annex_iv_returns ORDER BY period DESC")]
