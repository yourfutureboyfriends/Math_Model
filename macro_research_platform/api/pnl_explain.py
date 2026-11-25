"""
Daily P&L explained: why the fund made or lost money today, refreshed through the day.

For each position held, in the fund's base currency:

  price P&L   quantity × (price now − previous close) at today's FX rate; a position opened today counts from its
              entry price instead of the previous close
  FX P&L      for a listing in another currency: quantity × previous close × (today's rate − yesterday's rate)
  explained   price P&L split by a one-year daily regression of the stock on SPY and on its sector's SPDR ETF over SPY:
                market    β_market × SPY's move today × the position's value
                sector    β_sector × (sector ETF's move − SPY's move) × value
                specific  what is left: the stock's own news
              Funds, futures, currencies and crypto have no sector leg (market and specific only).

Rolled up by book, asset class and sector, with the largest contributors and detractors, in currency and in basis
points of NAV. Prices come from the platform's quote (live where available, Yahoo otherwise, a backup source when Yahoo
is down — each position says which).

Limits, stated on the page: positions are as held now (a position sold today is not in the book, so its P&L is not
here); a non-US listing closed hours before SPY moved, so its market leg is measured against a stale SPY day.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

SECTOR_ETF = {"Technology": "XLK", "Financial Services": "XLF", "Healthcare": "XLV", "Energy": "XLE", "Industrials": "XLI",
              "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP", "Utilities": "XLU", "Basic Materials": "XLB",
              "Real Estate": "XLRE", "Communication Services": "XLC"}


def betas(stock, spy, sector=None) -> Dict[str, Optional[float]]:
    """OLS of daily stock returns on SPY and (sector − SPY). Inputs are aligned pandas Series of daily returns."""
    import numpy as np
    import pandas as pd
    cols = {"y": stock, "m": spy} | ({"s": sector - spy} if sector is not None else {})
    df = pd.DataFrame(cols).dropna()
    if len(df) < 60:
        return {"market": None, "sector": None, "obs": len(df)}
    X = np.column_stack([np.ones(len(df))] + [df[c].to_numpy() for c in ("m", "s") if c in df])
    b, *_ = np.linalg.lstsq(X, df["y"].to_numpy(), rcond=None)
    return {"market": float(b[1]), "sector": float(b[2]) if sector is not None else None, "obs": len(df)}


def explain_position(p: Dict[str, Any], q: Dict[str, Any], b: Dict[str, Optional[float]], r_spy: Optional[float],
                     r_sector: Optional[float], fx_prev: Optional[float], today: date) -> Dict[str, Any]:
    """One position's P&L today. `q`: quote (price, previous_close); `b`: betas; `r_spy`, `r_sector`: today's returns;
    `fx_prev`: yesterday's base-per-unit rate (None when the listing is in the base currency)."""
    qty = float(p.get("quantity") or 0)
    rate = p.get("fx_rate_to_base") or 1.0
    price, prev = q.get("price"), q.get("previous_close")
    entry = str(p.get("entry_date") or "")[:10]
    opened_today = entry == today.isoformat() and p.get("avg_cost")
    start = float(p["avg_cost"]) if opened_today else prev
    out = {"symbol": p["symbol"], "book": p.get("book") or "Macro", "asset_class": p.get("asset_class") or "Unassigned",
           "quantity": qty, "price": price, "start_price": start, "opened_today": bool(opened_today),
           "currency": p.get("currency"), "market_value": p.get("market_value"), "quote_source": q.get("source"),
           "backup_price": bool(q.get("fallback"))}
    if price is None or start is None or not qty:
        return out | {"priced": False, "reason": "no price or previous close"}
    move = price / start - 1 if start else None
    price_pnl = qty * (price - start) * rate
    fx_pnl = qty * start * (rate - fx_prev) if fx_prev is not None and not opened_today else 0.0
    value_start = qty * start * rate                                   # the position's value at the start of the day
    mkt = sec = None
    if b.get("market") is not None and r_spy is not None:
        mkt = b["market"] * r_spy * value_start
        if b.get("sector") is not None and r_sector is not None:
            sec = b["sector"] * (r_sector - r_spy) * value_start
    spec = price_pnl - (mkt or 0.0) - (sec or 0.0) if mkt is not None else None
    return out | {"priced": True, "move": move, "price_pnl": price_pnl, "fx_pnl": fx_pnl, "pnl": price_pnl + fx_pnl,
                  "market": mkt, "sector": sec, "specific": spec, "beta_market": b.get("market"), "beta_sector": b.get("sector")}


def _sum(rows: List[Dict[str, Any]], key: str) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for r in rows:
        if r.get("priced"):
            out[r.get(key) or "Unassigned"] = out.get(r.get(key) or "Unassigned", 0.0) + r["pnl"]
    return dict(sorted(out.items(), key=lambda kv: kv[1]))


def summarise(rows: List[Dict[str, Any]], nav: Optional[float]) -> Dict[str, Any]:
    priced = [r for r in rows if r.get("priced")]
    total = sum(r["pnl"] for r in priced)
    comp = {"market": sum(r["market"] or 0 for r in priced if r.get("market") is not None),
            "sector": sum(r["sector"] or 0 for r in priced if r.get("sector") is not None),
            "specific": sum(r["specific"] for r in priced if r.get("specific") is not None),
            "fx": sum(r["fx_pnl"] for r in priced),
            "unexplained": sum(r["price_pnl"] for r in priced if r.get("specific") is None)}
    bps = (lambda v: v / nav * 1e4) if nav else (lambda v: None)
    for r in priced:
        r["pnl_bps"] = bps(r["pnl"])
    ordered = sorted(priced, key=lambda r: r["pnl"])
    return {"total": total, "total_bps": bps(total), "components": comp, "components_bps": {k: bps(v) for k, v in comp.items()},
            "by_book": _sum(priced, "book"), "by_asset_class": _sum(priced, "asset_class"), "by_sector": _sum(priced, "sector_name"),
            "contributors": [r["symbol"] for r in ordered[::-1][:5] if r["pnl"] > 0],
            "detractors": [r["symbol"] for r in ordered[:5] if r["pnl"] < 0],
            "priced": len(priced), "unpriced": [r["symbol"] for r in rows if not r.get("priced")]}


