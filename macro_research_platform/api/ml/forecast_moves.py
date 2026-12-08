"""What moved each forecast, and how sure the served model is — for the served champion logistic of every ML task.

The served model on every task is the champion: a regularised logistic regression on the task's few core inputs,
then the engine's walk-forward Platt map. Both steps are linear in the logit, so a change in the forecast between two
months splits exactly into one additive piece per input:

    Δ logit(P) = b_platt · Σ_i  β_i · Δx_i / sd_i

Pieces are reported on the logit scale (exact) and in probability points (scaled so they sum to the change in P).
The model is held fixed at today's fit, so this is the effect of the inputs moving. When the engine logged the
champion's forecast for the earlier month, the difference between that published number and today's model on the
earlier inputs is reported as the refit effect (new data and a new fit), so the two parts add up to the published
change.

Band: the champion's estimation uncertainty for this month, by the delta method with a Newey–West (HAC, Bartlett,
lag = horizon − 1) sandwich covariance because monthly outcomes overlap; mapped through the Platt map. It is the
uncertainty of the fitted relationship, not the probability of being wrong about the outcome, and excludes
model-choice uncertainty.

The champion is rebuilt from the engine's own dataset exactly as `engine.compute` fits it; `reproduces_served`
confirms the rebuilt probability equals the published one before anything is shown. Read-only; memoised per
published backtest.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import numpy as np

LAGS = (1, 3, 6, 12)
MOVES_VERSION = 1                # bump when the payload changes; disk entries of other versions are ignored
Z90 = 1.6448536
TTL_S = 6 * 3600
_MEMO: Dict[str, Any] = {}


# ── pure pieces ──────────────────────────────────────────────────────────────
def contributions(beta: np.ndarray, sd: np.ndarray, x0: np.ndarray, x1: np.ndarray, platt_b: float,
                  p0: float, p1: float) -> Dict[str, Any]:
    """Exact logit-scale pieces of the move from x0 to x1, and the same pieces in probability points."""
    logit_pieces = platt_b * beta * (np.asarray(x1, float) - np.asarray(x0, float)) / sd
    total = float(logit_pieces.sum())
    dp = p1 - p0
    pp = logit_pieces * (dp / total) if abs(total) > 1e-12 else np.zeros_like(logit_pieces)
    return {"logit": logit_pieces, "pp": pp, "logit_total": total, "dp": dp}


def hac_cov(X: np.ndarray, y: np.ndarray, p: np.ndarray, penalty: np.ndarray, lag: int) -> np.ndarray:
    """Sandwich covariance of penalised-logistic coefficients: H⁻¹ S H⁻¹, S the Bartlett long-run covariance of the
    scores x_t (y_t − p_t). X includes the intercept column."""
    w = p * (1 - p)
    H = (X * w[:, None]).T @ X + np.diag(penalty)
    g = X * (y - p)[:, None]
    S = g.T @ g
    n = len(y)
    for k in range(1, min(lag, n - 1) + 1):
        G = g[k:].T @ g[:-k]
        S += (1 - k / (lag + 1)) * (G + G.T)
    Hi = np.linalg.inv(H)
    return Hi @ S @ Hi


def _sig(z):
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def _platt(coef: Optional[List[float]], z_raw: float) -> float:
    """Platt map applied to a raw logit (identity when uncalibrated)."""
    if coef is None:
        return float(_sig(z_raw))
    return float(_sig(coef[0] + coef[1] * np.clip(z_raw, np.log(1e-4 / (1 - 1e-4)), np.log((1 - 1e-4) / 1e-4))))


# ── rebuild the served champion ─────────────────────────────────────────────
def _champion(name: str, data=None) -> Optional[Dict[str, Any]]:
    from api.handlers.macro_inputs import _disk_load
    from api.ml import engine as E, features as F, panel as PN
    from api.ml.forecast_diagnostics import horizon_of
    from api.ml.tasks import TASKS
    from api.models_ml import recession_ensemble as R
    task = TASKS.get(name)
    d = E.cached(name)
    if not task or not d or not d.get("available", True):
        return None
    feats, panel, text = data or (F.load(), PN.load(), F.load_text())
    ds = E.dataset(task, feats, panel, text)
    if ds["missing"]:
        return None
    rows = ds["rows"]
    lab = [r for r in rows if r["y"] is not None]
    C = np.array([r["c"] for r in lab], float)
    y = np.array([r["y"] for r in lab], float)
    m = E.Model("champion", task.known_after).fit(C, np.array([r["p"] for r in lab], float), y).m   # engine.Logit
    beta, b0 = m.m.coef_[0].astype(float), float(m.m.intercept_[0])
    h = ((_disk_load(f"ri_{d.get('backtest_key')}") or {}).get("data") or {}).get("history") or {}
    platt = R.learned_platt(h["raw"]["champion"], h["y"]) if h.get("raw", {}).get("champion") else None
    Z = (C - m.mu) / m.sd
    X = np.column_stack([np.ones(len(y)), Z])
    p_fit = _sig(X @ np.r_[b0, beta])
    cov = hac_cov(X, y, p_fit, np.r_[0.0, np.ones(len(beta))], max(0, horizon_of(name, task.known_after) - 1))
    return {"task": task, "result": d, "rows": rows, "beta": beta, "b0": b0, "mu": m.mu, "sd": m.sd, "platt": platt,
            "cov": cov, "labels": {f["key"]: f["label"] for f in d.get("features") or []},
            "units": {f["key"]: f.get("unit") for f in d.get("features") or []}}


def _prob(ch: Dict[str, Any], c: List[float]) -> float:
    z = ch["b0"] + float(((np.asarray(c, float) - ch["mu"]) / ch["sd"]) @ ch["beta"])
    return _platt(ch["platt"], z)


def _band(ch: Dict[str, Any], c: List[float]) -> List[float]:
    x = np.r_[1.0, (np.asarray(c, float) - ch["mu"]) / ch["sd"]]
    z = ch["b0"] + float(x[1:] @ ch["beta"])
    se = float(np.sqrt(max(x @ ch["cov"] @ x, 0.0)))
    # sorted: a negative Platt slope (a task with no skill) reverses the map
    return sorted([_platt(ch["platt"], z - Z90 * se), _platt(ch["platt"], z + Z90 * se)])


def _months_between(a: str, b: str) -> int:
    ya, ma = map(int, a.split("-"))
    yb, mb = map(int, b.split("-"))
    return (yb - ya) * 12 + (mb - ma)


def _shift(m: str, k: int) -> str:
    y, mo = map(int, m.split("-"))
    t = y * 12 + mo - 1 + k
    return f"{t // 12}-{t % 12 + 1:02d}"


def _logged(task: str, month: str) -> Optional[float]:
    """The champion forecast the engine logged for that forecast month, if any (append-only audit table)."""
    from api.ml import engine as E
    try:
        E._init()
        with E._conn() as c:
            r = c.execute("SELECT probability FROM ml_forecasts WHERE task=? AND model='champion' AND month=? "
                          "ORDER BY logged_at LIMIT 1", (task, month)).fetchone()
        return float(r[0]) if r and r[0] is not None else None
    except Exception:                                                # noqa: BLE001 — the log is optional here
        return None


# ── public ───────────────────────────────────────────────────────────────────
def task_moves(name: str, data=None) -> Optional[Dict[str, Any]]:
    from api.handlers.macro_inputs import _disk_load, _disk_save
    from api.ml import engine as E
    key = (E.cached(name) or {}).get("backtest_key")
    hit = _MEMO.get(name)
    if hit and hit["key"] == key and time.time() - hit["at"] < TTL_S:
        return hit["value"]
    disk = _disk_load(f"ml_moves_{name}") or {}
    if key and disk.get("key") == key and disk.get("version") == MOVES_VERSION:
        _MEMO[name] = {"key": key, "at": time.time(), "value": disk["value"]}
        return disk["value"]
    ch = _champion(name, data)
    if not ch:
        return None
    rows, d = ch["rows"], ch["result"]
    now = rows[-1]
    p_now = _prob(ch, now["c"])
    served = float(d["models"]["champion"]["probability"])
    gap = _months_between(d.get("as_of_inputs") or now["month"], d.get("month") or now["month"])
    by_month = {r["month"]: r for r in rows}
    keys = ch["task"].features
    comparisons = {}
    months = sorted(by_month)
    for lag in LAGS:
        # the nearest month with complete inputs at or before the target (inputs can have holes, e.g. the missing
        # October 2025 CPI release left Oct 2025 – Jan 2026 without a complete row)
        target = _shift(now["month"], -lag)
        earlier = [m for m in months if m <= target]
        if not earlier:
            continue
        prev = by_month[earlier[-1]]
        p_prev = _prob(ch, prev["c"])
        parts = contributions(ch["beta"], ch["sd"], prev["c"], now["c"], ch["platt"][1] if ch["platt"] else 1.0, p_prev, p_now)
        drivers = sorted(({"key": k, "label": ch["labels"].get(k, k), "unit": ch["units"].get(k),
                           "before": round(float(prev["c"][i]), 4), "after": round(float(now["c"][i]), 4),
                           "logit": round(float(parts["logit"][i]), 4), "pp": round(float(parts["pp"][i]) * 100, 2)}
                          for i, k in enumerate(keys)), key=lambda r: -abs(r["logit"]))
        exact = prev["month"] == target
        logged = _logged(name, _shift(d.get("month") or now["month"], -lag)) if lag == 1 and exact else None
        comparisons[str(lag)] = {
            "from_inputs": prev["month"], "to_inputs": now["month"], "requested_from": target,
            "from_forecast_month": _shift(prev["month"], gap), "to_forecast_month": _shift(now["month"], gap),
            "p_before": round(p_prev, 4), "p_after": round(p_now, 4), "change_pp": round((p_now - p_prev) * 100, 2),
            "drivers": drivers,
            "published_before": logged,
            "refit_effect_pp": round((p_prev - logged) * 100, 2) if logged is not None else None}
    band = _band(ch, now["c"])
    value = {"task": name, "title": d.get("title"), "served_model": d.get("signal", {}).get("model"),
             "probability": round(p_now, 4), "served_probability": served,
             "reproduces_served": abs(p_now - served) < 5e-4,
             "band_90": [round(b, 4) for b in band], "inputs_month": now["month"], "forecast_month": d.get("month"),
             "comparisons": comparisons, "basis": "Served champion logistic rebuilt from the engine's dataset; "
             "pieces are exact in the logit and scaled to probability points. Band: delta method with a Newey–West "
             "sandwich (overlapping outcomes) — estimation uncertainty only."}
    _MEMO[name] = {"key": key, "at": time.time(), "value": value}
    if key:
        _disk_save(f"ml_moves_{name}", {"key": key, "version": MOVES_VERSION, "value": value})
    return value


def summary(lag: int = 1) -> Dict[str, Any]:
    from api.ml.tasks import TASKS
    rows = []
    data = None
    for name in TASKS:
        try:
            if data is None and _MEMO.get(name) is None:
                from api.ml import features as F, panel as PN
                data = (F.load(), PN.load(), F.load_text())          # load the shared inputs once for every task
            t = task_moves(name, data)
        except Exception as e:                                       # noqa: BLE001 — one task must not hide the rest
            rows.append({"task": name, "error": type(e).__name__})
            continue
        if not t:
            continue
        c = t["comparisons"].get(str(lag))
        top = c["drivers"][0] if c and c["drivers"] else None
        rows.append({"task": name, "title": t["title"], "probability": t["probability"], "band_90": t["band_90"],
                     "reproduces_served": t["reproduces_served"], "change_pp": c["change_pp"] if c else None,
                     "from": c["from_inputs"] if c else None, "to": c["to_inputs"] if c else None,
                     "top_driver": top})
    rows.sort(key=lambda r: -abs(r.get("change_pp") or 0))
    return {"lag": lag, "tasks": rows}
