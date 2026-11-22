"""
Decision-based local paper accounting (docs/QUANT_PAPER_OPERATIONS.md).

The recorded decision (`paper_decisions`, written once when it is computed by the scheduled capture) is authoritative.
This module never re-runs a strategy: it executes recorded target weights under the declared execution model and
values the resulting holdings with observed prices. Each session row keeps the five parts apart:

  decision    which recorded decision (id, decided_at, inputs as of) applied, or why none did
  execution   SIMULATED fills (local paper model — never broker fills): price, units, notional, cost per instrument
  holdings    units and cash after execution
  valuation   close prices, FX and NAV in the account currency
  return      NAV(close) / NAV(previous close) − 1

Execution model (declared on every decision): orders are sized at the execution price to reach target weight × NAV at
that price; fills at the session open (`next_open`) or close (`next_close`) of the first observed session after the
inputs' session; cost = cost_bps × |traded notional| per side; FX at the account-currency rate of the execution /
valuation date; fractional units; no market impact, borrow or financing (cash earns nothing) — all stated, none hidden.

Eligibility of a decision for its execution session (`eligibility`): same frozen spec hash, recorded after the
deployment was frozen, inputs from a session that CLOSED before the decision was recorded (with the data's last date
equal to that session), and recorded at least DECISION_MARGIN before the execution instant computed from the
instrument group's calendar (api/quant/calendars.py). A decision that fails is reported (missed / ineligible) and not
executed: holdings carry over unchanged.

Missing inputs never become zeros: if an execution price, a close or an FX rate is unavailable the session is
`pending` and nothing after it is computed. Final rows are stored once (`paper_ledger`); a later recomputation that
differs is logged in `paper_corrections` and the stored row stays.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from api.quant import calendars as cal

DECISION_MARGIN = timedelta(minutes=5)
DEFAULT_COST_BPS = 1.0               # commission + half-spread per side, stated on the decision when the spec has none

Prices = Dict[str, Dict[str, Tuple[Optional[float], Optional[float]]]]    # sym → date → (open, close), quote currency
FX = Dict[str, Dict[str, Optional[float]]]                                # ccy → date → account units per 1 ccy


def _iso(d: Any) -> str:
    return str(d)[:10]


def _ts(x: Optional[str]) -> Optional[datetime]:
    if not x:
        return None
    try:
        t = datetime.fromisoformat(str(x))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def eligibility(decision: Dict[str, Any], dep: Dict[str, Any], exec_day: str) -> Tuple[bool, str]:
    """Whether a recorded decision may execute on `exec_day`, with the reason (see module docstring)."""
    ctx = decision.get("context") or {}
    group, conv = ctx.get("calendar_group"), ctx.get("execution", {}).get("convention")
    if not group or conv not in cal.CONVENTIONS:
        return False, "decision has no calendar group / execution convention (recorded before decision context existed)"
    if decision.get("spec_hash") != dep.get("spec_hash"):
        return False, "decision made by a different specification than the deployed one"
    rec, frozen = _ts(decision.get("recorded_at")), _ts(dep.get("created_at"))
    if rec is None:
        return False, "decision time unknown"
    if frozen and rec < frozen:
        return False, "decision recorded before the deployment was frozen"
    asof = _iso(decision.get("inputs_asof"))
    if not asof < exec_day:
        return False, "decision inputs do not pre-date the execution session"
    if ctx.get("data_last") != asof:
        return False, f"the strategy's data ended {ctx.get('data_last')}, not on the inputs session {asof}"
    inputs_close = cal.close_utc(group, date.fromisoformat(asof))
    if rec < inputs_close:
        return False, f"decision recorded {rec.isoformat()} before the inputs session closed ({inputs_close.isoformat()})"
    ex = cal.execution_instant(group, date.fromisoformat(exec_day), conv)
    if rec > ex - DECISION_MARGIN:
        return False, f"decision recorded {rec.isoformat()}, not {int(DECISION_MARGIN.total_seconds() // 60)} min before the assumed execution at {ex.isoformat()}"
    return True, f"recorded {rec.isoformat()} — after the inputs closed ({inputs_close.isoformat()}) and before execution ({ex.isoformat()})"


def marked_nav(cash, valuations):
    """Account-currency cash plus marked position values."""
    return cash + sum(position["value"] for position in valuations.values())


def compute(dep: Dict[str, Any], decisions: List[Dict[str, Any]], prices: Prices, fx: FX,
            instruments: Dict[str, Dict[str, Any]], account_ccy: str, sessions: List[str],
            final_through: Optional[str] = None) -> Dict[str, Any]:
    """The ledger of one deployment from its recorded decisions.

    `sessions`: the group's observed trading days (dates in the price data); `final_through`: the last session whose
    prices are final (later ones are provisional). Returns {rows, status, pending_reason, capital, account_currency}."""
    capital = float(dep["capital"])
    by_asof = {_iso(d["inputs_asof"]): d for d in decisions}
    live = [s for s in sorted(set(sessions)) if s > _iso(dep["deployed_at"])]
    units: Dict[str, float] = {}
    cash = capital
    nav_prev = capital
    rows: List[Dict[str, Any]] = []
    all_sessions = sorted(set(sessions))

    def rate(ccy: str, day: str) -> Optional[float]:
        if ccy == account_ccy:
            return 1.0
        v = (fx.get(ccy) or {}).get(day)
        return float(v) if v is not None else None

    def px(sym: str, day: str, which: int) -> Optional[float]:
        p = (prices.get(sym) or {}).get(day)
        v = p[which] if p else None
        div = float((instruments.get(sym) or {}).get("unit_divisor") or 1.0)
        return None if v is None else float(v) / div

    for s in live:
        prev = max([x for x in all_sessions if x < s], default=None)
        dec = by_asof.get(prev) if prev else None
        row: Dict[str, Any] = {"session": s, "decision": None, "execution": None, "status": "final"}
        if dec is not None:
            ok, why = eligibility(dec, dep, s)
            row["decision"] = {"id": dec["id"], "recorded_at": dec["recorded_at"], "inputs_asof": dec["inputs_asof"],
                               "eligible": ok, "reason": why, "weights_hash": dec.get("weights_hash")}
            if ok:
                ctx = dec["context"]
                conv = ctx["execution"]["convention"]
                which = 0 if conv == "next_open" else 1
                target = {k: float(v) for k, v in (dec.get("weights") or {}).items()}
                names = sorted(set(target) | {k for k, u in units.items() if abs(u) > 1e-12})
                exec_px, missing = {}, []
                for k in names:
                    ccy = (instruments.get(k) or ctx["instruments"].get(k) or {}).get("currency", account_ccy)
                    p, r = px(k, s, which), rate(ccy, s)
                    if p is None or r is None:
                        missing.append(f"{k} {'price' if p is None else 'FX ' + ccy}")
                    else:
                        exec_px[k] = p * r
                if missing:
                    row.update(status="pending", reason="execution input unavailable: " + ", ".join(missing))
                    rows.append(row)
                    return _out(rows, capital, account_ccy, "pending", row["reason"])
                nav_exec = cash + sum(units.get(k, 0.0) * exec_px[k] for k in exec_px)
                bps = float(ctx.get("costs", {}).get("cost_bps", DEFAULT_COST_BPS))
                fills, cost_total = [], 0.0
                for k in names:
                    want = target.get(k, 0.0) * nav_exec / exec_px[k]
                    q = want - units.get(k, 0.0)
                    if abs(q) < 1e-12:
                        continue
                    notional = q * exec_px[k]
                    cost = abs(notional) * bps / 1e4
                    cash -= notional + cost
                    cost_total += cost
                    units[k] = want
                    fills.append({"symbol": k, "units": q, "price_account": exec_px[k], "notional": notional, "cost": cost})
                row["execution"] = {"simulated": True, "convention": conv, "cost_bps": bps, "fills": fills,
                                    "cost_total": cost_total, "nav_at_execution": nav_exec,
                                    "instant": cal.execution_instant(ctx["calendar_group"], date.fromisoformat(s), conv).isoformat()}
        else:
            row["decision"] = {"id": None, "reason": "no decision recorded for this session — holdings carried over"}
        val, missing = {}, []
        for k, u in units.items():
            if abs(u) < 1e-12:
                continue
            ccy = (instruments.get(k) or {}).get("currency", account_ccy)
            p, r = px(k, s, 1), rate(ccy, s)
            if p is None or r is None:
                missing.append(f"{k} {'close' if p is None else 'FX ' + ccy}")
            else:
                val[k] = {"close_account": p * r, "units": u, "value": u * p * r}
        if missing:
            row.update(status="pending", reason="valuation input unavailable: " + ", ".join(missing),
                       holdings={k: v for k, v in units.items() if abs(v) > 1e-12}, cash=cash)
            rows.append(row)
            return _out(rows, capital, account_ccy, "pending", row["reason"])
        nav = marked_nav(cash, val)
        row.update(holdings={k: v for k, v in units.items() if abs(v) > 1e-12}, cash=cash, valuation=val, nav=nav,
                   ret=nav / nav_prev - 1 if nav_prev > 0 else None)
        if final_through and s > final_through:
            row["status"] = "provisional"
        nav_prev = nav
        rows.append(row)
    return _out(rows, capital, account_ccy, "ok", None)


def _out(rows, capital, ccy, status, reason):
    return {"rows": rows, "status": status, "pending_reason": reason, "capital": capital, "account_currency": ccy}


def row_hash(row: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()[:16]


def persist(dep_id: int, ledger: Dict[str, Any], now: Optional[str] = None) -> Dict[str, int]:
    """Store final rows once; a recomputed final row that differs from the stored one is logged as a correction."""
    from api.quant import store
    stored = store.ledger_rows(dep_id)
    new = changed = 0
    for r in ledger["rows"]:
        if r.get("status") != "final" or r.get("nav") is None:
            continue
        old = stored.get(r["session"])
        if old is None:
            store.ledger_insert(dep_id, r["session"], r, row_hash(r), now)
            new += 1
        elif abs(float(old["ret"] or 0) - float(r.get("ret") or 0)) > 1e-9:
            store.record_correction(dep_id, r["session"], float(old["ret"] or 0), float(r.get("ret") or 0),
                                    {"engine_version": "paper_ledger"})
            changed += 1
    return {"stored": new, "corrections": changed}


def view(dep_id: int, ledger: Dict[str, Any]) -> Dict[str, Any]:
    """The ledger as shown: stored final rows are authoritative; later rows come from this computation."""
    from api.quant import store
    stored = store.ledger_rows(dep_id)
    rows = [json.loads(stored[r["session"]]["payload"]) | {"stored": True} if r["session"] in stored else {**r, "stored": False}
            for r in ledger["rows"]]
    rets = [r["ret"] for r in rows if r.get("ret") is not None and r.get("status") in ("final", "provisional")]
    g = 1.0
    for x in rets:
        g *= 1 + x
    executed = sum(1 for r in rows if r.get("execution"))
    ineligible = sum(1 for r in rows if (r.get("decision") or {}).get("id") and not (r.get("decision") or {}).get("eligible"))
    without = sum(1 for r in rows if not (r.get("decision") or {}).get("id"))
    return {**ledger, "rows": rows, "summary": {"sessions": len(rows), "executed_decisions": executed,
                                                "ineligible_decisions": ineligible, "sessions_without_decision": without,
                                                "return": g - 1 if rets else None, "corrections": len(store.corrections(dep_id))},
            "basis": "decision-based local paper simulation: recorded decisions executed with the declared model; "
                     "simulated fills, not broker executions"}


def load_market(symbols: List[str], start: str, account_ccy: str) -> Tuple[Prices, FX, Dict[str, Dict[str, Any]], List[str]]:
    """Observed opens / closes in the ACCOUNT currency (the data loader's as-of FX; unobserved days are missing, not
    carried forward) for the default execution path. FX is therefore embedded (rate 1 in `fx`)."""
    from api.quant import codeserver
    d = codeserver.load_data(symbols, start, account=account_ccy, allow_missing=True)
    obs = d.observed
    prices: Prices = {}
    for k in d.tickers:
        o, c, m = d.open[k], d.close[k], obs[k]
        prices[k] = {i.strftime("%Y-%m-%d"): ((float(o[i]) if m[i] and o[i] == o[i] else None),
                                             (float(c[i]) if m[i] and c[i] == c[i] else None)) for i in d.close.index}
    inst = {k: {"currency": account_ccy, "unit_divisor": 1.0} for k in d.tickers}
    sessions = [i.strftime("%Y-%m-%d") for i in d.close.index[obs.any(axis=1).to_numpy()]]
    return prices, {}, inst, sessions
