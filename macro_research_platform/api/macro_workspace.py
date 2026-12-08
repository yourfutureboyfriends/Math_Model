"""
Macro workspace services: prospective snapshots, "what changed", model cards, forecast evidence, monitoring rules
and hypothetical scenarios.

Snapshots
    Every successful dashboard build (api/handlers/dashboard_handler._store) records a compact snapshot of the
    model outputs plus the latest observation of every tracked input series (from the release-calendar freshness
    report). The time recorded is this SERVER's receipt time. Snapshots are captured prospectively only: nothing here
    reconstructs a past dashboard from today's (revised) data, so comparison history starts at the first snapshot,
    and the API says when that was.

What changed
    `what_changed(base, current)` compares two stored snapshots and returns deterministic, evidence-linked items:
      * new_release   — a series' latest observation period advanced (first seen by this server at <time>;
                        the agency's publication time is not known from FRED and is not claimed)
      * revision      — the same observation period now carries a different value
      * model_output  — a material change in a model output (thresholds in MATERIAL)
      * attribution   — new data vs model/configuration change (code+config digest), or both / neither
      * data_gap      — inputs behind their release calendar or unavailable
      * disagreement  — deterministic cross-checks (nowcast models, regime vs macro model, recession vs composite)

Monitoring
    Per fund+owner rules. Firing writes into the existing `workflow_events` inbox (unique fingerprint = dedupe) and
    honours a cooldown. Category `data_quality` (source failures, overdue observations) is kept apart from
    `economic_signal` (releases, revisions, thresholds, model-state changes). In-app only; nothing is sent externally.

Scenarios
    Saved, clearly-labelled HYPOTHETICAL shocks per fund+owner. Shocks the existing What-if factor engine supports
    (api/what_if.py: parallel 10Y move, USD, commodities, equities, HY spread, VIX) are run through it; others
    (policy-rate change, inflation/growth surprises, curve twists) are listed as unsupported with no impact
    invented, unless the user supplies an explicit pass-through assumption, which is labelled as such.
    Scenarios never change production model settings and never create orders.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from api.macro_units import finite

_ROOT = Path(__file__).resolve().parent

# ── Model cards ──────────────────────────────────────────────────────────────
# One registry for what each headline output is, so every panel shows the same description.
MODEL_CARDS: Dict[str, Dict[str, Any]] = {
    "regime": {
        "name": "Signal regime (growth × inflation quadrant)", "output": "regime label + confidence score",
        "output_type": "model score (not a calibrated probability)",
        "target": "Current growth/inflation quadrant", "horizon": "nowcast (current state)",
        "inputs": ["S&P 500 momentum (growth proxy)", "CPI / breakevens (inflation)", "FRED macro series"],
        "missing_input_behaviour": "Section is withheld when core inputs are unavailable; a switch needs 5 trading days of confirmation.",
        "limitations": "Growth is read from equity momentum, so the label turns with markets first. Confidence is a score, not a probability.",
        "validation": "Regime confirmation rule chosen after review of historical switches (see docs/model-accuracy notes); no calibrated hit-rate is claimed.",
        "panel": "regime", "code": ["regime_data.py", "regime_context.py"],
    },
    "recession": {
        "name": "Recession probability, next 12 months", "output": "probability",
        "output_type": "calibrated probability (Platt-recalibrated probit ensemble)",
        "target": "NBER recession starting within 12 months", "horizon": "12 months",
        "inputs": ["10Y–3M term spread", "HY credit spread", "payrolls"],
        "missing_input_behaviour": "Probability is null (never 0%) when inputs are missing.",
        "limitations": "Few recessions in sample; out-of-sample AUROC ≈ 0.88 is a historical-fit statistic over revised data, not a prospective record.",
        "validation": "Walk-forward out-of-sample test on revised data (historical fit). Prospective record starts with this server's snapshots.",
        "panel": "key-metrics", "code": ["handlers/dashboard_sections.py"],
    },
    "composite": {
        "name": "Composite signal (model ensemble)", "output": "score 0–1 (0.5 neutral)",
        "output_type": "model score (not a probability)",
        "target": "Direction of risk assets", "horizon": "tactical (weeks–months)",
        "inputs": ["growth, inflation, liquidity, risk signals", "ensemble model votes"],
        "missing_input_behaviour": "Missing components are dropped from the equal-weighted mean; agreement counts distinct drivers.",
        "limitations": "Agreement between models is not statistical uncertainty; components share inputs.",
        "validation": "See Signal Performance (Quant) for the historical record; no calibration is claimed.",
        "panel": "ensemble", "code": ["handlers/signal_handler.py"],
    },
    "nowcast": {
        "name": "US real GDP nowcast", "output": "% q/q saar for the current quarter",
        "output_type": "third-party model estimates (Atlanta Fed GDPNow, NY Fed Staff Nowcast)",
        "target": "BEA advance estimate of real GDP growth, q/q saar", "horizon": "current quarter",
        "inputs": ["FRED GDPNOW", "NY Fed Staff Nowcast"],
        "missing_input_behaviour": "Model range shown only when both models cover the same quarter.",
        "limitations": "The 'model range' is the spread between two models, NOT a confidence or prediction interval.",
        "validation": "Prospective record from this server's snapshots vs the BEA first (advance) vintage via ALFRED.",
        "panel": "nowcast", "code": ["handlers/dashboard_sections.py"],
    },
}

# Material-change thresholds (absolute) for model outputs.
MATERIAL = {"recession_probability": 0.05, "composite_score": 0.05, "regime_confidence": 0.10,
            "nowcast": 0.30, "ten_year": 0.10, "vix": 3.0}
OUTPUT_UNITS = {"recession_probability": "probability (0–1)", "composite_score": "score (0–1)",
                "regime_confidence": "score (0–1)", "nowcast": "% q/q saar", "ten_year": "% (level)", "vix": "index points"}
OUTPUT_PANEL = {"recession_probability": "key-metrics", "composite_score": "ensemble", "regime": "regime",
                "regime_confidence": "regime", "nowcast": "nowcast", "ten_year": "yield-curve", "vix": "risk-indicators"}


def model_version() -> str:
    """Digest of the model code and configuration that produce the snapshot outputs. A change between two
    snapshots means outputs may have moved because the model changed, not only because data did."""
    names = sorted({n for c in MODEL_CARDS.values() for n in c["code"]})
    h = hashlib.sha256()
    for n in names:
        p = _ROOT / n
        if p.exists():
            h.update(n.encode())
            h.update(p.read_bytes())
    cfg = _ROOT.parent / "config"
    for p in sorted(cfg.glob("*.json")) if cfg.exists() else []:
        if p.name.startswith(("model", "regime", "recession", "signal", "ensemble")):
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


# ── Storage ──────────────────────────────────────────────────────────────────
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE IF NOT EXISTS macro_snapshots (
      id INTEGER PRIMARY KEY AUTOINCREMENT, captured_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
      dashboard_built_at TEXT, server_status TEXT, model_version TEXT NOT NULL, content_sha TEXT NOT NULL,
      payload TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS macro_snapshots_time ON macro_snapshots(captured_at);
    CREATE TABLE IF NOT EXISTS macro_monitor_rules (
      fund TEXT NOT NULL, owner TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, params TEXT NOT NULL,
      cooldown_minutes INTEGER NOT NULL, enabled INTEGER NOT NULL, created_at TEXT NOT NULL,
      last_fired_at TEXT, last_key TEXT, PRIMARY KEY(fund, owner, id));
    CREATE TABLE IF NOT EXISTS macro_scenarios (
      fund TEXT NOT NULL, owner TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, payload TEXT NOT NULL,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(fund, owner, id));
    CREATE TABLE IF NOT EXISTS macro_monitor_schedule (
      fund TEXT NOT NULL, owner TEXT NOT NULL, enabled INTEGER NOT NULL, interval_minutes INTEGER NOT NULL,
      next_run_at TEXT, last_run_at TEXT, last_success_at TEXT, last_status TEXT, last_error TEXT,
      missed_runs INTEGER NOT NULL DEFAULT 0, consecutive_failures INTEGER NOT NULL DEFAULT 0, updated_at TEXT,
      PRIMARY KEY(fund, owner));
    CREATE TABLE IF NOT EXISTS macro_monitor_runs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, fund TEXT NOT NULL, owner TEXT NOT NULL, origin TEXT NOT NULL,
      due_at TEXT, started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, fired INTEGER, suppressed INTEGER,
      missed INTEGER, snapshot_id INTEGER, detail TEXT);
    CREATE INDEX IF NOT EXISTS macro_monitor_runs_scope ON macro_monitor_runs(fund, owner, id);
    CREATE TABLE IF NOT EXISTS workflow_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT, fund TEXT NOT NULL, owner TEXT NOT NULL,
      fingerprint TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(fund, owner, fingerprint));
    """)
    return c


