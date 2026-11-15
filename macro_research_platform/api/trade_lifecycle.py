"""
One view of a trade from idea to fill: analyst pitch → pre-trade assessment → order (four-eyes approval) → fill, with
transaction-cost analysis of the fill against the assessment's own estimate.

Each pre-trade assessment is stored (per fund) with its decision price and estimated costs. An order carries the
assessment (and pitch) it was based on — given on the ticket, or the latest assessment of the same name and side in the
last three days, marked as linked automatically.

TCA, in bps of the order's notional (positive = cost):
  decision → execution reference   market move between the assessment and execution (delay; not a cost estimate)
  reference → fill                 execution cost: spread + impact (estimated: half-spread + staged impact)
  delay × execution                the two legs compound, so this is what makes the parts sum to the shortfall
  commission + taxes               explicit costs (estimated: the assessment's commission and tax rates)
  implementation shortfall         decision → fill + explicit costs
A simulated fill is priced by the same cost model as the estimate, so its execution cost matches by construction:
the comparison only becomes informative with broker (paper or live) fills, and every row says which it is.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from api.portfolio_store import _conn


def init_db() -> None:
    """Create the pre-trade assessment table in the current fund's database."""
    with _conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS pretrade_assessments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user TEXT, symbol TEXT NOT NULL, side TEXT NOT NULL,
            quantity REAL, decision_price REAL, price_currency TEXT, price_time TEXT, market_state TEXT,
            notional_base REAL, base_currency TEXT, half_spread_bps REAL, half_spread_basis TEXT, impact_bps REAL,
            commission_bps REAL, taxes_bps REAL, fx_bps REAL, total_bps REAL, verdict TEXT, pitch_id INTEGER,
            flags TEXT)""")
        c.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_assessment(r: Dict[str, Any], user: str, pitch_id: Optional[int] = None) -> int:
    """Store a pre-trade assessment's decision price and cost estimate; returns its id."""
    init_db()
    c_ = r.get("costs") or {}
    row = {"ts": _now(), "user": user, "symbol": r["symbol"], "side": (r.get("side") or "").upper(),
           "quantity": (r.get("size") or {}).get("quantity"), "decision_price": (r.get("price") or {}).get("last"),
           "price_currency": (r.get("price") or {}).get("currency"), "price_time": (r.get("price") or {}).get("quote_time"),
           "market_state": (r.get("price") or {}).get("market_state"),
           "notional_base": (r.get("size") or {}).get("notional_base"), "base_currency": r.get("base_currency"),
           "half_spread_bps": (c_.get("half_spread_bps") or {}).get("value"),
           "half_spread_basis": (c_.get("half_spread_bps") or {}).get("basis"),
           "impact_bps": (c_.get("impact_bps") or {}).get("staged_at_cap"),
           "commission_bps": (c_.get("commission_bps") or {}).get("value"),
           "taxes_bps": (c_.get("taxes_bps") or {}).get("value"),
           "fx_bps": (c_.get("fx_conversion_bps") or {}).get("value"), "total_bps": c_.get("total_bps"),
           "verdict": (r.get("assessment") or {}).get("verdict"), "pitch_id": pitch_id,
           "flags": json.dumps([f.get("message") for f in (r.get("flags") or [])][:20])}
    with _conn() as c:
        cur = c.execute(f"INSERT INTO pretrade_assessments ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                        list(row.values()))
        c.commit()
        return int(cur.lastrowid)


def get_assessment(aid: int) -> Optional[Dict[str, Any]]:
    """One stored pre-trade assessment, or None."""
    init_db()
    with _conn() as c:
        r = c.execute("SELECT * FROM pretrade_assessments WHERE id = ?", (aid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["flags"] = json.loads(d.get("flags") or "[]")
    return d


def latest_assessment(symbol: str, side: str, within_days: int = 3) -> Optional[Dict[str, Any]]:
    """The latest assessment of the same symbol and side within `within_days`, or None."""
    init_db()
    since = (datetime.now(timezone.utc) - timedelta(days=within_days)).isoformat()
    with _conn() as c:
        r = c.execute("SELECT id FROM pretrade_assessments WHERE UPPER(symbol) = ? AND side = ? AND ts >= ? "
                      "ORDER BY id DESC LIMIT 1", (symbol.upper(), side.upper(), since)).fetchone()
    return get_assessment(r["id"]) if r else None


def tca(side: str, quantity: float, assessment: Optional[Dict[str, Any]], trade: Dict[str, Any]) -> Dict[str, Any]:
    """Estimate vs actual for one fill (bps of notional at the fill price; positive = cost)."""
    sign = 1 if str(side).upper() in ("BUY", "COVER") else -1
    fill = float(trade["price"])
    q = float(trade.get("quantity") or quantity or 0)
    notional = abs(q * fill)
    ref = trade.get("reference_price")
    arrival = (assessment or {}).get("decision_price")
    explicit = ((float(trade.get("commission") or 0) + float(trade.get("taxes") or 0)) / notional * 1e4) if notional else None
    simulated = str(trade.get("source") or "").startswith("simulated")
    delay = round(sign * (ref / arrival - 1) * 1e4, 2) if ref and arrival else None
    execution = round(sign * (fill / ref - 1) * 1e4, 2) if ref else None
    # The two legs compound, so delay + execution falls short of decision → fill by their product. Without this term
    # the parts do not sum to the shortfall they explain: ~10 bps on a 5% delay and a 3% execution move.
    cross = round(sign * delay * execution / 1e4, 2) if delay is not None and execution is not None else None
    out: Dict[str, Any] = {
        "fill_price": fill, "reference_price": ref, "decision_price": arrival, "notional_local": round(notional, 2),
        "fill_source": trade.get("source"), "simulated": simulated,
        "actual": {"delay_bps": delay, "execution_bps": execution, "cross_bps": cross,
                   "explicit_bps": round(explicit, 2) if explicit is not None else None,
                   "implementation_shortfall_bps": (round(sign * (fill / arrival - 1) * 1e4 + (explicit or 0), 2)
                                                    if arrival else None)},
    }
    if assessment:
        est_exec = (assessment.get("half_spread_bps") or 0) + (assessment.get("impact_bps") or 0)
        est_expl = (assessment.get("commission_bps") or 0) + (assessment.get("taxes_bps") or 0)
        out["estimate"] = {"execution_bps": round(est_exec, 2), "explicit_bps": round(est_expl, 2),
                           "fx_bps": assessment.get("fx_bps"), "total_bps": assessment.get("total_bps"),
                           "half_spread_basis": assessment.get("half_spread_basis")}
        a = out["actual"]
        out["actual_minus_estimate_bps"] = {
            "execution": round(a["execution_bps"] - est_exec, 2) if a["execution_bps"] is not None else None,
            "explicit": round(a["explicit_bps"] - est_expl, 2) if a["explicit_bps"] is not None else None}
        if simulated:
            out["note"] = ("Simulated fill: priced by the same cost model as the estimate, so the execution cost "
                           "matches by construction — compare with broker fills for a real test of the model.")
        if assessment.get("fx_bps"):
            out.setdefault("note_fx", "The FX conversion estimate is not charged on fills in this book (no FX "
                                      "trade is booked); it stays an estimate.")
        if assessment.get("impact_bps") is None:
            # The assessment omits impact when the name has no liquidity history, and its own total_bps does the
            # same, so the estimate is spread-only. Without this the gap below reads as pure model error when it
            # actually contains the impact the trade really paid.
            out.setdefault("note_impact", "The assessment had no market-impact estimate (no liquidity history for this "
                                          "name), so the estimate covers the spread only: actual − estimate includes "
                                          "the impact the trade really paid, and is not all model error.")
    else:
        out["note"] = "No pre-trade assessment linked to this order: only the actual costs are shown."
    return out


def execution_review(attempts: list, executions: list, decision_price: Optional[float]) -> Dict[str, Any]:
    """Execution review of one order from its OMS attempts and executions (bps positive = cost).

    decision price     the assessment's (or the order's recorded) price at the decision
    arrival price      the quote captured at submission, with its status — never reconstructed afterwards; a
                       simulator's arrival is the last close (status 'snapshot'), labelled as such
    fill VWAP          over fill executions net of busts / corrections
    slippage           signed vs arrival and vs decision
    fees               split by source: broker-reported, modelled, not reported
    quantities         requested, filled, cancelled / expired / unfilled remainder
    delay              submission → first fill, seconds"""
    if not attempts:
        return {"available": False, "reason": "no order-management record (executed before the OMS)"}
    entry = [a for a in attempts if a.get("role") == "entry"]
    o = sorted(entry or attempts, key=lambda a: a["id"])[-1]
    sign = 1 if o["side"] == "BUY" else -1
    mine = [e for e in executions if e["order_id"] == o["id"]]
    qty = sum(float(e["quantity"]) for e in mine)
    vwap = (sum(float(e["quantity"]) * float(e["price"]) for e in mine) / qty) if qty > 1e-12 else None
    aq = o.get("arrival_quote") or {}
    if isinstance(aq, str):
        try:
            aq = json.loads(aq)
        except ValueError:
            aq = {}
    arrival = aq.get("last")
    fees = {"broker": 0.0, "modelled": 0.0, "not_reported_fills": 0}
    for e in mine:
        src = e.get("fee_source") or "not_reported"
        amt = float(e.get("fees") or 0) + float(e.get("taxes") or 0)
        if src == "broker":
            fees["broker"] += amt
        elif src == "modelled":
            fees["modelled"] += amt
        else:
            fees["not_reported_fills"] += 1
    notional = abs(qty * vwap) if vwap else 0.0

    def bps(ref):
        return round(sign * (vwap / ref - 1) * 1e4, 2) if vwap and ref else None
    delay = None
    if o.get("submitted_at") and o.get("first_fill_at"):
        try:
            delay = round((datetime.fromisoformat(o["first_fill_at"].replace("Z", "+00:00"))
                           - datetime.fromisoformat(o["submitted_at"])).total_seconds(), 3)
        except ValueError:
            delay = None
    requested = float(o["quantity"])
    out = {"available": True, "oms_id": o["id"], "client_order_id": o.get("client_order_id"),
           "execution_mode": o.get("execution_mode"), "adapter": o.get("adapter"), "state": o["state"],
           "order_type": o.get("order_type"), "limit_price": o.get("limit_price"), "stop_price": o.get("stop_price"),
           "requested_qty": requested, "filled_qty": round(qty, 10),
           "unfilled_qty": round(max(requested - qty, 0.0), 10),
           "unfilled_reason": (o["state"] if o["state"] in ("cancelled", "expired", "rejected") and requested - qty > 1e-9
                               else ("working" if requested - qty > 1e-9 else None)),
           "fills": len([e for e in mine if e.get("kind") == "fill"]),
           "corrections": len([e for e in mine if e.get("kind") != "fill"]), "fill_vwap": vwap,
           "decision_price": decision_price, "arrival_price": arrival, "arrival_status": aq.get("status"),
           "arrival_source": aq.get("source"),
           "slippage_vs_arrival_bps": bps(arrival), "slippage_vs_decision_bps": bps(decision_price),
           "fees_broker": round(fees["broker"], 4), "fees_modelled": round(fees["modelled"], 4),
           "fills_without_reported_fees": fees["not_reported_fills"],
           "fees_broker_bps": round(fees["broker"] / notional * 1e4, 2) if notional and fees["broker"] else None,
           "fees_modelled_bps": round(fees["modelled"] / notional * 1e4, 2) if notional and fees["modelled"] else None,
           "delay_seconds": delay, "attempts": len(entry)}
    if aq.get("status") in ("snapshot", "stale"):
        out["note"] = ("Arrival is the last close used by the simulator, not a live quote: slippage vs arrival "
                       "measures the modelled spread/impact only.")
    return out


def lifecycle(symbol: Optional[str] = None, pitch_id: Optional[int] = None, limit: int = 100) -> Dict[str, Any]:
    """Orders (newest first) with their pitch, pre-trade assessment, approval trail, fill and TCA."""
    from api import blotter_store, pitches, portfolio_store
    blotter_store.init_db()
    init_db()
    orders = [o for o in portfolio_store.list_trade_ideas(None) if o.get("side") and o.get("quantity")]
    if symbol:
        orders = [o for o in orders if str(o["symbol"]).upper() == symbol.upper()]
    if pitch_id is not None:
        orders = [o for o in orders if o.get("pitch_id") == pitch_id]
    orders = sorted(orders, key=lambda o: o.get("id") or 0, reverse=True)[:limit]
    with _conn() as c:
        trades = {r["id"]: dict(r) for r in c.execute("SELECT * FROM trades")}
    pitch_cache: Dict[int, Any] = {}
    rows, est, act = [], [], []
    try:
        from api.oms import service as oms
        oms_orders = oms.list_orders(limit=5000)
        oms_execs = oms.executions(limit=20000)
    except Exception:                                                          # noqa: BLE001 — no OMS tables yet
        oms_orders, oms_execs = [], []
    for o in orders:
        a = get_assessment(o["assessment_id"]) if o.get("assessment_id") else None
        pid = o.get("pitch_id") or (a or {}).get("pitch_id")
        if pid and pid not in pitch_cache:
            try:
                p = pitches.get(pid)
                pitch_cache[pid] = {"id": pid, "title": p.get("title"), "status": p.get("status"),
                                    "analyst": p.get("analyst"), "decided_by": p.get("decided_by")}
            except Exception:                                                  # noqa: BLE001 — pitch deleted / other fund
                pitch_cache[pid] = {"id": pid, "missing": True}
        t = trades.get(o.get("executed_trade_id")) if o.get("executed_trade_id") else None
        hist = o.get("state_history")
        if isinstance(hist, str):
            try:
                hist = json.loads(hist)
            except ValueError:
                hist = []
        row = {"order_id": o["id"], "symbol": o["symbol"], "side": o["side"], "quantity": o["quantity"],
               "book": o.get("book"), "state": o.get("state"), "created_by": o.get("created_by"),
               "created_at": o.get("created_at"), "approved_by": o.get("approved_by"),
               "approval_note": o.get("approval_note"), "history": hist or [],
               "pitch": pitch_cache.get(pid) if pid else None,
               "assessment": ({k: a[k] for k in ("id", "ts", "user", "decision_price", "price_currency", "market_state",
                                                "total_bps", "verdict", "half_spread_basis")} | {"link": o.get("assessment_link")}
                              if a else None),
               "fill": ({k: t.get(k) for k in ("id", "ts", "price", "quantity", "commission", "taxes", "source", "currency")}
                        if t else None)}
        mine = [x for x in oms_orders if x.get("idea_id") == o["id"]]
        row["execution_review"] = execution_review(mine, [e for e in oms_execs if e["order_id"] in {x["id"] for x in mine}],
                                                   (a or {}).get("decision_price") or next(
                                                       (x.get("decision_price") for x in mine if x.get("decision_price")), None))
        rv = row["execution_review"]
        if rv.get("available") and rv.get("filled_qty"):
            # the order's executions in aggregate: VWAP over all fills (net of busts), filled vs requested — the first
            # trade row alone would show a partial order as if it were the whole fill
            mine_ex = [e for e in oms_execs if e["order_id"] == rv["oms_id"]]
            first = (t or {})
            t = {"id": first.get("id"), "ts": first.get("ts"), "price": rv["fill_vwap"], "quantity": rv["filled_qty"],
                 "commission": sum(float(e.get("fees") or 0) for e in mine_ex),
                 "taxes": sum(float(e.get("taxes") or 0) for e in mine_ex),
                 "source": first.get("source") or rv.get("execution_mode"), "currency": first.get("currency"),
                 "reference_price": first.get("reference_price")}
            row["fill"] = {**{k: t.get(k) for k in ("id", "ts", "price", "quantity", "commission", "taxes", "source", "currency")},
                           "requested_quantity": rv["requested_qty"], "complete": rv["unfilled_qty"] <= 1e-9,
                           "execution_state": rv["state"], "fills": rv["fills"]}
        if t:
            row["tca"] = tca(o["side"], o["quantity"], a, t)
            if a and row["tca"]["actual"]["implementation_shortfall_bps"] is not None and a.get("total_bps") is not None:
                est.append(a["total_bps"] - (a.get("fx_bps") or 0))
                act.append(row["tca"]["actual"]["implementation_shortfall_bps"])
        rows.append(row)
    summary = {"orders": len(rows), "executed": sum(1 for r in rows if r["fill"]),
               "partially_executed": sum(1 for r in rows if r["fill"] and r["fill"].get("complete") is False),
               "with_assessment": sum(1 for r in rows if r["assessment"]),
               "with_pitch": sum(1 for r in rows if r["pitch"]),
               "compared": len(act),
               "avg_estimated_bps": round(sum(est) / len(est), 2) if est else None,
               "avg_shortfall_bps": round(sum(act) / len(act), 2) if act else None}
    return {"orders": rows, "summary": summary,
            "method": ("Shortfall = decision price (the assessment's) → fill, plus commission and taxes, in bps of "
                       "notional; positive = cost. The estimate excludes the FX conversion assumption, which fills "
                       "here do not charge.")}
