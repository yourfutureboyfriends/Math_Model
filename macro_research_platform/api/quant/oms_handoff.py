"""
Research → OMS hand-off (docs/QUANT_OMS_HANDOFF_CONTRACT.md).

A Quant paper deployment's recorded decision (target weights, `paper_decisions`) becomes one trade idea per instrument
in the existing Trading workflow, in state 'Proposed'. Nothing here executes: the ideas go through the four-eyes
approval and the fund's governance rules like any other ticket, and the OMS claims an approved idea under its own client
order id. Execution modes stay local_simulation / broker_paper; live is disabled in api/oms/modes.py.

Rules (each one is a refusal, never a downgrade):
  * instruments: every target symbol is identified by api/oms/instruments.identify(); one research-only or
    unidentified instrument blocks the WHOLE intent (a partial basket is a different portfolio);
  * sizing: target weight × the sizing base (the deployment's capital, never more than the OMS account's NAV) →
    quantity with lot rounding, against the OMS book's own positions (never the Quant paper NAV);
  * prices: the last close per symbol; a missing price blocks the intent;
  * identifiers: `QNT-<deployment>-<inputs_asof>-<symbol>` stored on the idea (unique), so re-running the same
    decision returns the existing ideas instead of creating new ones;
  * the Quant paper ledger's simulated fills are never imported into the OMS ledger.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional


def intent_id(deployment_id: int, inputs_asof: str, symbol: str) -> str:
    return f"QNT-{int(deployment_id)}-{str(inputs_asof)[:10]}-{symbol.strip().upper()}"


def _round_lot(q: float, inc: Optional[float]) -> float:
    inc = float(inc or 1.0)
    n = math.floor(abs(q) / inc + 1e-9) * inc            # toward zero: never more than the target
    return math.copysign(round(n, 8), q) if n else 0.0


def plan(deployment: Dict[str, Any], decision: Optional[Dict[str, Any]], account_nav: Optional[float],
         prices: Dict[str, Optional[float]], positions: Dict[str, float], mode: str = "local_simulation",
         identify=None, support=None) -> Dict[str, Any]:
    """The order intents a decision implies, or the reasons it cannot be handed off. Pure (no I/O)."""
    from api.oms import instruments
    identify = identify or instruments.identify
    support = support or instruments.execution_support
    did = deployment.get("id")
    blocked: List[str] = []
    if mode == "live":
        blocked.append("live execution is disabled (Phase I, paper only)")
    if not deployment.get("active", 1):
        blocked.append("the deployment is stopped")
    if not decision:
        return {"available": False, "deployment_id": did, "intents": [],
                "reasons": blocked + ["no recorded decision: enable scheduled decision capture so a decision is "
                                      "recorded before the session"]}
    weights = {str(k).upper(): float(v) for k, v in (decision.get("weights") or {}).items() if v is not None}
    capital = deployment.get("capital")
    if not account_nav or account_nav <= 0:
        blocked.append("the OMS account NAV is unavailable")
        base = None
    else:
        base = min(float(capital), float(account_nav)) if capital else float(account_nav)
    asof = decision.get("inputs_asof")
    rows: List[Dict[str, Any]] = []
    held = {s.upper(): q for s, q in positions.items() if q}
    from api.quant import futures as fut_mod
    for sym in sorted(set(weights) | set(held)):
        w = weights.get(sym, 0.0)
        rec = identify(sym)
        why = support(rec, mode) if rec.get("asset_class") not in (None, "unknown") else f"{sym}: instrument not identified"
        if not why:
            ok_fut, fut_why = fut_mod.promotion_eligible(sym)
            if not ok_fut:
                why = fut_why
        px = prices.get(sym)
        row = {"intent_id": intent_id(did, asof, sym), "symbol": sym, "target_weight": round(w, 6),
               "current_qty": held.get(sym, 0.0), "price": px, "instrument": rec, "refusal": why}
        if why:
            blocked.append(why)
        if px is None or not (px > 0):
            row["refusal"] = row["refusal"] or f"{sym}: no price"
            blocked.append(f"{sym}: no price to size the order")
        if base is not None and px and px > 0 and not why:
            div = float(rec.get("unit_divisor") or 1.0)          # GBp etc.: price ÷ 100 in the account currency
            target = _round_lot(w * base / (px / div), rec.get("quantity_increment"))
            delta = _round_lot(target - held.get(sym, 0.0), rec.get("quantity_increment"))
            row.update({"target_qty": target, "delta_qty": delta,
                        "side": "BUY" if delta > 0 else ("SELL" if delta < 0 else None),
                        "quantity": abs(delta), "notional": round(abs(delta) * px / div, 2)})
        rows.append(row)
    orders = [r for r in rows if r.get("quantity")]
    shorts = [r["symbol"] for r in rows if (r.get("target_qty") or 0) < 0]
    out = {"available": not blocked, "deployment_id": did, "inputs_asof": asof, "decision_id": decision.get("id"),
           "weights_hash": decision.get("weights_hash"), "spec_hash": decision.get("spec_hash"),
           "execution_mode": mode, "sizing_base": base, "account_nav": account_nav, "deployment_capital": capital,
           "sizing_basis": "target weight × min(deployment capital, OMS account NAV), whole lots toward zero, "
                           "net of the OMS book's positions",
           "intents": rows, "orders": len(orders), "shorts": shorts,
           "reasons": sorted(set(blocked))}
    return out


def evidence_summary(deployment: Dict[str, Any], decision: Dict[str, Any]) -> str:
    h = deployment.get("handoff") or {}
    ev = ((h.get("result") or {}).get("evidence")) or {}
    parts = [f"Quant deployment #{deployment.get('id')} v{deployment.get('version') or 1} "
             f"({deployment.get('name') or deployment.get('strategy_id')}), decision {decision.get('inputs_asof')} "
             f"recorded {str(decision.get('recorded_at') or '')[:19]}, weights {decision.get('weights_hash')}"]
    if ev:
        parts.append("backtest evidence: " + ", ".join(f"{k} {v}" for k, v in ev.items() if isinstance(v, (int, float, str))))
    return "; ".join(parts)
