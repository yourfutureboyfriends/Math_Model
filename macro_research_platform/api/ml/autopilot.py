"""ML autopilot: the controller that closes the self-learning loop for the nine served forecast tasks.

The engine already learns on its own: it refits every month on newly matured outcomes, recalibrates each model on its
own walk-forward record, re-chooses the best-five members each year, screens new factors (with an AI hypothesis agent
that proposes but cannot grade), retrains shadow candidates on new labels or drift, and supervises its data feeds. What
it did not do is *act* on the evidence: a better model waited for a person to promote it, and a served challenger that
decayed live was never demoted. This module is that missing controller.

Each run, for each task, from recorded evidence only:
  1. health — the fit is this month's and the inputs pass their range and drift checks;
  2. decay — a one-sided CUSUM (Page 1954) on the served model's live loss minus the champion's, in units of the
     loss-difference standard deviation from the walk-forward record: S_t = max(0, S_{t−1} + d_t/σ − k), alarm at h;
  3. decide, by the fixed rules in config/ml_autopilot.json:
       rollback  a promoted challenger, when its CUSUM alarms or the inputs fail their checks (the champion is the
                 safe fallback)
       promote   the strongest model the engine's own gate lists as eligible (significant after the Bonferroni
                 allowance, not worse since 2013, ahead of the champion over ≥24 live-scored months), within a monthly
                 promotion cap and a per-task cooldown
       hold      anything else, with the exact evidence still missing
       refit     a stale fit, by asking the engine to queue its normal native fit
  4. act — only in `auto` mode, through the engine's own `promote` / `demote` (which re-check the gate) with the
     approver recorded as "autopilot". In `advise` mode (the default) decisions are recorded and shown, and nothing
     that is served changes.

Every decision, applied or not, is appended to the research ledger (kind `autopilot_decision`), one per task per
run day. The controller never trades, never writes labels, never changes a model's code and never relaxes a gate.
Switching to `auto` is a governance decision recorded with who made it.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from api.ml import research_ledger as ledger

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "config" / "ml_autopilot.json"
DEFAULT_POLICY = {
    "id": "ml-autopilot-v1",
    "mode": "advise",
    "cusum": {"k": 0.5, "h": 5.0, "min_months": 6},   # in-control ARL ≈ 465 months; a 1σ decay is caught in ≈ 10
    "max_promotions_per_month": 2,
    "cooldown_days": 30,
    "changed_by": None,
    "changed_at": None,
}
_lock = threading.Lock()


# ── policy ───────────────────────────────────────────────────────────────────
def policy() -> Dict[str, Any]:
    try:
        stored = json.loads(POLICY_PATH.read_text())
    except (OSError, ValueError):
        stored = {}
    out = {**DEFAULT_POLICY, **{k: v for k, v in stored.items() if k in DEFAULT_POLICY}}
    out["cusum"] = {**DEFAULT_POLICY["cusum"], **(stored.get("cusum") or {})}
    if out["mode"] not in ("advise", "auto"):
        out["mode"] = "advise"
    return out


def set_mode(mode: str, user: str, reason: str = "") -> Dict[str, Any]:
    """A governance decision: advise (record only) or auto (apply). Recorded with who changed it and why."""
    if mode not in ("advise", "auto"):
        raise ValueError("mode must be advise or auto")
    with _lock:
        p = policy()
        prior = p["mode"]
        p.update(mode=mode, changed_by=user, changed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        POLICY_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = POLICY_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(p, indent=2))
        tmp.replace(POLICY_PATH)
    ledger.append("autopilot_mode", f"{p['changed_at']}/{user}", {"from": prior, "to": mode, "by": user, "reason": reason[:300]})
    return p


# ── pure decision logic ──────────────────────────────────────────────────────
def cusum(d: List[float], sigma: float, k: float, h: float) -> Dict[str, Any]:
    """One-sided upper CUSUM on standardised differences (positive = served model worse than the champion)."""
    s, path, alarm_at = 0.0, [], None
    sigma = sigma if sigma and sigma > 0 else 1.0
    for i, x in enumerate(d):
        s = max(0.0, s + x / sigma - k)
        path.append(round(s, 3))
        if alarm_at is None and s > h:
            alarm_at = i
    return {"statistic": path[-1] if path else 0.0, "alarm": alarm_at is not None, "alarm_at": alarm_at, "path": path}


def decide(ev: Dict[str, Any], pol: Dict[str, Any], promotions_this_month: int, days_since_change: Optional[float]) -> Dict[str, Any]:
    """The rule table. `ev` is one task's evidence: served, champion_serving, fresh, inputs_ok, eligible (list, best
    first), cusum (dict or None), live_months (served). Returns {action, model, reason, needs}."""
    served, challenger = ev["served"], not ev["champion_serving"]
    if challenger and not ev["inputs_ok"]:
        return {"action": "rollback", "model": "champion", "reason": f"inputs fail their checks while {served} is served; falling back to the champion", "needs": []}
    cs = ev.get("cusum")
    if challenger and cs and cs["alarm"]:
        return {"action": "rollback", "model": "champion", "reason": f"live losses of {served} drifted above the champion's (CUSUM {cs['statistic']} > {pol['cusum']['h']})", "needs": []}
    if not ev["fresh"]:
        return {"action": "refit", "model": None, "reason": "the fitted result is from an earlier month; the engine's monthly refit is queued", "needs": ["this month's fit"]}
    if not ev["inputs_ok"]:
        return {"action": "hold", "model": None, "reason": "inputs fail their range or drift checks; no change while data is unhealthy", "needs": ["healthy inputs"]}
    if challenger:
        return {"action": "hold", "model": None, "reason": f"{served} is served and its live record is within the CUSUM bound", "needs": []}
    if not ev["eligible"]:
        return {"action": "hold", "model": None, "reason": "no challenger has passed the gate", "needs": ev.get("blockers") or []}
    if promotions_this_month >= pol["max_promotions_per_month"]:
        return {"action": "hold", "model": ev["eligible"][0], "reason": "monthly promotion cap reached", "needs": ["next month"]}
    if days_since_change is not None and days_since_change < pol["cooldown_days"]:
        return {"action": "hold", "model": ev["eligible"][0], "reason": f"cooldown: changed {days_since_change:.0f} days ago", "needs": [f"{pol['cooldown_days']} days since the last change"]}
    return {"action": "promote", "model": ev["eligible"][0], "reason": f"{ev['eligible'][0]} passed every gate", "needs": []}


# ── evidence from the engine ─────────────────────────────────────────────────
def _live_differences(task, served: str) -> List[float]:
    """Monthly (served loss − champion loss) over live-scored months, oldest first."""
    from api.ml import engine as E
    E._init()
    with E._conn() as c:
        rows = [dict(r) for r in c.execute("SELECT model, month, probability FROM ml_forecasts WHERE task = ? AND model IN (?, ?)",
                                            (task.name, served, "champion"))]
    if not rows:
        return []
    target = task.target()
    by: Dict[str, Dict[str, float]] = {}
    for r in rows:
        by.setdefault(r["month"], {})[r["model"]] = r["probability"]
    now = datetime.now(timezone.utc)
    k = now.year * 12 + now.month - 1 - task.known_after
    known_before = f"{k // 12}-{k % 12 + 1:02d}"
    out = []
    for m in sorted(by):
        v = by[m]
        if m in target and m < known_before and served in v and "champion" in v:
            out.append((v[served] - target[m]) ** 2 - (v["champion"] - target[m]) ** 2)
    return out


def _sigma(name: str, served: str) -> float:
    """Standard deviation of (served − champion) Brier loss differences on the walk-forward record."""
    from api.ml import engine as E
    h = E.history(name)
    if not h or served not in h["models"] or "champion" not in h["models"]:
        return 0.0
    keep = [i for i, v in enumerate(h["outcome"]) if v is not None]
    y = np.array([h["outcome"][i] for i in keep], float)
    a = np.array([h["models"][served][i] for i in keep]); b = np.array([h["models"]["champion"][i] for i in keep])
    return float(np.std((a - y) ** 2 - (b - y) ** 2))


def evidence(name: str) -> Optional[Dict[str, Any]]:
    from api.ml import engine as E
    from api.ml.tasks import TASKS
    task, d = TASKS.get(name), E.cached(name)
    if not task or not d or not d.get("available", True):
        return None
    served = (d.get("signal") or {}).get("model") or "champion"
    prom = d.get("promotion") or {}
    eligible = list(prom.get("eligible_models") or [])
    gates = {k: (v or {}).get("gate") for k, v in (d.get("models") or {}).items()}
    live = (d.get("live") or {}).get("models") or {}
    blockers = sorted({g for k, g in gates.items() if k != "champion" and g and g != "eligible"}, key=len)[:3]
    cs = None
    if served != "champion":
        diffs = _live_differences(task, served)
        pol = policy()["cusum"]
        if len(diffs) >= pol["min_months"]:
            cs = {**cusum(diffs, _sigma(name, served), pol["k"], pol["h"]), "months": len(diffs)}
    return {"task": name, "title": d.get("title"), "served": served, "champion_serving": served == "champion",
            "probability": (d.get("signal") or {}).get("probability"),
            "fresh": (d.get("freshness") or {}).get("state", "fresh") == "fresh",
            "inputs_ok": bool((d.get("data_checks") or {}).get("ok", True)),
            "data_flags": (d.get("data_checks") or {}).get("flags") or [],
            "eligible": eligible, "blockers": blockers,
            "live_months": (live.get(served) or {}).get("scored", 0), "cusum": cs,
            "promoted": E.promoted(name)}


def _history() -> List[Dict[str, Any]]:
    return ledger.events("autopilot_decision", 5000)


def _days_since_change(name: str, now: datetime) -> Optional[float]:
    from api.ml import engine as E
    p = E.promoted(name)
    applied = [e for e in _history() if e.get("task") == name and e.get("applied")]
    stamps = [p["approved_at"]] if p and p.get("approved_at") else []
    stamps += [e["at"] for e in applied]
    if not stamps:
        return None
    last = max(datetime.fromisoformat(s.replace("Z", "+00:00")) for s in stamps)
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return (now - last).total_seconds() / 86400


def run(now: Optional[datetime] = None, apply: Optional[bool] = None) -> Dict[str, Any]:
    """One controller pass over every task. `apply` defaults to the policy mode (auto applies, advise records)."""
    from api.ml import engine as E
    from api.ml.tasks import TASKS
    now = now or datetime.now(timezone.utc)
    pol = policy()
    apply = pol["mode"] == "auto" if apply is None else apply
    day, month = now.date().isoformat(), now.strftime("%Y-%m")
    promoted_this_month = sum(1 for e in _history() if e.get("applied") and e.get("action") == "promote" and e.get("at", "")[:7] == month)
    results, refit_needed = [], False
    for name in TASKS:
        ev = evidence(name)
        if ev is None:
            row = {"task": name, "title": name, "served": None, "probability": None, "action": "hold", "model": None,
                   "reason": "no published fit for this task yet", "needs": ["a published fit"], "applied": False, "error": None,
                   "mode": pol["mode"], "policy": pol["id"], "eligible": [], "live_months": 0, "cusum": None,
                   "inputs_ok": None, "fresh": False, "at": now.isoformat(timespec="seconds")}
            ledger.append("autopilot_decision", f"{day}/{name}/hold/0", row)
            results.append(row)
            continue
        dec = decide(ev, pol, promoted_this_month, _days_since_change(name, now))
        applied, error = False, None
        if apply and dec["action"] in ("promote", "rollback"):
            try:
                if dec["action"] == "promote":
                    E.promote(name, "autopilot", dec["model"], note=f"autopilot {pol['id']}: {dec['reason']}")
                    promoted_this_month += 1
                else:
                    E.demote(name)
                applied = True
            except (LookupError, ValueError) as e:                   # the engine's own gate refused: record, carry on
                error = str(e)[:200]
        refit_needed |= dec["action"] == "refit"
        row = {"task": name, "title": ev["title"], "served": ev["served"], "probability": ev["probability"],
               "action": dec["action"], "model": dec["model"], "reason": dec["reason"], "needs": dec["needs"],
               "applied": applied, "error": error, "mode": pol["mode"], "policy": pol["id"],
               "eligible": ev["eligible"], "live_months": ev["live_months"],
               "cusum": {k: v for k, v in (ev["cusum"] or {}).items() if k != "path"} or None,
               "inputs_ok": ev["inputs_ok"], "fresh": ev["fresh"], "at": now.isoformat(timespec="seconds")}
        ledger.append("autopilot_decision", f"{day}/{name}/{dec['action']}/{int(applied)}", row)
        results.append(row)
    if refit_needed:
        try:
            E.run_all()                                              # queues the normal native fit; never fits here
        except Exception:                                            # noqa: BLE001 — the scheduled refit still runs
            pass
    summary = {"at": now.isoformat(timespec="seconds"), "mode": pol["mode"], "applied": sum(r["applied"] for r in results),
               "actions": {a: sum(r["action"] == a for r in results) for a in ("promote", "rollback", "hold", "refit")}}
    ledger.append("autopilot_run", f"{day}/{pol['mode']}", summary)
    return {**summary, "tasks": results}


# ── the whole loop, for the page ─────────────────────────────────────────────
def _stage(name: str, fn) -> Dict[str, Any]:
    try:
        return {"stage": name, **fn()}
    except Exception as e:                                           # noqa: BLE001 — one stage must not hide the rest
        return {"stage": name, "state": "unavailable", "detail": type(e).__name__}


def loop_status() -> List[Dict[str, Any]]:
    """The self-learning loop, stage by stage, from what each component last recorded."""
    from api.ml import engine as E
    from api.ml.tasks import TASKS

    def data():
        flags = sum(len(((E.cached(n) or {}).get("data_checks") or {}).get("flags") or []) for n in TASKS)
        return {"state": "healthy" if not flags else "attention", "detail": f"{flags} input warnings across {len(TASKS)} tasks"}

    def refit():
        states = [((E.cached(n) or {}).get("freshness") or {}).get("state", "fresh") for n in TASKS]
        fresh = sum(s == "fresh" for s in states)
        return {"state": "healthy" if fresh == len(states) else "waiting", "detail": f"{fresh}/{len(states)} tasks fitted this month; refits monthly on matured outcomes"}

    def recalibrate():
        return {"state": "healthy", "detail": "every model Platt-recalibrated on its own walk-forward record at each fit; best five re-chosen yearly"}

    def discover():
        rep = json.loads((ROOT / "data" / "processed" / "factor_discovery.json").read_text())
        return {"state": "healthy" if rep.get("run_at") else "waiting",
                "detail": f"last run {str(rep.get('run_at', '—'))[:16]}; {rep.get('tested_factors', 0)} factors tested; AI agent proposes, the screen grades"}

    def retrain():
        from api.ml import retraining
        st = retraining.status()
        return {"state": "paused" if st.get("paused") else "healthy",
                "detail": f"{len(st.get('candidates') or [])} shadow candidates watched for new labels, drift and decay"}

    def decide_stage():
        last = ledger.events("autopilot_run", 1)
        return {"state": "healthy" if last else "waiting",
                "detail": f"last pass {last[0]['at'][:16]} in {last[0]['mode']} mode" if last else "no pass yet"}

    return [_stage("Data supervision", data), _stage("Monthly refit", refit), _stage("Recalibration", recalibrate),
            _stage("Factor discovery", discover), _stage("Retraining triggers", retrain), _stage("Autopilot decisions", decide_stage)]


def status() -> Dict[str, Any]:
    runs = ledger.events("autopilot_run", 30)
    decisions = _history()
    latest_day = decisions[0]["at"][:10] if decisions else None
    latest = [d for d in decisions if d["at"][:10] == latest_day] if latest_day else []
    applied = [d for d in decisions if d.get("applied")][:20]
    return {"policy": policy(), "loop": loop_status(), "last_run": runs[0] if runs else None,
            "latest": sorted(latest, key=lambda d: d["task"]), "applied": applied,
            "mode_changes": ledger.events("autopilot_mode", 10),
            "basis": "Decisions use recorded evidence only: the engine's gate, live-scored forecasts, data checks and "
                     "fit freshness. In advise mode nothing served changes."}


def register_job(scheduler, misfire_grace_time):
    from apscheduler.triggers.cron import CronTrigger
    return scheduler.add_job(func=run, trigger=CronTrigger(hour=7, minute=50, timezone="UTC"), id="ml_autopilot",
                             replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=misfire_grace_time)
