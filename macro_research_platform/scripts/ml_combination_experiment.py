"""Forecast-combination experiment on the engine's stored walk-forward predictions (docs/neural_network_upgrade_2026-12.md,
Stage D).

    .venv/bin/python macro_research_platform/scripts/ml_combination_experiment.py

Reads each task's published walk-forward record (every model's raw out-of-sample probability by month — the exact
predictions the engine scores; nothing is refitted), drops months whose outcomes are campaign-restricted
(`campaigns.mask_months`, as engine.history() does), recalibrates each model with the engine's own walk-forward Platt
map, then compares combination rules. Every rule only uses months whose outcome was known before the forecast's
yearly cutoff (`engine.cutoff`), refitting once per year like the engine:

  average          equal-weight mean of calibrated models (the engine's current "average")
  average_recal    the same, then Platt-recalibrated (a linear pool is under-confident: Ranjan & Gneiting, 2010)
  logit_recal      mean of calibrated logits, then Platt (a geometric pool)
  median           median of calibrated models
  inv_brier        weights ∝ 1 / trailing Brier over the last 120 known months (Bates & Granger, 1969), then Platt
  top3             mean of the three models with the lowest trailing Brier, then Platt
  stack            L2-penalised logistic regression on the models' calibrated logits, fitted on known months
  top5             equal-weight mean of the five models with the lowest trailing Brier
  screened         equal-weight mean of the models whose trailing Brier beats the trailing base rate (all if none)
  mcs              equal-weight mean of the models in the 90% Model Confidence Set on the trailing 120 known months
                   (Hansen, Lunde & Nason 2011; api/ml/forecast_diagnostics.py), re-chosen each year

Scores: Brier skill against the engine's base rate, AUC, by era, and the year-block bootstrap probability that the
rule is no better than `average` (`engine._block_p`). Research evidence only.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WINDOW = 120
ERAS = {"1985–1999": ("1985", "1999"), "2000–2012": ("2000", "2012"), "2013–now": ("2013", "2100")}


def logit(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def stack_fit(Z, y, lam=5.0):
    """L2 logistic regression (intercept unpenalised) by Newton steps; Z: (n, k) logits."""
    X = np.column_stack([np.ones(len(Z)), Z])
    b = np.zeros(X.shape[1])
    b[1:] = 1.0 / Z.shape[1]                                     # start at the logit average
    pen = np.full(X.shape[1], lam)
    pen[0] = 0.0
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(X @ b, -35, 35)))
        grad = X.T @ (y - p) - pen * (b - np.r_[0, np.full(Z.shape[1], 1.0 / Z.shape[1])])
        hess = -(X * (p * (1 - p))[:, None]).T @ X - np.diag(pen + 1e-6)
        step = np.linalg.solve(hess, grad)
        b -= step
        if np.max(np.abs(step)) < 1e-6:
            break
    return b


def combine(cal: dict, y: np.ndarray, tm: list, known_after: int) -> dict:
    from api.ml.engine import cutoff, _platt_series
    from api.models_ml import recession_ensemble as R
    names = sorted(cal)
    M = np.column_stack([cal[k] for k in names])                 # (n, models)
    n = len(tm)
    out = {"average": M.mean(1), "median": np.median(M, 1)}
    pre = {"average_recal": M.mean(1), "logit_recal": 1 / (1 + np.exp(-logit(M).mean(1)))}
    inv, top3, stack = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    top5, screened, mcs = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    from api.ml.forecast_diagnostics import model_confidence_set
    by_year = {}
    for i, m in enumerate(tm):
        yr = int(m[:4])
        if yr not in by_year:
            cut = cutoff(yr, known_after)
            known = [j for j in range(i) if tm[j] < cut]
            recent = known[-WINDOW:]
            if len(recent) >= 60:
                brier = ((M[recent] - y[recent, None]) ** 2).mean(0)
                w = 1 / np.maximum(brier, 1e-6)
                best = np.argsort(brier)[:3]
                best5 = np.argsort(brier)[:5]
                base_brier = float(np.mean((np.mean(y[known]) - y[recent]) ** 2))
                good = np.where(brier < base_brier)[0]
                good = good if len(good) else np.arange(len(names))
                ms = model_confidence_set((M[recent] - y[recent, None]) ** 2, names, block=12, draws=500, seed=yr)
                inset = np.array([names.index(k) for k in ms["members"]])
            else:
                w, best = np.ones(len(names)), np.arange(len(names))
                best5 = good = inset = np.arange(len(names))
            coef = None
            if len(known) >= 120 and 10 <= y[known].sum() <= len(known) - 10:
                coef = stack_fit(logit(M[known]), y[known])
            by_year[yr] = (w / w.sum(), best, coef, best5, good, inset)
        w, best, coef, best5, good, inset = by_year[yr]
        mcs[i] = M[i, inset].mean()
        top5[i] = M[i, best5].mean()
        screened[i] = M[i, good].mean()
        inv[i] = M[i] @ w
        top3[i] = M[i, best].mean()
        stack[i] = (1 / (1 + np.exp(-(coef[0] + logit(M[i]) @ coef[1:])))) if coef is not None else M[i].mean()
    pre["inv_brier"], pre["top3"] = inv, top3
    for k, v in pre.items():
        out[k] = _platt_series(list(v), [int(t) for t in y], tm, known_after)
    out["stack"] = stack
    out["top5"], out["screened"], out["mcs"] = top5, screened, mcs
    return out


def evaluate(task_name: str):
    from api.handlers.macro_inputs import _disk_load
    from api.ml import native_results as NR
    from api.ml.campaigns import mask_months
    from api.ml.engine import _block_p, _platt_series, cutoff
    from api.ml.tasks import TASKS
    from api.models_ml import recession_ensemble as R
    task = TASKS[task_name]
    data = NR.read(task)["data"] or {}
    key = data.get("backtest_key")
    h = ((_disk_load(f"ri_{key}") or {}).get("data") or {}).get("history") if key else None
    if not h:
        return None
    tm_all, ys_all = h["months"], h["y"]
    shown, _ = mask_months(task_name, tm_all, list(ys_all))
    keep = [i for i, v in enumerate(shown) if v is not None]
    tm = [tm_all[i] for i in keep]
    y = np.array([ys_all[i] for i in keep], float)
    raw = {k: [v[i] for i in keep] for k, v in h["raw"].items()}
    cal = {k: np.asarray(_platt_series(r, [int(t) for t in y], tm, task.known_after)) for k, r in raw.items()}
    rules = combine(cal, y, tm, task.known_after)
    base = []
    for i, m in enumerate(tm):
        cut = cutoff(int(m[:4]), task.known_after)
        known = [y[j] for j in range(i) if tm[j] < cut]
        base.append(float(np.mean(known)) if known else float(np.mean(y[:12])))
    base = np.array(base)

    def score(p, mask):
        pp, yy = np.clip(p[mask], 1e-6, 1 - 1e-6), y[mask]
        bs, bb = float(np.mean((pp - yy) ** 2)), float(np.mean((base[mask] - yy) ** 2))
        auc = R._auc(pp, yy) if 0 < yy.sum() < len(yy) else None
        return {"skill": round(1 - bs / bb, 3) if bb else None, "auc": round(auc, 3) if auc is not None else None,
                "brier": round(bs, 4)}
    allm = np.ones(len(tm), bool)
    res = {"months": len(tm), "masked": len(tm_all) - len(tm), "rules": {}}
    best_single = max(cal, key=lambda k: score(cal[k], allm)["skill"] or -9)
    res["best_single"] = {"model": best_single, **score(cal[best_single], allm)}
    for name, p in rules.items():
        d = (rules["average"] - y) ** 2 - (p - y) ** 2
        res["rules"][name] = {**score(p, allm),
                              "p_no_gain_vs_average": round(_block_p(d, tm), 3) if name != "average" else None,
                              "by_era": {e: score(p, np.array([a <= m[:4] <= b for m in tm])) for e, (a, b) in ERAS.items()}}
    return res


def main():
    from api.ml.tasks import TASKS
    out = {}
    for name in TASKS:
        r = evaluate(name)
        if r:
            out[name] = r
    rules = list(next(iter(out.values()))["rules"])
    print(f"{'task':20}" + "".join(f"{r[:13]:>14}" for r in rules) + f"{'best single':>22}")
    for t, r in out.items():
        print(f"{t:20}" + "".join(f"{str(r['rules'][k]['skill']):>14}" for k in rules)
              + f"{r['best_single']['model'][:12] + ' ' + str(r['best_single']['skill']):>22}")
    print("p(no gain vs average), block bootstrap:")
    for t, r in out.items():
        print(f"{t:20}" + "".join(f"{str(r['rules'][k]['p_no_gain_vs_average']):>14}" for k in rules))
    path = ROOT / "data" / "processed" / "ml_experiments" / f"combination_{date.today().isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    print("written", path)


if __name__ == "__main__":
    main()
