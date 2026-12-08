"""
Scheduled decision capture for local paper deployments (docs/QUANT_PAPER_OPERATIONS.md).

Opt-in per deployment (`paper_capture`). A scheduler tick (APScheduler, every few minutes — api/main.py) does, per
enabled and unpaused active deployment:

  1. the deployment's instruments must share one supported calendar group (api/quant/calendars.py), else the
     capture status is `unsupported` and nothing is recorded;
  2. the current window: inputs = the latest session whose close + DATA_DELAY has passed; cutoff = the estimated
     execution instant of the next session − DECISION_MARGIN (holidays are not predicted: if the next session is
     later than estimated, the ledger's eligibility check uses the real one);
  3. before the cutoff, ONE worker claims the window (row in `paper_capture_runs`, UNIQUE per deployment × spec hash
     × inputs session; conditional claim with a lease), re-runs the frozen strategy on data through the inputs
     session, checks the data really ends on that session, and records the decision with its full context;
     a failure is retried on later ticks until the cutoff;
  4. at or after the cutoff, an unrecorded window becomes `missed`. Restart catch-up only ever looks at the CURRENT
     window: past windows are never decided after the fact.

The tick then updates the decision ledger (api/quant/paper_ledger.py) of every enabled deployment, storing final rows.
Reading a page never records a decision.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from api.quant import calendars as cal, paper_ledger as ledger, store

logger = logging.getLogger(__name__)
DATA_DELAY = timedelta(minutes=45)        # after the close, before the day's bar is treated as available
LEASE_S = 900.0
MAX_ATTEMPTS = 5
WORKER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
FX_CONVENTION = ("prices converted to the account currency at the as-of FX rate of each date by the data loader "
                 "(opens at the previous FX close); intraday FX is not modelled")


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def settings(did: int) -> Dict[str, Any]:
    store.init()
    with store._conn() as c:
        r = c.execute("SELECT * FROM paper_capture WHERE deployment_id = ?", (did,)).fetchone()
    return dict(r) if r else {"deployment_id": did, "enabled": 0, "paused": 0, "convention": "next_open"}


def symbols_of(dep: Dict[str, Any]) -> List[str]:
    """The instruments a deployment trades (its declared universe)."""
    from api.quant import trader
    spec = dep.get("spec") or {}
    if spec.get("kind") in ("code", "library"):
        return list(trader.code_universe(spec))
    u = spec.get("universe") or {}
    if u.get("symbols"):
        return list(u["symbols"])
    from api.quant import engine
    return list(engine.UNIVERSES.get(u.get("preset"), {}).get("symbols", [])) if hasattr(engine, "UNIVERSES") else []


def group_or_reason(dep: Dict[str, Any]) -> Dict[str, Any]:
    try:
        syms = symbols_of(dep)
        return {"group": cal.group_for(syms), "symbols": syms}
    except Exception as e:                                   # noqa: BLE001 — shown as unsupported
        return {"group": None, "reason": str(e)[:300]}


def set_capture(did: int, by: str, enabled: Optional[bool] = None, paused: Optional[bool] = None,
                convention: Optional[str] = None) -> Dict[str, Any]:
    """Opt a deployment in / out, pause / resume, choose the execution convention. Enabling requires a supported
    single-calendar universe (ValueError otherwise)."""
    dep = store.get_deployment(did)
    if not dep:
        raise LookupError("deployment not found")
    cur = settings(did)
    if enabled:
        g = group_or_reason(dep)
        if not g["group"]:
            raise ValueError(f"Scheduled capture is not supported for this deployment: {g['reason']}")
    if convention is not None and convention not in cal.CONVENTIONS:
        raise ValueError("convention must be next_open or next_close")
    new = {"enabled": int(cur["enabled"] if enabled is None else bool(enabled)),
           "paused": int(cur["paused"] if paused is None else bool(paused)),
           "convention": convention or cur["convention"]}
    with store._conn() as c:
        c.execute("INSERT INTO paper_capture (deployment_id, enabled, paused, convention, updated_by, updated_at) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(deployment_id) DO UPDATE SET enabled=excluded.enabled, paused=excluded.paused, "
                  "convention=excluded.convention, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                  (did, new["enabled"], new["paused"], new["convention"], by, store._now()))
    return status(did)


def window(group: str, convention: str, now: datetime) -> Dict[str, Any]:
    """The capture window active at `now`: inputs session, when it opened, the execution estimate and the cutoff."""
    d = cal.last_closed_session(group, now, DATA_DELAY)
    nxt = cal.weekday_after(group, d)
    ex = cal.execution_instant(group, nxt, convention)
    return {"inputs_asof": d.isoformat(), "opens": cal.close_utc(group, d) + DATA_DELAY, "execution_estimate": ex,
            "execution_session_estimate": nxt.isoformat(), "cutoff": ex - ledger.DECISION_MARGIN}


def _run_row(did: int, sh: str, asof: str) -> Optional[Dict[str, Any]]:
    with store._conn() as c:
        r = c.execute("SELECT * FROM paper_capture_runs WHERE deployment_id = ? AND spec_hash = ? AND inputs_asof = ?",
                      (did, sh, asof)).fetchone()
    return dict(r) if r else None


def _claim(did: int, sh: str, w: Dict[str, Any], now: datetime, worker: str) -> bool:
    """Exactly one worker owns a window: insert-or-ignore, then a conditional update (queued / retryable failure /
    expired lease)."""
    t = now.timestamp()
    with store._conn() as c:
        c.execute("INSERT OR IGNORE INTO paper_capture_runs (deployment_id, spec_hash, inputs_asof, window_open, cutoff, state) "
                  "VALUES (?,?,?,?,?, 'queued')", (did, sh, w["inputs_asof"], _iso(w["opens"]), _iso(w["cutoff"])))
        n = c.execute("UPDATE paper_capture_runs SET state='running', worker=?, lease_until=?, attempts=attempts+1, started_at=?, "
                      "error=NULL WHERE deployment_id=? AND spec_hash=? AND inputs_asof=? AND ((state IN ('queued','failed') "
                      "AND attempts < ?) OR (state='running' AND lease_until < ?))",
                      (worker, t + LEASE_S, _iso(now), did, sh, w["inputs_asof"], MAX_ATTEMPTS, t)).rowcount
    return n == 1


def _finish(did: int, sh: str, asof: str, worker: str, state: str, now: datetime, error: Optional[str] = None,
            decision_id: Optional[int] = None) -> None:
    with store._conn() as c:
        c.execute("UPDATE paper_capture_runs SET state=?, finished_at=?, error=?, decision_id=?, lease_until=NULL "
                  "WHERE deployment_id=? AND spec_hash=? AND inputs_asof=? AND worker=? AND state='running'",
                  (state, _iso(now), error, decision_id, did, sh, asof, worker))


def _mark_missed(did: int, sh: str, w: Dict[str, Any], now: datetime) -> None:
    with store._conn() as c:
        c.execute("INSERT OR IGNORE INTO paper_capture_runs (deployment_id, spec_hash, inputs_asof, window_open, cutoff, state) "
                  "VALUES (?,?,?,?,?, 'missed')", (did, sh, w["inputs_asof"], _iso(w["opens"]), _iso(w["cutoff"])))
        c.execute("UPDATE paper_capture_runs SET state='missed', finished_at=COALESCE(finished_at, ?), "
                  "error=COALESCE(error, 'no decision recorded before the cutoff') WHERE deployment_id=? AND spec_hash=? "
                  "AND inputs_asof=? AND state IN ('queued','failed') OR (deployment_id=? AND spec_hash=? AND inputs_asof=? "
                  "AND state='running' AND lease_until < ?)",
                  (_iso(now), did, sh, w["inputs_asof"], did, sh, w["inputs_asof"], now.timestamp()))


def _default_compute(dep: Dict[str, Any]) -> Dict[str, Any]:
    """Re-run the frozen strategy on the latest data (light): daily dates and today's targets."""
    from api.quant import trader
    return trader._compute(dep)


