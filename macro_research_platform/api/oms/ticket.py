"""
Order-ticket validation shared by order creation, amendment and the submission-time re-check.

Unsupported features are refused with a reason — never silently downgraded (a limit order is never sent as a market
order; a bracket is never dropped).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

ALGO_LIMIT_TYPES = ("twap", "vwap")
ORDER_TYPES = ("market", "limit", "stop", "stop_limit", *ALGO_LIMIT_TYPES)
TIFS = ("day", "gtc")
SESSIONS = ("regular",)
SIDES = ("BUY", "SELL")
MATERIAL = ("side", "quantity", "order_type", "limit_price", "stop_price", "tif", "session", "take_profit", "stop_loss",
            "symbol", "book")
DEFAULT_COLLAR = 0.10        # limit / stop prices further than this from the reference price are refused


def normalise(t: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(t)
    out["side"] = str(t.get("side") or "").upper()
    out["order_type"] = str(t.get("order_type") or "market").lower()
    out["tif"] = str(t.get("tif") or "day").lower()
    out["session"] = str(t.get("session") or "regular").lower()
    for k in ("quantity", "limit_price", "stop_price", "take_profit", "stop_loss"):
        v = t.get(k)
        out[k] = float(v) if v not in (None, "") else None
    return out


def errors(t: Dict[str, Any], caps: Optional[Dict[str, Any]] = None) -> List[str]:
    """Structural problems with a ticket (and, given an adapter's capabilities, what it can't do)."""
    t = normalise(t)
    e: List[str] = []
    if t["side"] not in SIDES:
        e.append(f"side must be BUY or SELL (got {t['side'] or 'nothing'})")
    if not t["quantity"] or t["quantity"] <= 0:
        e.append("quantity must be positive")
    if t["order_type"] not in ORDER_TYPES:
        e.append(f"order type {t['order_type']!r} is not supported ({', '.join(ORDER_TYPES)})")
    if t["tif"] not in TIFS:
        e.append(f"time in force {t['tif']!r} is not supported ({', '.join(TIFS)})")
    if t["session"] not in SESSIONS:
        e.append(f"session {t['session']!r} is not supported (regular hours only)")
    ot = t["order_type"]
    if ot in ALGO_LIMIT_TYPES and t["tif"] != "day":
        e.append("Alpaca execution algorithms require day time in force")
    if ot in ("limit", "stop_limit", *ALGO_LIMIT_TYPES) and not t["limit_price"]:
        e.append(f"a {ot.replace('_', '-')} order needs a limit price")
    if ot in ("stop", "stop_limit") and not t["stop_price"]:
        e.append(f"a {ot.replace('_', '-')} order needs a stop price")
    if ot in ("market", "stop") and t["limit_price"] is not None:
        e.append(f"a {ot} order can't carry a limit price")
    if ot in ("market", "limit", *ALGO_LIMIT_TYPES) and t["stop_price"] is not None:
        e.append(f"a {ot} order can't carry a stop price")
    for k in ("limit_price", "stop_price", "take_profit", "stop_loss"):
        if t[k] is not None and t[k] <= 0:
            e.append(f"{k.replace('_', ' ')} must be positive")
    if ot == "stop_limit" and t["limit_price"] and t["stop_price"]:
        if t["side"] == "BUY" and t["limit_price"] < t["stop_price"]:
            e.append("buy stop-limit: limit below the stop can never fill after triggering")
        if t["side"] == "SELL" and t["limit_price"] > t["stop_price"]:
            e.append("sell stop-limit: limit above the stop can never fill after triggering")
    tp, sl = t["take_profit"], t["stop_loss"]
    if tp and sl:
        if t["side"] == "BUY" and not sl < tp:
            e.append("bracket on a buy: stop-loss must be below take-profit")
        if t["side"] == "SELL" and not sl > tp:
            e.append("bracket on a sell: stop-loss must be above take-profit")
    if caps is not None:
        if t["order_type"] not in caps.get("order_types", []):
            e.append(f"{caps.get('adapter')} does not support {t['order_type']} orders")
        if t["tif"] not in caps.get("time_in_force", []):
            e.append(f"{caps.get('adapter')} does not support time in force {t['tif']}")
        if (tp or sl) and not caps.get("bracket"):
            e.append(f"brackets are not available on {caps.get('adapter')}: "
                     f"{caps.get('bracket_reason') or 'not supported'}")
    return e


def collar_errors(t: Dict[str, Any], reference: Optional[float], collar: float = DEFAULT_COLLAR) -> List[str]:
    """Limit / stop / bracket prices must sit within ±collar of the reference price (fat-finger protection)."""
    t = normalise(t)
    if not reference:
        return []
    e = []
    for k in ("limit_price", "stop_price", "take_profit", "stop_loss"):
        v = t.get(k)
        if v is not None and abs(v / reference - 1) > collar:
            e.append(f"{k.replace('_', ' ')} {v:g} is {v / reference - 1:+.1%} from the reference {reference:g} "
                     f"(collar ±{collar:.0%})")
    return e


def diff(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """Material term changes {field: [old, new]}."""
    o, n = normalise(old), normalise(new)
    return {k: [o.get(k), n.get(k)] for k in MATERIAL if k in new and o.get(k) != n.get(k)}
