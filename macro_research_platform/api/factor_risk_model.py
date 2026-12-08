"""
The fund's factor risk model (assembly; the math is api/calculations/factor_risk.py).

Factors: the platform's nine (market, size, value, momentum, rates, credit, commodities, dollar, volatility — the same
definitions and orthogonalisation the factor-exposure panel uses), plus a sector factor for each sector the book holds:
the sector's SPDR ETF over SPY, residualised on the core factors. A stock loads on its own sector factor only.
Two years of daily returns (Yahoo, or the backup store when Yahoo is down); covariances and specific variances are
exponentially weighted (half-life 63 days).

Positions are valued in the fund's base currency; their returns are in the listing currency (currency moves are not a
factor here — stated on the page). A position with under 120 days of history is listed as not modelled.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

import numpy as np

from api.calculations import factor_risk as fr

SECTOR_ETF = {"Technology": "XLK", "Financial Services": "XLF", "Healthcare": "XLV", "Energy": "XLE", "Industrials": "XLI",
              "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP", "Utilities": "XLU", "Basic Materials": "XLB",
              "Real Estate": "XLRE", "Communication Services": "XLC"}
MIN_OBS = 120


def build_factors(rets, sectors: List[str], fx_factors: Optional[List[str]] = None):
    """Factor return matrix (DataFrame, dates × factors) from daily ticker returns: the platform's nine factors
    (orthogonalised on market and rates), sector spreads (sector ETF − SPY), plus optional currency factors
    (`fx:{CCY}` columns present in `rets`)."""
    import pandas as pd
    from api.calculations.factor_model import FACTOR_DEFINITIONS, orthogonalize_factors
    raw: Dict[str, Any] = {}
    for f, (long, short) in FACTOR_DEFINITIONS.items():
        if long in rets and (short is None or short in rets):
            raw[f] = rets[long] - (rets[short] if short else 0)
    for etf in sectors:
        if etf in rets and "SPY" in rets:
            raw[f"sector:{etf}"] = rets[etf] - rets["SPY"]
    for fx_col in (fx_factors or []):
        if fx_col in rets:
            raw[fx_col] = rets[fx_col]
    df = pd.DataFrame(raw).dropna()
    ortho = orthogonalize_factors({k: df[k].to_numpy() for k in df.columns})
    return pd.DataFrame(ortho, index=df.index)[list(df.columns)]


def model(positions: List[Dict[str, Any]], rets, info: Dict[str, Optional[str]], nav: Optional[float],
          base_currency: str = "USD") -> Dict[str, Any]:
    """Risk of `positions` (symbol, market_value in base, book, optional currency) given daily returns `rets`
    (DataFrame, a column per ticker incl. factor tickers and optional `fx:{CCY}` currency returns) and each
    symbol's sector ETF in `info`."""
    from api.calculations.factor_model import FACTOR_LABELS, FACTOR_PROXIES
    base = (base_currency or "USD").upper()
    held: Dict[str, Dict[str, Any]] = {}
    for p in positions:
        mv = p.get("market_value")
        if isinstance(mv, (int, float)) and mv and p.get("symbol"):
            s = str(p["symbol"]).upper()
            h = held.setdefault(s, {"symbol": s, "market_value": 0.0, "books": set(),
                                    "currency": str(p.get("currency") or base).upper()})
            h["market_value"] += float(mv)
            h["books"].add(p.get("book") or "Macro")
    if not held:
        return {"available": False, "reason": "No positions with a market value in this fund."}
    sectors = sorted({e for e in info.values() if e})
    fx_cols = sorted({f"fx:{h['currency']}" for h in held.values()
                      if h["currency"] != base and f"fx:{h['currency']}" in rets})
    F_df = build_factors(rets, sectors, fx_factors=fx_cols)
    names = list(F_df.columns)
    rows, B, x, s, skipped = [], [], [], [], []
    for sym, h in held.items():
        if sym not in rets:
            skipped.append({"symbol": sym, "market_value": h["market_value"], "reason": "no price history"})
            continue
        joined = F_df.join(rets[sym].rename("_y"), how="inner").dropna()
        if len(joined) < MIN_OBS:
            skipped.append({"symbol": sym, "market_value": h["market_value"], "reason": f"only {len(joined)} days of history"})
            continue
        own = [n for n in names if (not n.startswith("sector:") or n == f"sector:{info.get(sym)}")
               and (not n.startswith("fx:") or n == f"fx:{h['currency']}")]
        fit = fr.fit_position(joined["_y"].to_numpy(), joined[own].to_numpy())
        beta = np.zeros(len(names))
        for j, n in enumerate(own):
            beta[names.index(n)] = fit["beta"][j]
        # Explicit 1.0 direct currency translation loading for unhedged non-base holdings when fx factor is present
        fx_key = f"fx:{h['currency']}"
        if h["currency"] != base and fx_key in names:
            beta[names.index(fx_key)] = 1.0
        B.append(beta)
        x.append(h["market_value"])
        s.append(fit["specific_var"])
        rows.append({"symbol": sym, "books": sorted(h["books"]), "market_value": h["market_value"], "sector_factor": info.get(sym),
                     "r2": fit["r2"], "specific_vol": math.sqrt(fit["specific_var"] * 252),
                     "loadings": {n: float(beta[names.index(n)]) for n in own}})
    if not rows:
        return {"available": False, "reason": "No position has enough price history to model.", "not_modelled": skipped}
    Bm, xv, sv = np.array(B), np.array(x), np.array(s)
    F = fr.ewma_cov(F_df.to_numpy())
    d = fr.decompose(xv, Bm, F, sv)
    sd_day = math.sqrt(d["total_var"])
    for i, r in enumerate(rows):
        r["contribution"] = float(d["position_contrib"][i])
        pv = float(Bm[i] @ F @ Bm[i] + sv[i])
        r["total_vol"] = math.sqrt(pv * 252)
    rows.sort(key=lambda r: -abs(r["contribution"]))

    def label(n: str) -> str:
        if n.startswith("sector:"):
            return f"Sector: {n.split(':', 1)[1]} over SPY"
        if n.startswith("fx:"):
            return f"Currency: {n.split(':', 1)[1]}/{base}"
        return FACTOR_LABELS.get(n, n)
    factors = []
    for k, n in enumerate(names):
        st = fr.stress(d["exposures"], F, k)
        factors.append({"factor": n, "label": label(n), "proxy": FACTOR_PROXIES.get(n, f"{n.split(':', 1)[-1]}-SPY"),
                        "exposure": float(d["exposures"][k]), "exposure_pct_nav": float(d["exposures"][k] / nav) if nav else None,
                        "vol_annual": math.sqrt(F[k, k] * 252), "contribution": float(d["factor_contrib"][k]),
                        "stress_alone": st["alone"], "stress_correlated": st["correlated"], "stress_move": st["move"]})
    factors.sort(key=lambda f: -abs(f["contribution"]))
    # bias test: the current holdings' daily P&L over the last 60 days against the forecast
    hist = rets[[r["symbol"] for r in rows]].tail(60).fillna(0.0)
    realised = (hist.to_numpy() @ np.array([r["market_value"] for r in rows])).tolist()
    corr = fr.correlation(F)
    return {"available": True, "factors": factors, "positions": rows, "not_modelled": skipped,
            "forecast": {"daily_sd": sd_day, "annual_vol": sd_day * math.sqrt(252), "annual_vol_pct_nav": sd_day * math.sqrt(252) / nav if nav else None,
                         "var95_1d": fr.var_95(sd_day), "var95_1d_pct_nav": fr.var_95(sd_day) / nav if nav else None,
                         "factor_share": d["factor_var"] / d["total_var"] if d["total_var"] else None, "specific_share": d["specific_contrib"]},
            "bias": {"stat": fr.bias_stat(realised, sd_day), "days": len(realised),
                     "reading": "Realised daily P&L of today's holdings over the last 60 days ÷ the forecast σ: about 1 means "
                                "the forecast is right-sized; above 1.3 it is too low, below 0.7 too high."},
            "correlation": {"factors": names, "matrix": [[round(float(v), 3) for v in row] for row in corr]},
            "observations": len(F_df), "halflife_days": fr.HALFLIFE, "nav": nav,
            "method": "Daily returns over two years; factor covariance and specific variance exponentially weighted (half-life "
                      f"63 days); positions in {base} base-currency value"
                      + ("; explicit currency factors included for non-base holdings." if fx_cols else "; listing-currency returns (no FX series supplied).")}


def run(positions: List[Dict[str, Any]], nav: Optional[float]) -> Dict[str, Any]:
    """Fetch prices and sectors for the book and the factors, then model."""
    from api.calculations.factor_model import FACTOR_TICKERS
    from api.marketdata import core
    from api.marketdata.basket_index import _closes
    syms = sorted({str(p["symbol"]).upper() for p in positions if p.get("symbol")})

    def sector(s):
        try:
            i = core._info(s)
            return s, SECTOR_ETF.get(i.get("sector") or "") if (i.get("quoteType") or "").upper() == "EQUITY" else None
        except Exception:                                                      # noqa: BLE001
            return s, None
    with ThreadPoolExecutor(max_workers=6) as ex:
        info = dict(ex.map(sector, syms))
    tickers = list(dict.fromkeys(syms + list(FACTOR_TICKERS) + sorted({e for e in info.values() if e}) + ["SPY"]))
    closes = _closes(tickers, "2y")
    rets = closes.sort_index().pct_change().iloc[1:]
    return model(positions, rets, info, nav)