def _context(dep: Dict[str, Any], raw: Dict[str, Any], group: str, conv: str, w: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    from api.quant import trader
    weights = {p["symbol"]: float(p["target_weight"] or 0.0) for p in raw.get("positions") or []}
    insts: Dict[str, Any] = {}
    try:
        from api.quant import instruments as im
        meta = im.meta(sorted(weights))
        insts = {k: {"currency": m.get("currency"), "quote_currency": m.get("quote_currency"),
                     "unit_divisor": m.get("unit_divisor"), "country": m.get("country"), "asset_class": m.get("asset_class")}
                 for k, m in meta.items()}
    except Exception as e:                                   # noqa: BLE001 — recorded as unknown, never guessed
        insts = {k: {"currency": None, "note": f"instrument metadata unavailable: {str(e)[:80]}"} for k in weights}
    costs = (dep.get("spec") or {}).get("costs") or {}
    bps = float(costs.get("commission_bps", 0.35)) + 1.0 * float(costs.get("spread_mult", 1.0))
    return {"deployment_id": dep["id"], "version": dep.get("version"), "spec_hash": dep.get("spec_hash"),
            "engine_version": raw.get("engine_version") or trader._engine_version(dep.get("spec") or {}),
            "instruments": insts, "calendar_group": group,
            "execution": {"convention": conv, "session_estimate": w["execution_session_estimate"],
                          "instant_estimate": _iso(w["execution_estimate"]), "cutoff": _iso(w["cutoff"]),
                          "model": "local paper simulation: fractional units at the session open/close, cost_bps per side"},
            "account_currency": raw.get("currency") or "USD",
            "costs": {"cost_bps": round(bps, 4), "basis": "commission_bps + 1 bp × spread multiplier (flat, per side)"},
            "fx_convention": FX_CONVENTION, "inputs_asof": w["inputs_asof"],
            "inputs_available_at": _iso(cal.close_utc(group, date.fromisoformat(w["inputs_asof"]))),
            "data_last": (raw.get("daily_dates") or [None])[-1], "data_loaded_at": _iso(now),
            "decided_at": _iso(now)}


def tick(now: Optional[datetime] = None, compute: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
         worker: str = WORKER, clock: Optional[Callable[[], datetime]] = None, update_ledgers: bool = True) -> List[Dict[str, Any]]:
    """One scheduler pass. `now` / `clock` / `compute` are injectable (tests). Returns what happened per deployment."""
    clock = clock or (lambda: datetime.now(timezone.utc))
    now = now or clock()
    compute = compute or _default_compute
    store.init()
    out = []
    with store._conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM paper_capture WHERE enabled = 1")]
    for st in rows:
        dep = store.get_deployment(st["deployment_id"])
        if not dep or not dep.get("active"):
            continue
        res = {"deployment_id": dep["id"]}
        if st["paused"]:
            out.append({**res, "action": "paused"})
            continue
        g = group_or_reason(dep)
        if not g["group"]:
            out.append({**res, "action": "unsupported", "reason": g["reason"]})
            continue
        sh = dep.get("spec_hash") or store.spec_hash(dep["spec"])
        w = window(g["group"], st["convention"], now)
        if w["inputs_asof"] in store.decisions(dep["id"]):
            out.append({**res, "action": "already decided", "inputs_asof": w["inputs_asof"]})
        elif now >= w["cutoff"]:
            _mark_missed(dep["id"], sh, w, now)
            out.append({**res, "action": "missed", "inputs_asof": w["inputs_asof"]})
        elif _claim(dep["id"], sh, w, now, worker):
            try:
                raw = compute(dep)
                last = (raw.get("daily_dates") or [None])[-1]
                if last != w["inputs_asof"]:
                    raise RuntimeError(f"the data ends {last}, not on the inputs session {w['inputs_asof']} — retried until the cutoff")
                t = clock() if clock else now
                if t >= w["cutoff"]:                         # the computation itself ran past the cutoff
                    _finish(dep["id"], sh, w["inputs_asof"], worker, "missed", t, "computation finished after the cutoff")
                    out.append({**res, "action": "missed", "inputs_asof": w["inputs_asof"]})
                    continue
                ctx = _context(dep, raw, g["group"], st["convention"], w, t)
                weights = {p["symbol"]: float(p["target_weight"] or 0.0) for p in raw.get("positions") or []}
                did_ = store.log_decision(dep["id"], w["inputs_asof"], weights, sh, ctx["engine_version"], _iso(t), ctx)
                _finish(dep["id"], sh, w["inputs_asof"], worker, "success", t, decision_id=did_)
                out.append({**res, "action": "decided", "inputs_asof": w["inputs_asof"], "decision_id": did_})
            except Exception as e:                           # noqa: BLE001 — retried on a later tick until the cutoff
                _finish(dep["id"], sh, w["inputs_asof"], worker, "failed", now, str(e)[:400])
                out.append({**res, "action": "failed", "error": str(e)[:200]})
        else:
            out.append({**res, "action": "owned elsewhere or retries exhausted", "inputs_asof": w["inputs_asof"]})
        if update_ledgers:
            try:
                ledger_update(dep)
            except Exception as e:                           # noqa: BLE001 — the ledger waits for its inputs
                logger.info("[paper] ledger of deployment %s not updated: %s", dep["id"], e)
    return out


def build_ledger(dep: Dict[str, Any], market=None) -> Dict[str, Any]:
    """The deployment's ledger from its recorded decisions and observed prices (read-only)."""
    decs = list(store.decisions(dep["id"]).values())
    syms = sorted({k for d in decs for k in (d.get("weights") or {})})
    ccy = next((d["context"].get("account_currency") for d in decs if d.get("context")), None) or \
        (dep.get("backtest") or {}).get("currency") or "USD"
    if not syms:
        return {"rows": [], "status": "ok", "pending_reason": None, "capital": dep["capital"], "account_currency": ccy}
    start = (date.fromisoformat(dep["deployed_at"][:10]) - timedelta(days=10)).isoformat()
    prices, fx, inst, sessions = (market or ledger.load_market)(syms, start, ccy)
    final_through = sessions[-2] if len(sessions) >= 2 else None       # the latest bar can still be revised
    return ledger.compute(dep, decs, prices, fx, inst, ccy, sessions, final_through)


def ledger_update(dep: Dict[str, Any], market=None) -> Dict[str, int]:
    """Compute and store final ledger rows (scheduler only)."""
    return ledger.persist(dep["id"], build_ledger(dep, market))


def status(did: int, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Capture status for the UI: settings, calendar support, current window, last success / failure, missed count."""
    now = now or datetime.now(timezone.utc)
    st = settings(did)
    dep = store.get_deployment(did)
    out: Dict[str, Any] = {**st, "enabled": bool(st["enabled"]), "paused": bool(st["paused"])}
    if not dep:
        return out
    g = group_or_reason(dep)
    out["calendar_group"], out["unsupported_reason"] = g.get("group"), g.get("reason")
    if g["group"]:
        w = window(g["group"], st["convention"], now)
        out["window"] = {k: (_iso(v) if isinstance(v, datetime) else v) for k, v in w.items()}
        nxt_close = cal.close_utc(g["group"], cal.weekday_after(g["group"], date.fromisoformat(w["inputs_asof"])))
        out["next_window_opens"] = _iso(nxt_close + DATA_DELAY)
    with store._conn() as c:
        runs = [dict(r) for r in c.execute("SELECT * FROM paper_capture_runs WHERE deployment_id = ? ORDER BY inputs_asof DESC, id DESC "
                                           "LIMIT 30", (did,))]
    out["last_success"] = next((r for r in runs if r["state"] == "success"), None)
    out["last_failure"] = next((r for r in runs if r["state"] == "failed"), None)
    out["missed"] = sum(1 for r in runs if r["state"] == "missed")
    out["recent_runs"] = [{k: r[k] for k in ("inputs_asof", "state", "attempts", "started_at", "finished_at", "error", "decision_id", "cutoff")}
                          for r in runs[:10]]
    out["decisions"] = len(store.decisions(did))
    return out