def fx_move(ccy: str, base: str, cache: Dict[str, Optional[float]]) -> Optional[float]:
    """Today's move of the listing currency against the base currency, from the live pair quote (e.g. GBPUSD=X): the
    daily FX history only has yesterday's close until the day ends. None for the base currency itself."""
    from api.markets import minor_unit_factor
    from api.marketdata import core
    major, _ = minor_unit_factor(ccy or "USD")
    if major.upper() == base.upper():
        return None
    pair = f"{major.upper()}{base.upper()}=X"
    if pair not in cache:
        try:
            q = core.quote(pair)
            cache[pair] = q["price"] / q["previous_close"] - 1 if q.get("price") and q.get("previous_close") else None
        except Exception:                                                      # noqa: BLE001
            cache[pair] = None
    return cache[pair]


def explain(positions: List[Dict[str, Any]], base: str, nav: Optional[float], today: Optional[date] = None) -> Dict[str, Any]:
    """The day's P&L for enriched positions (book._enrich_positions output)."""
    import pandas as pd
    from api.marketdata import core
    from api.marketdata.basket_index import _closes
    today = today or date.today()
    held = [p for p in positions if p.get("symbol") and float(p.get("quantity") or 0)]
    if not held:
        return {"positions": 0, "rows": [], "note": "No positions in this fund."}
    syms = sorted({str(p["symbol"]).upper() for p in held})

    def info(s):
        try:
            q = core.quote(s)
        except Exception as e:                                                 # noqa: BLE001
            q = {"error": str(e)[:120]}
        try:
            i = core._info(s)
            sector = i.get("sector") if (i.get("quoteType") or "").upper() == "EQUITY" else None
        except Exception:                                                      # noqa: BLE001
            sector = None
        return s, q, sector
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = {s: (q, sec) for s, q, sec in ex.map(info, syms)}
    etfs = sorted({SECTOR_ETF[sec] for _, sec in got.values() if sec in SECTOR_ETF})
    spy_q = core.quote("SPY")
    r_spy = spy_q["price"] / spy_q["previous_close"] - 1 if spy_q.get("price") and spy_q.get("previous_close") else None
    etf_r: Dict[str, Optional[float]] = {}
    for e in etfs:
        try:
            eq = core.quote(e)
            etf_r[e] = eq["price"] / eq["previous_close"] - 1 if eq.get("price") and eq.get("previous_close") else None
        except Exception:                                                      # noqa: BLE001
            etf_r[e] = None
    hist = core._cached(f"pnlx:hist:{','.join(syms + etfs)}", 6 * 3600,
                        lambda: {k: [[d.strftime("%Y-%m-%d"), float(v)] for d, v in s.dropna().items()]
                                 for k, s in _closes(list(dict.fromkeys(syms + etfs + ["SPY"])), "1y").items()})
    rets = {k: pd.Series({pd.Timestamp(d): v for d, v in pts}).pct_change() for k, pts in hist.items()}
    rows = []
    fx_cache: Dict[str, Optional[float]] = {}
    for p in held:
        s = str(p["symbol"]).upper()
        q, sec = got[s]
        etf = SECTOR_ETF.get(sec or "")
        b = betas(rets[s], rets["SPY"], rets.get(etf)) if s in rets and "SPY" in rets else {"market": None, "sector": None}
        fx_prev = None
        ccy = p.get("currency") or "USD"
        r_fx = fx_move(ccy, base, fx_cache)
        if p.get("fx_rate_to_base") and r_fx is not None:
            fx_prev = p["fx_rate_to_base"] / (1 + r_fx)           # yesterday's rate, from the pair's move today
        r = explain_position(p, q, b, r_spy, etf_r.get(etf) if etf else None, fx_prev, today)
        rows.append(r | {"sector_name": sec or ("Fund / other" if (q.get("type") or "") in ("ETF", "Fund") else (sec or "Other")),
                         "sector_etf": etf, "quote_error": q.get("error")})
    out = summarise(rows, nav)
    notes = []
    if any(r.get("backup_price") for r in rows):
        notes.append("Some prices come from a backup source because Yahoo is unavailable — see each position.")
    if out["unpriced"]:
        notes.append(f"No price now for {', '.join(out['unpriced'])}; left out of the total.")
    if any((r.get("currency") or "USD").upper() not in ("USD", base.upper()) for r in rows):
        notes.append("Non-US listings closed hours before SPY's move; their market leg compares different hours.")
    return {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "base_currency": base, "nav": nav,
            "spy_move": r_spy, "sector_moves": etf_r, "positions": len(held), "rows": sorted(rows, key=lambda r: -abs(r.get("pnl") or 0)),
            **out, "notes": notes,
            "method": "Price P&L since the previous close (entry price for a position opened today) at today's FX; FX P&L on "
                      "foreign listings; market and sector legs from one-year daily betas to SPY and the sector's SPDR ETF; "
                      "specific = the rest. Positions as held now: today's sales are not included."}