# ── Snapshot extraction ──────────────────────────────────────────────────────
def extract(dash: Dict[str, Any], freshness: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The compact, comparable content of one dashboard build. Missing values stay None (never 0)."""
    g = lambda *path: _dig(dash, *path)
    nowcast_models = [{"model": m.get("model"), "value": finite(m.get("value")), "quarter": m.get("quarter"),
                       "as_of": m.get("asOf")} for m in (g("nowcast", "models") or []) if isinstance(m, dict)]
    outputs = {
        "regime": g("regime", "current"),
        "regime_confidence": finite(g("regime", "confidenceScore")),
        "regime_alert": g("regime", "alert"),
        "recession_probability": finite(g("recession", "probability")),
        "composite_score": finite(g("ensemble", "score")) if g("ensemble") else None,
        "composite_conviction": g("ensemble", "conviction"),
        "nowcast": finite(g("nowcast", "gdpNowcast")),
        "nowcast_quarter": g("nowcast", "quarter"),
        "nowcast_models": nowcast_models,
        "ten_year": finite(g("keyMetrics", "tenYearYield")),
        "vix": finite(g("keyMetrics", "vix")),
    }
    series = []
    for r in (freshness or {}).get("series", []) or []:
        series.append({"series_id": r.get("series_id"), "name": r.get("name"), "unit": r.get("unit"),
                       "frequency": r.get("frequency"), "last_observation_date": r.get("last_observation_date"),
                       "value": finite(r.get("latest_value")), "state": r.get("state"), "status": r.get("status"),
                       "next_expected_release": r.get("next_expected_release"),
                       "release_date_basis": r.get("release_date_basis"),
                       "value_date": r.get("value_date"), "note": r.get("note")})
    upcoming = [{"indicator": u.get("indicator"), "date": u.get("nextRelease"), "date_basis": u.get("dateBasis"),
                 "importance": u.get("importance"), "series_id": u.get("seriesId")}
                for u in (dash.get("dataToWatch") or []) if isinstance(u, dict)]
    return {"outputs": outputs, "series": series, "upcoming": upcoming,
            "freshness_checked_at": (freshness or {}).get("checked_at"),
            "freshness_available": bool((freshness or {}).get("available"))}


def _dig(d, *path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def capture(dash: Dict[str, Any], freshness: Optional[Dict[str, Any]], now: Optional[str] = None,
            version: Optional[str] = None) -> Dict[str, Any]:
    """Store a snapshot of one successful build. Identical content only refreshes `last_seen_at`."""
    content = extract(dash, freshness)
    version = version or model_version()
    sha = _sha({"content": content, "model_version": version})
    stamp = now or _now()
    meta = dash.get("metadata") or {}
    with connect() as c:
        last = c.execute("SELECT id, content_sha FROM macro_snapshots ORDER BY id DESC LIMIT 1").fetchone()
        if last and last["content_sha"] == sha:
            c.execute("UPDATE macro_snapshots SET last_seen_at=? WHERE id=?", (stamp, last["id"]))
            return {"id": last["id"], "created": False}
        cur = c.execute("INSERT INTO macro_snapshots(captured_at,last_seen_at,dashboard_built_at,server_status,"
                        "model_version,content_sha,payload) VALUES(?,?,?,?,?,?,?)",
                        (stamp, stamp, meta.get("lastRefreshed") or dash.get("timestamp"), meta.get("dataStatus"),
                         version, sha, json.dumps(content, default=str)))
        # Bounded retention: keep the newest 5,000 distinct snapshots.
        c.execute("DELETE FROM macro_snapshots WHERE id <= (SELECT id FROM macro_snapshots ORDER BY id DESC "
                  "LIMIT 1 OFFSET 5000)")
        return {"id": cur.lastrowid, "created": True}


def _row(r) -> Dict[str, Any]:
    return {"id": r["id"], "captured_at": r["captured_at"], "last_seen_at": r["last_seen_at"],
            "dashboard_built_at": r["dashboard_built_at"], "server_status": r["server_status"],
            "model_version": r["model_version"], **json.loads(r["payload"])}


def snapshot(sid: int) -> Optional[Dict[str, Any]]:
    with connect() as c:
        r = c.execute("SELECT * FROM macro_snapshots WHERE id=?", (sid,)).fetchone()
    return _row(r) if r else None


def snapshot_list(limit: int = 200) -> Dict[str, Any]:
    with connect() as c:
        rows = c.execute("SELECT id, captured_at, last_seen_at, server_status, model_version FROM macro_snapshots "
                         "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        first = c.execute("SELECT MIN(captured_at) FROM macro_snapshots").fetchone()[0]
        total = c.execute("SELECT COUNT(*) FROM macro_snapshots").fetchone()[0]
    return {"snapshots": [dict(r) for r in rows], "history_starts": first, "count": total}


def _resolve(c, compare: str) -> Tuple[Optional[Dict], Optional[Dict], Optional[str]]:
    """(base, current, reason). compare = 'previous' | 'snapshot:<id>' | an ISO timestamp (latest at or before)."""
    cur = c.execute("SELECT * FROM macro_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    if not cur:
        return None, None, "No snapshot has been captured yet; comparison history starts with the first successful dashboard build."
    base = None
    if compare in ("", "previous"):
        base = c.execute("SELECT * FROM macro_snapshots WHERE id<? ORDER BY id DESC LIMIT 1", (cur["id"],)).fetchone()
    elif compare.startswith("snapshot:"):
        try:
            base = c.execute("SELECT * FROM macro_snapshots WHERE id=?", (int(compare.split(":", 1)[1]),)).fetchone()
        except ValueError:
            raise ValueError("snapshot comparison must be snapshot:<integer id>")
    else:
        from api.workflows.evidence import instant
        at = instant(compare)
        # last_seen_at: a snapshot is the state the server held from captured_at until it was replaced.
        base = c.execute("SELECT * FROM macro_snapshots WHERE captured_at<=? ORDER BY id DESC LIMIT 1", (at,)).fetchone()
    if base is None:
        return None, _row(cur), "No stored snapshot exists at or before the selected comparison point."
    return _row(base), _row(cur), None


# ── What changed ─────────────────────────────────────────────────────────────
def diff(base: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic comparison of two snapshots. Every item names its evidence (snapshot ids, series, panel)."""
    ev = {"base_snapshot": base["id"], "current_snapshot": current["id"]}
    items: List[Dict[str, Any]] = []
    bser = {s["series_id"]: s for s in base.get("series", []) if s.get("series_id")}
    new_data = False
    for s in current.get("series", []):
        sid = s.get("series_id")
        b = bser.get(sid)
        if not sid or not b or not s.get("last_observation_date"):
            continue
        if b.get("last_observation_date") and s["last_observation_date"] > b["last_observation_date"]:
            new_data = True
            items.append({"type": "new_release", "series_id": sid, "name": s.get("name"), "unit": s.get("unit"),
                          "observation_period": s["last_observation_date"], "value": s.get("value"),
                          "previous_period": b["last_observation_date"], "previous_value": b.get("value"),
                          "first_seen_by_server": current["captured_at"],
                          "statement": f"{s.get('name')}: new observation for {s['last_observation_date']} "
                                       f"({_fmt(s.get('value'))} {s.get('unit') or ''}).".replace("  ", " "),
                          "availability_note": "Time is when this server first stored it, not the agency's publication time.",
                          "link": {"panel": "economic-calendar", "series_id": sid}, "evidence": ev})
        elif s["last_observation_date"] == b.get("last_observation_date") and _changed(s.get("value"), b.get("value"), 1e-9):
            new_data = True
            items.append({"type": "revision", "series_id": sid, "name": s.get("name"), "unit": s.get("unit"),
                          "observation_period": s["last_observation_date"], "value": s.get("value"),
                          "previous_value": b.get("value"), "first_seen_by_server": current["captured_at"],
                          "statement": f"{s.get('name')}: value for {s['last_observation_date']} changed from "
                                       f"{_fmt(b.get('value'))} to {_fmt(s.get('value'))} (revision of published data "
                                       f"or of the displayed transform's base).",
                          "link": {"panel": "economic-calendar", "series_id": sid}, "evidence": ev})
    bo, co = base.get("outputs", {}), current.get("outputs", {})
    output_changes = []
    if bo.get("regime") != co.get("regime") and (bo.get("regime") or co.get("regime")):
        output_changes.append({"type": "model_output", "output": "regime", "from": bo.get("regime"), "to": co.get("regime"),
                               "statement": f"Regime changed from {bo.get('regime') or 'unavailable'} to {co.get('regime') or 'unavailable'}.",
                               "link": {"panel": "regime"}, "evidence": ev})
    for key, thr in MATERIAL.items():
        a, b2 = finite(bo.get(key)), finite(co.get(key))
        if (a is None) != (b2 is None):
            output_changes.append({"type": "model_output", "output": key, "from": a, "to": b2, "units": OUTPUT_UNITS[key],
                                   "statement": f"{_label(key)} became {'unavailable' if b2 is None else 'available'}.",
                                   "link": {"panel": OUTPUT_PANEL[key]}, "evidence": ev})
        elif a is not None and b2 is not None and abs(b2 - a) >= thr - 1e-12:
            output_changes.append({"type": "model_output", "output": key, "from": a, "to": b2, "change": round(b2 - a, 4),
                                   "units": OUTPUT_UNITS[key], "material_threshold": thr,
                                   "statement": f"{_label(key)} moved {_fmt(a)} → {_fmt(b2)} ({OUTPUT_UNITS[key]}).",
                                   "link": {"panel": OUTPUT_PANEL[key]}, "evidence": ev})
    items.extend(output_changes)
    model_changed = base.get("model_version") != current.get("model_version")
    if output_changes:
        if model_changed and new_data:
            basis = ("both", "Model/configuration code changed AND new input data arrived between these snapshots; "
                             "their effects cannot be separated without re-running the old model on the new data.")
        elif model_changed:
            basis = ("model_or_configuration", "Model/configuration code changed; tracked input observations did not.")
        elif new_data:
            basis = ("new_data", "Tracked input observations changed; model/configuration code did not.")
        else:
            basis = ("untracked_inputs", "Neither tracked macro observations nor model code changed — the move comes from "
                                         "inputs not tracked per series here (market prices, intraday data).")
        items.append({"type": "attribution", "basis": basis[0], "statement": basis[1],
                      "model_version": {"base": base.get("model_version"), "current": current.get("model_version")},
                      "link": {"panel": "macro-glance"}, "evidence": ev})
    return {"base": {"id": base["id"], "captured_at": base["captured_at"]},
            "current": {"id": current["id"], "captured_at": current["captured_at"], "last_seen_at": current["last_seen_at"]},
            "items": items, "model_version_changed": model_changed}


def gaps(current: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    if not current.get("freshness_available"):
        out.append({"type": "data_gap", "category": "data_quality", "series_id": None,
                    "statement": "The release-calendar freshness check was unavailable for this snapshot; per-series status is unknown.",
                    "link": {"panel": "system-health"}})
    for s in current.get("series", []):
        if s.get("state") in ("LATE", "MISSING_PERIODS", "UNAVAILABLE"):
            out.append({"type": "data_gap", "category": "data_quality", "series_id": s.get("series_id"), "state": s.get("state"),
                        "statement": f"{s.get('name')}: {str(s.get('state')).lower().replace('_', ' ')} "
                                     f"(last observation {s.get('last_observation_date') or 'none'}).",
                        "link": {"panel": "system-health", "series_id": s.get("series_id")}})
    return out


def disagreements(current: Dict[str, Any]) -> List[Dict[str, Any]]:
    o = current.get("outputs", {})
    out = []
    models = [m for m in o.get("nowcast_models") or [] if finite(m.get("value")) is not None]
    same_q = [m for m in models if m.get("quarter") == o.get("nowcast_quarter")]
    if len(same_q) >= 2:
        hi, lo = max(same_q, key=lambda m: m["value"]), min(same_q, key=lambda m: m["value"])
        if hi["value"] - lo["value"] >= 1.0:
            out.append({"type": "disagreement", "statement": f"GDP nowcasts for {o.get('nowcast_quarter')} differ by "
                        f"{hi['value'] - lo['value']:.1f} pp ({hi['model']} {hi['value']:.1f}% vs {lo['model']} {lo['value']:.1f}%, q/q saar). "
                        "This is model disagreement, not a statistical interval.", "link": {"panel": "nowcast"}})
    rec, comp = finite(o.get("recession_probability")), finite(o.get("composite_score"))
    if rec is not None and comp is not None and rec >= 0.3 and comp >= 0.55:
        out.append({"type": "disagreement", "statement": f"Recession probability is {rec:.0%} while the composite signal is "
                    f"risk-on ({comp:.2f}).", "link": {"panel": "ensemble"}})
    alert = o.get("regime_alert") or ""
    if "calls" in alert and "macro model" in alert:
        out.append({"type": "disagreement", "statement": alert, "link": {"panel": "regime"}})
    return out


def overview(compare: str = "previous") -> Dict[str, Any]:
    """'What changed' for the Macro overview."""
    with connect() as c:
        base, current, reason = _resolve(c, compare)
        first = c.execute("SELECT MIN(captured_at) FROM macro_snapshots").fetchone()[0]
    out: Dict[str, Any] = {"history_starts": first, "compare": compare, "model_cards": MODEL_CARDS,
                           "method": "Deterministic comparison of stored server snapshots. No past state is reconstructed "
                                     "from revised data; history exists only from the first snapshot."}
    if current is None:
        return {**out, "available": False, "reason": reason, "items": [], "gaps": [], "disagreements": [], "upcoming": []}
    out.update({"available": True, "current": {"id": current["id"], "captured_at": current["captured_at"],
                                               "last_seen_at": current["last_seen_at"],
                                               "server_status": current["server_status"],
                                               "model_version": current["model_version"],
                                               "outputs": current["outputs"]},
                "gaps": gaps(current), "disagreements": disagreements(current),
                "upcoming": [u for u in current.get("upcoming", [])][:12]})
    if base is None:
        return {**out, "comparison_available": False, "reason": reason, "items": []}
    d = diff(base, current)
    return {**out, "comparison_available": True, "base": d["base"], "items": d["items"],
            "model_version_changed": d["model_version_changed"]}


def _changed(a, b, tol) -> bool:
    a, b = finite(a), finite(b)
    if a is None and b is None:
        return False
    if (a is None) != (b is None):
        return True
    return abs(a - b) > tol


def _fmt(v) -> str:
    v = finite(v)
    if v is None:
        return "n/a"
    return f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:,.0f}"


def _label(key: str) -> str:
    return {"recession_probability": "Recession probability", "composite_score": "Composite signal",
            "regime_confidence": "Regime confidence", "nowcast": "GDP nowcast", "ten_year": "US 10Y yield",
            "vix": "VIX"}.get(key, key)


# ── Forecast evidence (nowcast) ──────────────────────────────────────────────
def nowcast_evidence(realized: Optional[Dict[str, Dict[str, Any]]] = None, target_vintage: str = "first") -> Dict[str, Any]:
    """Server-recorded nowcast values per quarter (first and last recorded) beside the realised outcome for the
    chosen target vintage. `realized` = {quarter: {"value":…, "vintage_date":…}} (from ALFRED); quarters with no
    realised value are 'pending'. Original record times are preserved."""
    with connect() as c:
        rows = c.execute("SELECT id, captured_at, payload FROM macro_snapshots ORDER BY id").fetchall()
    by_q: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        o = json.loads(r["payload"]).get("outputs", {})
        for m in o.get("nowcast_models") or []:
            v, q = finite(m.get("value")), m.get("quarter")
            if v is None or not q:
                continue
            key = f"{q}|{m.get('model')}"
            e = by_q.setdefault(key, {"quarter": q, "model": m.get("model"), "first": None, "last": None, "records": 0})
            rec = {"value": v, "recorded_at": r["captured_at"], "snapshot": r["id"]}
            if e["first"] is None:
                e["first"] = rec
            e["last"] = rec
            e["records"] += 1
    out = []
    for e in sorted(by_q.values(), key=lambda x: (x["quarter"], x["model"] or "")):
        real = (realized or {}).get(e["quarter"])
        if real and real.get("vintage_date") and e["last"]["recorded_at"][:10] >= real["vintage_date"]:
            # Only forecasts recorded BEFORE the target vintage was published count.
            e = {**e, "last": None}
        out.append({**e, "realized": real, "status": "matured" if real else "pending",
                    "error_pp": (round(e["last"]["value"] - real["value"], 2)
                                 if real and e.get("last") and finite(real.get("value")) is not None else None)})
    return {"target": "BEA real GDP, % q/q saar", "target_vintage": target_vintage, "rows": out,
            "history_starts": rows[0]["captured_at"] if rows else None,
            "note": "Prospective: values as recorded by this server at the time. Imported archives (e.g. FRED's GDPNOW "
                    "series) are not used as a track record. Errors use the last value recorded before the target "
                    "vintage date."}


# ── Monitoring rules ─────────────────────────────────────────────────────────
RULE_KINDS = {
    "release": "economic_signal", "revision": "economic_signal", "threshold": "economic_signal",
    "model_state": "economic_signal", "source_overdue": "data_quality",
}


def rule_save(fund: str, owner: str, body: Dict[str, Any]) -> Dict[str, Any]:
    kind = body.get("kind")
    if kind not in RULE_KINDS:
        raise ValueError(f"Unsupported rule kind; use one of {sorted(RULE_KINDS)}")
    params = dict(body.get("params") or {})
    if kind in ("release", "revision") and not params.get("series_id"):
        raise ValueError("Release and revision rules need a series_id")
    if kind == "threshold":
        if params.get("output") not in MATERIAL and not params.get("series_id"):
            raise ValueError(f"Threshold rules need an output ({sorted(MATERIAL)}) or a series_id")
        if params.get("op") not in (">=", "<=") or finite(params.get("value")) is None:
            raise ValueError("Threshold rules need op '>=' or '<=' and a finite value")
    if kind == "model_state" and params.get("output", "regime") != "regime":
        raise ValueError("Model-state rules currently watch the regime label")
    cooldown = int(body.get("cooldown_minutes", 360))
    if not 0 <= cooldown <= 7 * 24 * 60:
        raise ValueError("Cooldown must be between 0 minutes and 7 days")
    rid = body.get("id") or "mr:" + uuid.uuid4().hex[:12]
    with connect() as c:
        if c.execute("SELECT COUNT(*) FROM macro_monitor_rules WHERE fund=? AND owner=?", (fund, owner)).fetchone()[0] >= 100 \
                and not c.execute("SELECT 1 FROM macro_monitor_rules WHERE fund=? AND owner=? AND id=?", (fund, owner, rid)).fetchone():
            raise ValueError("Monitoring rule limit is 100 per account/fund")
        c.execute("INSERT INTO macro_monitor_rules(fund,owner,id,kind,params,cooldown_minutes,enabled,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(fund,owner,id) DO UPDATE SET kind=excluded.kind, "
                  "params=excluded.params, cooldown_minutes=excluded.cooldown_minutes, enabled=excluded.enabled",
                  (fund, owner, rid, kind, json.dumps(params), cooldown, int(bool(body.get("enabled", True))), _now()))
    return {"id": rid, "kind": kind, "category": RULE_KINDS[kind], "params": params, "cooldown_minutes": cooldown}


def rules(fund: str, owner: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM macro_monitor_rules WHERE fund=? AND owner=? ORDER BY created_at", (fund, owner)).fetchall()
    return [{**dict(r), "params": json.loads(r["params"]), "category": RULE_KINDS.get(r["kind"]), "enabled": bool(r["enabled"])}
            for r in rows]


def rule_delete(fund: str, owner: str, rid: str) -> None:
    with connect() as c:
        if not c.execute("DELETE FROM macro_monitor_rules WHERE fund=? AND owner=? AND id=?", (fund, owner, rid)).rowcount:
            raise ValueError("Rule not found in this account/fund")


def _triggers(rule: Dict[str, Any], view: Dict[str, Any]) -> List[Tuple[str, str]]:
    """(dedupe key, statement) for every condition this rule matches in the overview."""
    p, kind, out = rule["params"], rule["kind"], []
    items = view.get("items", [])
    if kind in ("release", "revision"):
        want = "new_release" if kind == "release" else "revision"
        for i in items:
            if i["type"] == want and i.get("series_id") == p["series_id"]:
                if kind == "revision" and finite(p.get("min_abs_change")) is not None and \
                        abs((finite(i.get("value")) or 0) - (finite(i.get("previous_value")) or 0)) < float(p["min_abs_change"]):
                    continue
                out.append((f"{want}:{i['series_id']}:{i['observation_period']}:{i.get('value')}", i["statement"]))
    elif kind == "source_overdue":
        for g in view.get("gaps", []):
            if not p.get("series_id") or g.get("series_id") == p["series_id"]:
                out.append((f"gap:{g.get('series_id')}:{g.get('state')}", g["statement"]))
    elif kind == "model_state":
        for i in items:
            if i["type"] == "model_output" and i.get("output") == "regime":
                out.append((f"regime:{i.get('from')}->{i.get('to')}", i["statement"]))
    elif kind == "threshold":
        cur = view.get("current") or {}
        if p.get("output"):
            v, name = finite((cur.get("outputs") or {}).get(p["output"])), _label(p["output"])
        else:
            s = next((s for s in (snapshot(cur["id"]) or {}).get("series", []) if s.get("series_id") == p["series_id"]), {}) if cur else {}
            v, name = finite(s.get("value")), p["series_id"]
        lim = float(p["value"])
        if v is not None and (v >= lim if p["op"] == ">=" else v <= lim):
            out.append((f"threshold:{p.get('output') or p.get('series_id')}:{p['op']}{lim}",
                        f"{name} is {_fmt(v)}, {'at or above' if p['op'] == '>=' else 'at or below'} {_fmt(lim)}."))
    return out


def evaluate(fund: str, owner: str, view: Optional[Dict[str, Any]] = None, now: Optional[datetime] = None,
             categories: Optional[set] = None) -> Dict[str, Any]:
    """Run this account/fund's rules against the current overview. Inserts inbox events; fingerprints dedupe exact
    repeats and the cooldown suppresses new keys for the same rule until it has elapsed."""
    view = view or overview("previous")
    now = now or datetime.now(timezone.utc)
    fired, suppressed = [], []
    for rule in rules(fund, owner):
        if not rule["enabled"] or (categories is not None and rule["category"] not in categories):
            continue
        for key, statement in _triggers(rule, view):
            last = rule.get("last_fired_at")
            if last and rule.get("last_key") != key and now < datetime.fromisoformat(last) + timedelta(minutes=rule["cooldown_minutes"]):
                suppressed.append({"rule": rule["id"], "key": key, "reason": "cooldown"})
                continue
            event = {"kind": "macro_monitor", "category": rule["category"], "rule_id": rule["id"], "rule_kind": rule["kind"],
                     "summary": statement, "dedupe_key": key, "symbol": "",
                     "evidence": {"snapshot": (view.get("current") or {}).get("id"), "base_snapshot": (view.get("base") or {}).get("id")},
                     "note": "Data-quality alert" if rule["category"] == "data_quality" else "Economic signal; not a trading instruction"}
            with connect() as c:
                cur = c.execute("INSERT OR IGNORE INTO workflow_events(fund,owner,fingerprint,payload,created_at) VALUES(?,?,?,?,?)",
                                (fund, owner, f"macro_monitor:{rule['id']}:{key}", json.dumps(event), now.isoformat()))
                if cur.rowcount:
                    c.execute("UPDATE macro_monitor_rules SET last_fired_at=?, last_key=? WHERE fund=? AND owner=? AND id=?",
                              (now.isoformat(), key, fund, owner, rule["id"]))
                    rule["last_fired_at"], rule["last_key"] = now.isoformat(), key
                    fired.append({"rule": rule["id"], "key": key, "category": rule["category"], "summary": statement})
                else:
                    suppressed.append({"rule": rule["id"], "key": key, "reason": "duplicate"})
    return {"fired": fired, "suppressed": suppressed, "evaluated_at": now.isoformat(),
            "delivery": "in-app inbox only (workflow events); no external messages are sent by these rules"}


# ── Scenarios ────────────────────────────────────────────────────────────────
# Shocks the What-if factor engine can price, with the unit it expects.
SUPPORTED = {
    "curve_parallel": ("rates_bp", "bp", "parallel 10Y Treasury yield change"),
    "usd": ("usd_pct", "pct", "US dollar index move"),
    "commodities": ("commodities_pct", "pct", "broad commodities (DBC) move"),
    "equity": ("equity_pct", "pct", "S&P 500 move"),
    "credit": ("credit_bp", "bp", "HY spread change"),
    "vix": ("vix_pts", "points", "VIX change"),
}
UNSUPPORTED = {
    "policy_rate": ("bp", "No estimated pass-through from the policy rate to the factor model's rates factor. Supply an "
                          "explicit assumed 10Y move (user assumption) to run it."),
    "curve_twist": ("bp", "The factor model has a single rates factor (parallel); slope changes are not priced."),
    "inflation_surprise": ("pp", "No exposure model maps an inflation surprise to holdings."),
    "growth_surprise": ("pp", "No exposure model maps a growth surprise to holdings."),
    "fx_pair": ("pct", "Only the broad USD factor is modelled; single-currency moves are not."),
}


def scenario_validate(body: Dict[str, Any]) -> Dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if not 3 <= len(name) <= 120:
        raise ValueError("Scenario name must be 3–120 characters")
    horizon = str(body.get("horizon") or "").strip()
    if not horizon:
        raise ValueError("State the scenario horizon (e.g. 'instantaneous', '3 months')")
    from datetime import date
    try:
        baseline = date.fromisoformat(str(body.get("baseline_date")))
    except ValueError:
        raise ValueError("baseline_date must be YYYY-MM-DD")
    assumptions = str(body.get("transmission_assumptions") or "").strip()
    if len(assumptions) < 10:
        raise ValueError("Describe the transmission assumptions (at least 10 characters)")
    shocks = body.get("shocks") or []
    if not 1 <= len(shocks) <= 12:
        raise ValueError("Provide 1–12 shocks")
    clean = []
    for s in shocks:
        kind, mag = s.get("kind"), finite(s.get("magnitude"))
        if kind not in SUPPORTED and kind not in UNSUPPORTED:
            raise ValueError(f"Unknown shock kind {kind!r}")
        if mag is None:
            raise ValueError(f"Shock {kind} needs a finite magnitude")
        units = SUPPORTED[kind][1] if kind in SUPPORTED else UNSUPPORTED[kind][0]
        if s.get("units") and s["units"] != units:
            raise ValueError(f"Shock {kind} is expressed in {units}, not {s['units']}")
        entry = {"kind": kind, "magnitude": mag, "units": units}
        if kind == "policy_rate" and finite(s.get("assumed_10y_passthrough_bp")) is not None:
            entry["assumed_10y_passthrough_bp"] = finite(s["assumed_10y_passthrough_bp"])
        clean.append(entry)
    return {"name": name, "label": "HYPOTHETICAL", "horizon": horizon, "baseline_date": baseline.isoformat(),
            "transmission_assumptions": assumptions, "shocks": clean, "notes": str(body.get("notes") or "")[:2000]}


def scenario_save(fund: str, owner: str, body: Dict[str, Any], expected_version: int = 0) -> Dict[str, Any]:
    payload = scenario_validate(body)
    sid = body.get("id") or "msc:" + uuid.uuid4().hex[:12]
    stamp = _now()
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        prior = c.execute("SELECT * FROM macro_scenarios WHERE fund=? AND owner=? AND id=?", (fund, owner, sid)).fetchone()
        if (prior["version"] if prior else 0) != expected_version:
            from api.workflows.store import Conflict
            raise Conflict("Scenario changed elsewhere; reload before saving")
        if not prior and c.execute("SELECT COUNT(*) FROM macro_scenarios WHERE fund=? AND owner=?", (fund, owner)).fetchone()[0] >= 200:
            raise ValueError("Scenario limit is 200 per account/fund")
        payload = {**payload, "id": sid}
        c.execute("INSERT OR REPLACE INTO macro_scenarios VALUES(?,?,?,?,?,?,?)",
                  (fund, owner, sid, expected_version + 1, json.dumps(payload), prior["created_at"] if prior else stamp, stamp))
    return {**payload, "version": expected_version + 1, "updated_at": stamp}


def scenarios(fund: str, owner: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM macro_scenarios WHERE fund=? AND owner=? ORDER BY updated_at DESC", (fund, owner)).fetchall()
    return [{**json.loads(r["payload"]), "version": r["version"], "updated_at": r["updated_at"]} for r in rows]


def scenario_get(fund: str, owner: str, sid: str) -> Dict[str, Any]:
    with connect() as c:
        r = c.execute("SELECT * FROM macro_scenarios WHERE fund=? AND owner=? AND id=?", (fund, owner, sid)).fetchone()
    if not r:
        raise ValueError("Scenario not found in this account/fund")
    return {**json.loads(r["payload"]), "version": r["version"], "updated_at": r["updated_at"]}


def scenario_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Split a scenario into engine sliders (model estimates), user assumptions and unsupported shocks."""
    sliders: Dict[str, float] = {}
    assumptions, unsupported = [], []
    for s in payload["shocks"]:
        kind = s["kind"]
        if kind in SUPPORTED:
            key, units = SUPPORTED[kind][0], SUPPORTED[kind][1]
            # The engine takes % moves as fractions (−0.10 = −10%) and bp / points as stated.
            sliders[key] = sliders.get(key, 0.0) + (s["magnitude"] / 100.0 if units == "pct" else s["magnitude"])
        elif kind == "policy_rate" and "assumed_10y_passthrough_bp" in s:
            sliders["rates_bp"] = sliders.get("rates_bp", 0.0) + s["assumed_10y_passthrough_bp"]
            assumptions.append({"shock": "policy_rate", "statement": f"User assumption: a {s['magnitude']:+g} bp policy-rate "
                                f"change moves the 10Y yield by {s['assumed_10y_passthrough_bp']:+g} bp. Not estimated."})
        else:
            unsupported.append({"shock": kind, "magnitude": s["magnitude"], "units": s["units"], "reason": UNSUPPORTED[kind][1]})
    return {"sliders": sliders, "user_assumptions": assumptions, "unsupported": unsupported}


async def scenario_run(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Price the supported part through the What-if engine. Read-only: no settings, positions or orders change."""
    from api import what_if
    plan = scenario_plan(payload)
    result, not_estimated = None, []
    if plan["sliders"]:
        for k, v in plan["sliders"].items():
            lo, hi = what_if.LIMITS[k]
            if not lo <= v <= hi:      # the engine would clamp silently; refuse instead
                raise ValueError(f"{k}={v:g} is outside the engine's supported range [{lo:g}, {hi:g}]")
        result = await what_if.run(plan["sliders"])
        not_estimated = sorted({t for m in ((result or {}).get("models") or []) for k in ("tactical", "strategic")
                                for t in ((m.get(k) or {}).get("not_estimated") or [])})
    return {"scenario": payload, "label": "HYPOTHETICAL — not a forecast",
            "user_assumptions": plan["user_assumptions"], "unsupported_shocks": plan["unsupported"],
            "model_estimate": result,
            "method": "Linear factor model (api/what_if.py): historical daily-regression betas × factor shocks. "
                      "Associations estimated from historical returns, not causal effects.",
            "data_window": "Factor loadings estimated over ~10 years of daily returns (see What-if engine).",
            "unsupported_exposures": {"instruments_without_loadings": not_estimated,
                                      "book": None if result is None else (result.get("book") or {}).get("reason")},
            "isolation": "Runs read-only; production model settings, positions and orders are not touched."}


# ── Research hand-off ────────────────────────────────────────────────────────
def handoff(fund: str, owner: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Attach the current evidence-backed Macro view (or a saved scenario) to a research note record."""
    from api.workflows import store
    title = str(body.get("title") or "").strip()
    if not 5 <= len(title) <= 200:
        raise ValueError("Title must be 5–200 characters")
    note = str(body.get("note") or "").strip()[:5000]
    kind = body.get("source")
    if kind == "scenario":
        attached = {"scenario": scenario_get(fund, owner, str(body.get("scenario_id")))}
    elif kind == "overview":
        view = overview(str(body.get("compare") or "previous"))
        if not view.get("available"):
            raise ValueError("No snapshot is available to attach yet")
        attached = {"snapshot": view["current"], "comparison_base": view.get("base"),
                    "items": view.get("items", []), "gaps": view.get("gaps", []),
                    "model_cards": {k: {"name": v["name"], "output_type": v["output_type"]} for k, v in MODEL_CARDS.items()}}
    else:
        raise ValueError("source must be 'overview' or 'scenario'")
    rid = "macro-handoff:" + uuid.uuid4().hex[:12]
    payload = {"kind": "macro_handoff", "title": title, "note": note, "attached": attached,
               "trade_idea_ref": (str(body["trade_idea_id"])[:128] if body.get("trade_idea_id") else None),
               "execution": "none — research record only; no order is created or routed"}
    return store.put(fund, owner, rid, "thesis", payload, 0)


# ── Scheduled monitoring ─────────────────────────────────────────────────────
# Each account/fund has one schedule. The APScheduler job (api/main.py) calls tick() every few minutes; tick claims a
# due schedule with a conditional UPDATE (only one runner wins, also across restarts), advances next_run_at BEFORE
# evaluating, records every run, and counts runs missed while the server was down without replaying them. Reading
# the overview never evaluates rules.
STALE_INPUT_HOURS = 6
MIN_INTERVAL, MAX_INTERVAL = 5, 24 * 60


def schedule_set(fund: str, owner: str, enabled: bool, interval_minutes: int, now: Optional[datetime] = None) -> Dict[str, Any]:
    if not MIN_INTERVAL <= int(interval_minutes) <= MAX_INTERVAL:
        raise ValueError(f"Interval must be {MIN_INTERVAL}–{MAX_INTERVAL} minutes")
    now = now or datetime.now(timezone.utc)
    with connect() as c:
        prior = c.execute("SELECT * FROM macro_monitor_schedule WHERE fund=? AND owner=?", (fund, owner)).fetchone()
        nxt = now.isoformat() if enabled and (not prior or not prior["enabled"]) else (prior["next_run_at"] if prior else None)
        c.execute("INSERT INTO macro_monitor_schedule(fund,owner,enabled,interval_minutes,next_run_at,updated_at) VALUES(?,?,?,?,?,?) "
                  "ON CONFLICT(fund,owner) DO UPDATE SET enabled=excluded.enabled, interval_minutes=excluded.interval_minutes, "
                  "next_run_at=excluded.next_run_at, updated_at=excluded.updated_at",
                  (fund, owner, int(bool(enabled)), int(interval_minutes), nxt, now.isoformat()))
    return schedule_get(fund, owner, now)


def schedule_get(fund: str, owner: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    with connect() as c:
        r = c.execute("SELECT * FROM macro_monitor_schedule WHERE fund=? AND owner=?", (fund, owner)).fetchone()
        runs = [dict(x) for x in c.execute("SELECT * FROM macro_monitor_runs WHERE fund=? AND owner=? ORDER BY id DESC LIMIT 20",
                                            (fund, owner))]
    if not r:
        return {"configured": False, "enabled": False, "state": "not_configured", "runs": runs,
                "note": "Monitoring is off until enabled. Rules are evaluated only by the schedule or 'Check now'."}
    sched = dict(r)
    late = (sched["enabled"] and sched["next_run_at"] and
            now > datetime.fromisoformat(sched["next_run_at"]) + timedelta(minutes=max(10, sched["interval_minutes"])))
    state = ("paused" if not sched["enabled"] else "failing" if sched["last_status"] == "failed"
             else "overdue" if late else "stale_input" if sched["last_status"] == "stale_input"
             else "no_snapshot" if sched["last_status"] == "no_snapshot" else "scheduled")
    return {**sched, "configured": True, "enabled": bool(sched["enabled"]), "state": state, "runs": runs,
            "note": "Runs on the server scheduler while the API is running; runs missed while it was down are counted, not replayed."}


def run_once(fund: str, owner: str, now: Optional[datetime] = None, origin: str = "manual", due_at: Optional[str] = None,
             missed: int = 0, view: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Evaluate one account/fund's rules once and record the run (and the schedule's last run / success)."""
    now = now or datetime.now(timezone.utc)
    with connect() as c:
        rid = c.execute("INSERT INTO macro_monitor_runs(fund,owner,origin,due_at,started_at,status,missed) VALUES(?,?,?,?,?,?,?)",
                        (fund, owner, origin, due_at, now.isoformat(), "running", missed)).lastrowid
    status, detail, fired, suppressed, snap = "ok", None, 0, 0, None
    try:
        view = view if view is not None else overview("previous")
        cur = view.get("current") or {}
        snap = cur.get("id")
        if not view.get("available"):
            status, detail = "no_snapshot", view.get("reason")
        else:
            seen = datetime.fromisoformat(cur["last_seen_at"])
            stale = now - seen > timedelta(hours=STALE_INPUT_HOURS)
            # Stale inputs: data-quality rules still run; economic rules are not evaluated against stale data.
            res = evaluate(fund, owner, view, now, categories={"data_quality"} if stale else None)
            fired, suppressed = len(res["fired"]), len(res["suppressed"])
            if stale:
                status = "stale_input"
                detail = f"Latest snapshot last confirmed {cur['last_seen_at']} (> {STALE_INPUT_HOURS} h old); economic rules skipped."
                with connect() as c:
                    c.execute("INSERT OR IGNORE INTO workflow_events(fund,owner,fingerprint,payload,created_at) VALUES(?,?,?,?,?)",
                              (fund, owner, f"macro_monitor:stale_input:{snap}",
                               json.dumps({"kind": "macro_monitor", "category": "data_quality", "rule_kind": "stale_input",
                                           "summary": detail, "symbol": "", "evidence": {"snapshot": snap}}), now.isoformat()))
    except Exception as e:                                  # noqa: BLE001 — recorded as a failed run
        status, detail = "failed", str(e)[:300]
    with connect() as c:
        c.execute("UPDATE macro_monitor_runs SET finished_at=?, status=?, fired=?, suppressed=?, snapshot_id=?, detail=? WHERE id=?",
                  (datetime.now(timezone.utc).isoformat(), status, fired, suppressed, snap, detail, rid))
        ok = status in ("ok", "stale_input", "no_snapshot")
        c.execute("UPDATE macro_monitor_schedule SET last_run_at=?, last_status=?, last_error=?, "
                  "last_success_at=CASE WHEN ? THEN ? ELSE last_success_at END, "
                  "consecutive_failures=CASE WHEN ? THEN 0 ELSE consecutive_failures+1 END, missed_runs=missed_runs+? "
                  "WHERE fund=? AND owner=?",
                  (now.isoformat(), status, None if ok else detail, ok, now.isoformat(), ok, missed, fund, owner))
    return {"run_id": rid, "status": status, "fired": fired, "suppressed": suppressed, "missed": missed, "detail": detail}


def tick(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Run every due, enabled schedule once. Safe to call concurrently and after a restart."""
    now = now or datetime.now(timezone.utc)
    with connect() as c:
        due = [dict(r) for r in c.execute("SELECT * FROM macro_monitor_schedule WHERE enabled=1 AND next_run_at IS NOT NULL "
                                           "AND next_run_at<=?", (now.isoformat(),))]
    out = []
    for d in due:
        interval = timedelta(minutes=d["interval_minutes"])
        last_due = datetime.fromisoformat(d["next_run_at"])
        missed = max(0, int((now - last_due) / interval))      # whole intervals that passed with no run
        with connect() as c:
            claimed = c.execute("UPDATE macro_monitor_schedule SET next_run_at=? WHERE fund=? AND owner=? AND enabled=1 "
                                "AND next_run_at=?", ((now + interval).isoformat(), d["fund"], d["owner"], d["next_run_at"])).rowcount
        if not claimed:                                         # another runner took it
            continue
        out.append({"fund": d["fund"], "owner": d["owner"],
                    **run_once(d["fund"], d["owner"], now, "schedule", d["next_run_at"], missed)})
    return out


# ── Macro → Trading draft idea ───────────────────────────────────────────────
# Creates a PROPOSED idea in the existing trade-idea workflow (api/portfolio_store.py) of the current fund. Review and
# approval stay in that workflow (risk role, four-eyes). The draft carries no side, quantity or size, so it is not an
# order and cannot be executed from here; size and conviction are left visibly unresolved.
import re as _re

_SYMBOL = _re.compile(r"^[A-Z0-9][A-Z0-9.^=_-]{0,31}$")


def _handoff_table(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS macro_trade_handoffs (fund TEXT NOT NULL, owner TEXT NOT NULL, handoff_key TEXT NOT NULL, "
              "idea_id INTEGER, record_id TEXT, payload TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(fund, owner, handoff_key))")


def trading_draft(fund: str, owner: str, body: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    from api import portfolio_store
    from api.oms.instruments import identify
    from api.workflows import store
    now = now or datetime.now(timezone.utc)
    key = str(body.get("handoff_key") or "").strip()
    if not _re.fullmatch(r"[A-Za-z0-9_-]{8,64}", key):
        raise ValueError("handoff_key (8–64 letters, digits, - or _) is required so a repeated click cannot create a second draft")
    # Reserve the key atomically BEFORE creating anything: concurrent duplicate requests (a double click) cannot both
    # pass a check-then-insert. The reservation is removed if creation fails, so the user can retry.
    with connect() as c:
        _handoff_table(c)
        won = c.execute("INSERT OR IGNORE INTO macro_trade_handoffs(fund,owner,handoff_key,idea_id,record_id,payload,created_at) "
                        "VALUES(?,?,?,NULL,NULL,'{}',?)", (fund, owner, key, now.isoformat())).rowcount
        prior = None if won else c.execute("SELECT * FROM macro_trade_handoffs WHERE fund=? AND owner=? AND handoff_key=?",
                                            (fund, owner, key)).fetchone()
    if prior is not None:
        if prior["idea_id"] is None:
            from api.workflows.store import Conflict
            raise Conflict("This hand-off is already being created; reload to see the draft")
        return {**json.loads(prior["payload"]), "idea_id": prior["idea_id"], "record_id": prior["record_id"], "duplicate_request": True}
    try:
        return _create_draft(fund, owner, key, body, now)
    except BaseException:
        with connect() as c:
            c.execute("DELETE FROM macro_trade_handoffs WHERE fund=? AND owner=? AND handoff_key=? AND idea_id IS NULL", (fund, owner, key))
        raise


def _create_draft(fund: str, owner: str, key: str, body: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    from api import portfolio_store
    from api.oms.instruments import identify
    from api.workflows import store
    symbol = str(body.get("symbol") or "").strip().upper()
    if not _SYMBOL.fullmatch(symbol):
        raise ValueError("Choose an instrument explicitly (a listed ticker); Macro does not map views to instruments")
    identity = identify(symbol)
    if identity.get("asset_class") in (None, "", "unknown"):
        raise ValueError(f"'{symbol}' is not a recognised instrument; no mapping was invented")
    # Offline verification: only names in the instrument registry carry a name; anything else is a ticker-convention
    # identity and stays visibly UNVERIFIED (to be confirmed in review), never presented as confirmed.
    try:
        from api.quant.instruments import meta
        registry_name = (meta([symbol]).get(symbol) or {}).get("name")
    except Exception:                                     # noqa: BLE001
        registry_name = None
    identity = {**identity, "registry_name": registry_name, "identity_verified": bool(registry_name or identity.get("broker_contract_id"))}
    direction = str(body.get("direction") or "").upper()
    if direction not in ("LONG", "SHORT"):
        raise ValueError("Direction must be chosen explicitly (LONG or SHORT)")
    thesis = str(body.get("thesis") or "").strip()
    invalidation = str(body.get("invalidation") or "").strip()
    if len(thesis) < 10 or len(invalidation) < 10:
        raise ValueError("Thesis and invalidation conditions are required (at least 10 characters each)")
    source = body.get("source")
    if source == "scenario":
        sc = scenario_get(fund, owner, str(body.get("scenario_id")))
        evidence = {"scenario": {"id": sc["id"], "version": sc["version"], "updated_at": sc["updated_at"], "label": sc["label"],
                                 "horizon": sc["horizon"], "baseline_date": sc["baseline_date"], "shocks": sc["shocks"],
                                 "transmission_assumptions": sc["transmission_assumptions"]}}
        stale = False
    elif source == "overview":
        view = overview(str(body.get("compare") or "previous"))
        if not view.get("available"):
            raise ValueError("No Macro snapshot exists to attach as evidence")
        cur = view["current"]
        age = now - datetime.fromisoformat(cur["last_seen_at"])
        stale = age > timedelta(hours=STALE_INPUT_HOURS)
        if stale and not body.get("acknowledge_stale"):
            raise ValueError(f"Macro evidence is stale (snapshot #{cur['id']} last confirmed {cur['last_seen_at']}); "
                             "refresh it or acknowledge the staleness explicitly")
        evidence = {"snapshot": {"id": cur["id"], "captured_at": cur["captured_at"], "last_seen_at": cur["last_seen_at"],
                                 "model_version": cur["model_version"], "server_status": cur["server_status"]},
                    "comparison_base": view.get("base"),
                    "items": [{k: i.get(k) for k in ("type", "statement", "series_id", "output", "observation_period")} for i in view.get("items", [])][:30],
                    "model_cards": {k: {"name": v["name"], "output_type": v["output_type"]} for k, v in MODEL_CARDS.items()}}
    else:
        raise ValueError("source must be 'overview' or 'scenario'")
    unresolved = ["position size", "conviction", "entry/exit levels",
                  "execution instrument contract (broker id)" if not identity.get("broker_contract_id") else None,
                  "instrument identity verification" if not identity["identity_verified"] else None]
    unresolved = [u for u in unresolved if u]
    rationale = (f"Macro hand-off {key} ({source}). Invalidation: {invalidation}. "
                 f"Evidence: {json.dumps({k: (v.get('id') if isinstance(v, dict) else None) for k, v in evidence.items() if isinstance(v, dict)})}. "
                 f"Unresolved (set during review): {', '.join(unresolved)}. Draft only — no order, no size.")
    idea = portfolio_store.add_trade_idea({"symbol": symbol, "direction": direction, "thesis": thesis, "conviction": "UNRESOLVED",
                                           "rationale": rationale, "suggested_size": None, "book": "Macro"}, owner)
    payload = {"kind": "macro_trade_handoff", "handoff_key": key, "fund": fund, "created_by": owner, "created_at": now.isoformat(),
               "source": source, "evidence": evidence, "evidence_stale_acknowledged": bool(stale),
               "instrument": identity, "direction": direction, "thesis": thesis, "invalidation": invalidation,
               "unresolved": unresolved, "idea_id": idea["id"], "idea_state": idea["state"],
               "linked_existing_idea": bool(idea.get("duplicate")),
               "execution": "none — Proposed idea in the existing review/approval workflow; no order, size or broker routing"}
    rec = store.put(fund, owner, "macro-trade-handoff:" + key, "thesis", payload, 0)
    with connect() as c:
        c.execute("UPDATE macro_trade_handoffs SET idea_id=?, record_id=?, payload=? WHERE fund=? AND owner=? AND handoff_key=?",
                  (idea["id"], rec["id"], json.dumps(payload), fund, owner, key))
    return {**payload, "record_id": rec["id"], "duplicate_request": False}
