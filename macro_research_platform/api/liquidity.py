"""Liquidity inputs shared by the risk screen (days to liquidate per position) and the pre-trade check.

Average daily volume is the mean of the last month's daily volumes (Yahoo), cached for an hour under the same key the
risk screen used, so both read one figure. Instruments with no exchange volume — FX pairs and indices — have no
volume-based liquidity limit; anything else with no volume data is "unknown", which the pre-trade check blocks
(fund policy: no order passes a limit that can't be checked).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

PARTICIPATION = 0.20            # share of daily volume the fund would trade when exiting (the risk screen's default)
# Order size as a share of average daily volume — a pre-trade-only limit (it describes an order, not the book).
ORDER_PCT_ADV = {"label": "Order size (% of avg daily volume)", "soft": 0.10, "hard": 0.25, "unit": "% ADV"}


def no_exchange_volume(symbol: str) -> bool:
    """FX pairs (EURUSD=X) and indices (^GSPC) trade without exchange volume: volume limits don't apply."""
    s = (symbol or "").strip().upper()
    return s.endswith("=X") or s.startswith("^")


def _fetch_adv(symbol: str) -> Optional[float]:
    try:
        import yfinance as yf
        h = yf.Ticker(symbol).history(period="1mo", interval="1d")
        if h is None or h.empty or "Volume" not in h:
            return None
        v = [x for x in h["Volume"].tolist() if isinstance(x, (int, float)) and x == x and x > 0]
        return float(sum(v) / len(v)) if v else None
    except Exception:                                                     # noqa: BLE001 — unknown, not zero
        return None


def average_daily_volume(symbol: str) -> Optional[float]:
    from api.marketdata.core import _cached
    s = (symbol or "").strip().upper()
    try:
        return _cached(f"risk:adv:{s}", 3600, lambda: _fetch_adv(s))
    except Exception:                                                     # noqa: BLE001
        return None


def order_metrics(symbol: str, held: float, quantity: float, adv: Optional[float],
                  participation: float = PARTICIPATION) -> Dict[str, Dict[str, Optional[float]]]:
    """Before/after values of the two volume limits for one order: the order as a share of ADV (0 before) and the
    days needed to exit this name's whole position at `participation` of ADV. None where ADV is unknown."""
    from api.calculations.var_model import days_to_liquidate
    after_qty = held + quantity
    return {"before": {"order_pct_adv": 0.0, "liquidity_days": days_to_liquidate(held, adv, participation) if adv else None},
            "after": {"order_pct_adv": abs(quantity) / adv if adv else None,
                      "liquidity_days": days_to_liquidate(after_qty, adv, participation) if adv else None},
            "detail": {"symbol": symbol, "avg_daily_volume": round(adv) if adv else None, "held": held,
                       "after": after_qty, "participation": participation,
                       "source": "mean of the last month's daily volumes (Yahoo)" if adv else "no volume data"}}
