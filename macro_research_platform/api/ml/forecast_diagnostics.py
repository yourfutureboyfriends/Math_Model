"""Forecast diagnostics: which models are genuinely better, why, and whether their edge is stable.

Reads every model's recalibrated walk-forward forecasts from `engine.history(task)` (the published record; nothing is
refitted) and adds four research-grade tests the leaderboard's single skill number cannot answer:

  Model Confidence Set   the set of models that cannot be distinguished from the best at level alpha, by Brier loss
                         (Hansen, Lunde & Nason, Econometrica 2011; T_max statistic, circular moving-block bootstrap
                         because outcomes overlap for `horizon` months). Reported over the whole record and since 2013.
  Diebold–Mariano        each model against the champion logistic: HAC (Newey–West, Bartlett, lag = horizon − 1)
                         variance and the Harvey, Leybourne & Newbold (1997) small-sample correction; one-sided p that
                         the model's Brier is not lower (Diebold & Mariano, JBES 1995).
  Murphy decomposition   Brier = reliability − resolution + uncertainty (Murphy 1973), binned in tenths: is a model
                         losing on calibration (reliability, lower is better) or on discrimination (resolution, higher
                         is better)? With the reliability curve and 5–95% consistency bands per bin (Bröcker & Smith
                         2007): a bin outside its band is a calibration miss larger than sampling noise would give
                         (bands assume independent months, so with overlapping outcomes they are too narrow).
  Fluctuation test       rolling-window Diebold–Mariano statistic against the champion with Giacomini & Rossi (2010)
                         critical values: did a model's edge appear, persist or vanish over time?
  Conditional ability    Giacomini & White (Econometrica 2006) test of whether the loss gap to the champion is
                         predictable from the state known at the forecast origin (here the champion's own
                         probability, i.e. how risky the outlook looked); with the mean gap by low / middle / high
                         risk tercile — when does a challenger's edge show up?
  Episodes               for each run of yes-months: caught or missed at the model's best decision threshold, how many
                         months into the run the first warning came, and runs of false alarms (Berge & Jordà 2011
                         motivate judging recession signals as classifications at a chosen threshold).
  Decision value         relative economic value in the cost/loss model (Richardson, QJRMS 2000; Wilks 2001): for a
                         user who pays C to protect against a loss L and acts when the probability exceeds C/L, the
                         share of the perfect forecast's saving over the base rate the model delivers. Shows for which
                         cost/loss ratios — which kinds of decisions — a forecast is worth acting on.

These are diagnostics of past out-of-sample forecasts. They do not change what is served; promotion still goes through
the engine's gate and a person. Memoised per published backtest, in memory and on disk (recomputed when a new fit is published or this module's
DIAG_VERSION changes).
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

ALPHA = 0.10                     # MCS level (Hansen et al. report 10% and 25%); DM uses 5%
BOOT = 2000
RECENT_FROM = "2013"
FLUCT_WINDOW = 60                # months in each rolling fluctuation window
TTL_S = 6 * 3600                 # results are keyed by the published backtest, so they change only with a new fit
_MEMO: Dict[str, Any] = {}
DIAG_VERSION = 5                 # bump when the payload changes; disk entries of other versions are ignored
VALUE_ALPHAS = np.round(np.arange(0.02, 0.99, 0.02), 2)

# Giacomini & Rossi (2010), Table 1: two-sided 5% critical values of the fluctuation test by mu = window / sample.
_GR_MU = np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9])
_GR_CV = np.array([3.393, 3.179, 3.012, 2.890, 2.779, 2.634, 2.560, 2.433, 2.248])


# ── statistics (pure) ─────────────────────────────────────────────────────────
def horizon_of(name: str, known_after: int) -> int:
    """Forecast horizon in months from the task name ('…_12m'), else the answer delay."""
    m = re.search(r"_(\d+)m$", name)
    return int(m.group(1)) if m else max(1, int(known_after))


def hac_variance(d: np.ndarray, lag: int) -> float:
    """Newey–West long-run variance of a series (Bartlett weights)."""
    d = np.asarray(d, float) - np.mean(d)
    n = len(d)
    v = float(d @ d) / n
    for k in range(1, min(lag, n - 1) + 1):
        v += 2 * (1 - k / (lag + 1)) * float(d[k:] @ d[:-k]) / n
    return max(v, 1e-18)


def diebold_mariano(loss_base: np.ndarray, loss_model: np.ndarray, horizon: int) -> Dict[str, Any]:
    """H0: the model's expected loss is not lower than the base's. d = base − model, positive = model better.
    Returns the HLN-corrected statistic and the one-sided p from Student t with n − 1 degrees of freedom."""
    from scipy import stats
    d = np.asarray(loss_base, float) - np.asarray(loss_model, float)
    n, h = len(d), max(1, int(horizon))
    if n < 24 or not np.any(d):
        return {"stat": None, "p": None, "mean_gain": float(np.mean(d)) if n else None, "n": n}
    dm = float(np.mean(d)) / np.sqrt(hac_variance(d, h - 1) / n)
    corr = np.sqrt(max((n + 1 - 2 * h + h * (h - 1) / n) / n, 1e-9))
    stat = dm * corr
    return {"stat": round(stat, 3), "p": round(float(1 - stats.t.cdf(stat, df=n - 1)), 4),
            "mean_gain": float(np.mean(d)), "n": n}


def murphy(p: np.ndarray, y: np.ndarray, bins: int = 10) -> Dict[str, Any]:
    """Binned Murphy decomposition of the Brier score and the reliability curve."""
    from scipy.stats import binom
    p, y = np.clip(np.asarray(p, float), 0, 1), np.asarray(y, float)
    n, obar = len(y), float(np.mean(y))
    k = np.minimum((p * bins).astype(int), bins - 1)
    rel = res = 0.0
    curve = []
    for b in range(bins):
        m = k == b
        if not m.any():
            continue
        pb, ob, nb = float(p[m].mean()), float(y[m].mean()), int(m.sum())
        rel += nb * (pb - ob) ** 2
        res += nb * (ob - obar) ** 2
        lo, hi = binom.ppf(0.05, nb, pb) / nb, binom.ppf(0.95, nb, pb) / nb
        curve.append({"bin": b, "forecast": round(pb, 4), "observed": round(ob, 4), "count": nb,
                      "band": [round(float(lo), 4), round(float(hi), 4)],
                      "outside": bool(nb >= 5 and not (lo <= ob <= hi))})
    brier = float(np.mean((p - y) ** 2))
    rel, res, unc = rel / n, res / n, obar * (1 - obar)
    return {"brier": round(brier, 5), "reliability": round(rel, 5), "resolution": round(res, 5),
            "uncertainty": round(unc, 5), "within_bin": round(brier - (rel - res + unc), 5), "curve": curve,
            "bins_outside_band": sum(c["outside"] for c in curve)}


def block_indices(n: int, block: int, draws: int, seed: int = 0) -> np.ndarray:
    """Circular moving-block bootstrap index matrix (draws × n)."""
    rng = np.random.default_rng(seed)
    block = max(1, min(block, n))
    nb = -(-n // block)
    starts = rng.integers(0, n, size=(draws, nb))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]) % n
    return idx.reshape(draws, -1)[:, :n]


def model_confidence_set(L: np.ndarray, names: Sequence[str], alpha: float = ALPHA, block: int = 12,
                         draws: int = BOOT, seed: int = 0) -> Dict[str, Any]:
    """Hansen–Lunde–Nason MCS with the T_max statistic. L: (n, m) losses. Returns the surviving set and the MCS
    p-value of every model (the model is in the (1 − alpha) set iff its p-value ≥ alpha)."""
    L = np.asarray(L, float)
    n, m = L.shape
    idx = block_indices(n, block, draws, seed)
    Lbar = L.mean(0)
    Lboot = np.stack([L[i].mean(0) for i in idx])                     # (draws, m)
    alive = list(range(m))
    pvals: Dict[str, float] = {}
    running = 0.0
    order: List[str] = []
    # Run the elimination to the end so every model gets its own MCS p-value (the running maximum of the test
    # p-values up to its elimination); the (1 − alpha) set is then every model with p ≥ alpha.
    while len(alive) > 1:
        a = np.array(alive)
        dbar = Lbar[a] - Lbar[a].mean()
        dboot = Lboot[:, a] - Lboot[:, a].mean(1, keepdims=True)
        var = np.maximum(np.mean((dboot - dbar) ** 2, axis=0), 1e-18)
        t = dbar / np.sqrt(var)
        tboot = ((dboot - dbar) / np.sqrt(var)).max(1)
        running = max(running, float(np.mean(tboot >= float(t.max()))))
        worst = int(a[int(np.argmax(t))])
        pvals[names[worst]] = round(running, 4)
        order.append(names[worst])
        alive.remove(worst)
    pvals[names[alive[0]]] = 1.0
    members = [k for k in names if pvals[k] >= alpha]
    return {"members": members, "p_values": pvals, "eliminated_in_order": order,
            "alpha": alpha, "block_months": block, "draws": draws, "months": n}


def fluctuation(loss_base: np.ndarray, loss_model: np.ndarray, months: Sequence[str], horizon: int,
                window: int = FLUCT_WINDOW) -> Optional[Dict[str, Any]]:
    """Giacomini–Rossi rolling DM statistic (positive = model better than the base) with the 5% two-sided bound.
    The long-run variance is estimated once on the full sample, as in their test."""
    d = np.asarray(loss_base, float) - np.asarray(loss_model, float)
    n = len(d)
    if n < 2 * window or not np.any(d):
        return None
    sigma = np.sqrt(hac_variance(d, max(0, horizon - 1)))
    c = np.concatenate([[0.0], np.cumsum(d)])
    roll = (c[window:] - c[:-window]) / window                       # mean of d over each window
    stat = roll * np.sqrt(window) / sigma
    mu = window / n
    cv = float(np.interp(mu, _GR_MU, _GR_CV))
    ends = list(months[window - 1:])
    better = np.where(stat > cv)[0]
    worse = np.where(stat < -cv)[0]
    step = max(1, len(stat) // 120)                                  # ≤ ~120 points for charts
    return {"window": window, "critical": round(cv, 3), "max": round(float(stat.max()), 3),
            "min": round(float(stat.min()), 3), "latest": round(float(stat[-1]), 3),
            "significantly_better_windows": int(len(better)), "significantly_worse_windows": int(len(worse)),
            "first_better_end": ends[int(better[0])] if len(better) else None,
            "last_better_end": ends[int(better[-1])] if len(better) else None,
            "series": [{"end": ends[i], "stat": round(float(stat[i]), 3)} for i in range(0, len(stat), step)]}


def _auc(p: np.ndarray, y: np.ndarray) -> Optional[float]:
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return None
    from scipy.stats import rankdata
    r = rankdata(np.concatenate([pos, neg]))
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def decision_value(p: np.ndarray, y: np.ndarray, base_rate: float,
                   alphas: Sequence[float] = VALUE_ALPHAS) -> Dict[str, Any]:
    """Relative economic value V(alpha) of acting when p > alpha, alpha = cost/loss (Richardson 2000).
    Expense per period with L = 1: protect -> alpha; unprotected event -> 1. Climatology protects always or never,
    whichever is cheaper at the base rate; a perfect forecast protects exactly before events.
    V = (E_clim - E_model) / (E_clim - E_perfect); 1 = perfect, 0 = no better than the base rate, < 0 = harmful."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    obar = float(base_rate)
    curve = []
    for a in alphas:
        act = p > a
        e_model = float(np.mean(np.where(act, a, y)))
        e_clim = min(a, obar)
        e_perf = obar * a
        v = (e_clim - e_model) / (e_clim - e_perf) if e_clim - e_perf > 1e-12 else None
        curve.append({"alpha": float(a), "value": None if v is None else round(max(v, -1.0), 4) + 0.0})
    vals = [(c["alpha"], c["value"]) for c in curve if c["value"] is not None]
    useful = [a for a, v in vals if v > 0]
    peak = max(vals, key=lambda t: t[1]) if vals else (None, None)
    return {"curve": curve, "peak": peak[1], "peak_alpha": peak[0],
            "useful_from": min(useful) if useful else None, "useful_to": max(useful) if useful else None,
            "useful_share": round(len(useful) / len(vals), 3) if vals else 0.0}


def conditional_ability(loss_base: np.ndarray, loss_model: np.ndarray, state: np.ndarray,
                        horizon: int) -> Optional[Dict[str, Any]]:
    """Giacomini–White conditional predictive ability with instruments (1, state_t); d = base − model.
    H0: E[d_t | state_t] = 0. Wald statistic n·Z̄'Ω⁻¹Z̄ ~ χ²(2), Ω the Newey–West long-run covariance (lag h − 1)."""
    from scipy import stats
    d = np.asarray(loss_base, float) - np.asarray(loss_model, float)
    z = np.asarray(state, float)
    n = len(d)
    if n < 60 or not np.any(d) or np.std(z) < 1e-12:
        return None
    zs = (z - z.mean()) / z.std()
    H = np.column_stack([np.ones(n), zs])
    Z = H * d[:, None]
    Zc = Z - Z.mean(0)
    lag = max(0, horizon - 1)
    om = Zc.T @ Zc / n
    for k in range(1, min(lag, n - 1) + 1):
        g = Zc[k:].T @ Zc[:-k] / n
        om += (1 - k / (lag + 1)) * (g + g.T)
    zbar = Z.mean(0)
    try:
        stat = float(n * zbar @ np.linalg.solve(om, zbar))
    except np.linalg.LinAlgError:
        return None
    slope = float(np.polyfit(zs, d, 1)[0])
    cuts = np.quantile(z, [1 / 3, 2 / 3])
    terc = np.digitize(z, cuts)
    by = []
    for i, label in enumerate(("low", "middle", "high")):
        m = terc == i
        by.append({"risk": label, "months": int(m.sum()),
                   "mean_gain": round(float(d[m].mean()), 5) if m.any() else None})
    pval = float(1 - stats.chi2.cdf(stat, df=2))
    gains = [b["mean_gain"] for b in by if b["mean_gain"] is not None]
    helps = [b["risk"] for b in by if (b["mean_gain"] or 0) > 0]
    if pval >= 0.05:
        reading = "no predictable difference"
    elif not helps:
        reading = "worse in every state"
    elif len(helps) == len(gains):
        reading = "better in every state"
    else:
        reading = "better when risk is " + " or ".join(helps)
    return {"stat": round(stat, 3), "p": round(pval, 4), "reading": reading, "helps_in": helps,
            "slope": round(slope, 5), "edge_grows_with_risk": slope > 0, "by_risk": by,
            "state": "champion probability at the forecast origin"}


def episodes(p: np.ndarray, y: np.ndarray, months: Sequence[str], threshold: float) -> Dict[str, Any]:
    """Runs of consecutive yes-months, and whether/when the model crossed `threshold` inside each; false-alarm runs
    (consecutive flagged months with no yes-month among them)."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    flag = p > threshold
    runs, i, n = [], 0, len(y)
    while i < n:
        if y[i] == 1:
            j = i
            while j + 1 < n and y[j + 1] == 1:
                j += 1
            hit = np.where(flag[i:j + 1])[0]
            runs.append({"start": months[i], "end": months[j], "months": j - i + 1,
                         "caught": bool(len(hit)), "first_warning": months[i + int(hit[0])] if len(hit) else None,
                         "delay": int(hit[0]) if len(hit) else None,
                         "flagged_share": round(float(flag[i:j + 1].mean()), 3)})
            i = j + 1
        else:
            i += 1
    false_runs, i = 0, 0
    while i < n:
        if flag[i]:
            j = i
            while j + 1 < n and flag[j + 1]:
                j += 1
            if not y[i:j + 1].any():
                false_runs += 1
            i = j + 1
        else:
            i += 1
    caught = [r for r in runs if r["caught"]]
    tp, fp = int((flag & (y == 1)).sum()), int((flag & (y == 0)).sum())
    return {"threshold": round(float(threshold), 3), "episodes": len(runs), "caught": len(caught),
            "median_delay": float(np.median([r["delay"] for r in caught])) if caught else None,
            "false_alarm_runs": false_runs,
            "hit_rate": round(tp / max(1, int(y.sum())), 3), "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "false_positive_rate": round(fp / max(1, int((y == 0).sum())), 3),
            "runs": runs[-12:]}


def expanding_base(y: np.ndarray, months: Sequence[str], known_after: int) -> np.ndarray:
    """Base-rate forecast known at each yearly refit (the engine's benchmark for skill)."""
    from api.ml.engine import cutoff
    out = np.empty(len(y))
    for i, m in enumerate(months):
        cut = cutoff(int(m[:4]), known_after)
        known = [y[j] for j in range(i) if months[j] < cut]
        out[i] = float(np.mean(known)) if known else float(np.mean(y[:12]))
    return out


def analyse(models: Dict[str, Sequence[float]], y: Sequence[float], months: Sequence[str], horizon: int,
            known_after: int, names: Optional[Dict[str, str]] = None, base: str = "champion",
            draws: int = BOOT) -> Dict[str, Any]:
    """Every diagnostic for one task from aligned forecasts. Pure apart from `expanding_base`'s cutoff rule."""
    names = names or {}
    y = np.asarray(y, float)
    months = list(months)
    keys = [k for k, v in models.items() if len(v) == len(y) and np.all(np.isfinite(np.asarray(v, float)))]
    P = {k: np.clip(np.asarray(models[k], float), 1e-6, 1 - 1e-6) for k in keys}
    loss = {k: (P[k] - y) ** 2 for k in keys}
    br = expanding_base(y, months, known_after)
    base_brier = float(np.mean((br - y) ** 2))
    block = max(12, horizon)
    L = np.column_stack([loss[k] for k in keys])
    recent = np.array([m[:4] >= RECENT_FROM for m in months])
    mcs_full = model_confidence_set(L, keys, block=block, draws=draws)
    mcs_recent = (model_confidence_set(L[recent], keys, block=block, draws=draws, seed=1)
                  if recent.sum() >= 4 * block else None)
    out_models: Dict[str, Any] = {}
    for k in keys:
        mk = murphy(P[k], y)
        rec = {"name": names.get(k, k), "brier": mk["brier"],
               "skill": round(1 - mk["brier"] / base_brier, 4) if base_brier else None,
               "auc": (round(a, 3) if (a := _auc(P[k], y)) is not None else None),
               "murphy": mk,
               "mcs_p": mcs_full["p_values"].get(k), "in_mcs": k in mcs_full["members"],
               "mcs_p_recent": (mcs_recent or {}).get("p_values", {}).get(k),
               "in_mcs_recent": (k in mcs_recent["members"]) if mcs_recent else None,
               "value": (val := decision_value(P[k], y, float(np.mean(y))))}
        rec["episodes"] = episodes(P[k], y, months, val["peak_alpha"] if val.get("peak") and val["peak"] > 0
                                   else float(np.mean(y)))
        if base in loss and k != base:
            rec["dm_vs_" + base] = diebold_mariano(loss[base], loss[k], horizon)
            rec["fluctuation_vs_" + base] = fluctuation(loss[base], loss[k], months, horizon)
            rec["conditional_vs_" + base] = conditional_ability(loss[base], loss[k], P[base], horizon)
        out_models[k] = rec
    ranked = sorted(keys, key=lambda k: out_models[k]["brier"])
    return {"months": len(y), "period": [months[0], months[-1]] if months else None, "positives": int(y.sum()),
            "horizon": horizon, "base_rate_brier": round(base_brier, 5), "base": base,
            "models": out_models, "ranked": ranked,
            "mcs": {"full": mcs_full, "recent": mcs_recent, "recent_from": RECENT_FROM},
            "significant_vs_base": [k for k in keys if k != base and
                                    _p(out_models[k].get("dm_vs_" + base)) < 0.05],
            # a predictable gap that favours the model somewhere (not merely uniformly worse)
            "state_dependent_vs_base": [k for k in keys if k != base and
                                        _p(out_models[k].get("conditional_vs_" + base)) < 0.05 and
                                        (out_models[k].get("conditional_vs_" + base) or {}).get("helps_in")]}


def _p(test: Optional[Dict[str, Any]]) -> float:
    p = (test or {}).get("p")
    return 1.0 if p is None else float(p)


# ── engine adapter ────────────────────────────────────────────────────────────
def task_diagnostics(name: str, draws: int = BOOT) -> Optional[Dict[str, Any]]:
    from api.ml import engine
    from api.ml.tasks import TASKS
    task = TASKS.get(name)
    if not task:
        return None
    key = ((engine.cached(name) or {}).get("backtest_key"))
    hit = _MEMO.get(name)
    if hit and hit["key"] == key and time.time() - hit["at"] < TTL_S:
        return hit["value"]
    disk = _disk_get(name, key)
    if disk is not None:
        _MEMO[name] = {"key": key, "at": time.time(), "value": disk}
        return disk
    h = engine.history(name)
    if not h:
        return None
    keep = [i for i, v in enumerate(h["outcome"]) if v is not None]
    months = [h["months"][i] for i in keep]
    y = [float(h["outcome"][i]) for i in keep]
    models = {k: [v[i] for i in keep] for k, v in h["models"].items()}
    res = analyse(models, y, months, horizon_of(name, task.known_after), task.known_after, h.get("names"), draws=draws)
    value = {"task": name, "title": task.title, "question": task.question, "backtest_key": key,
             "restricted_outcomes_masked": h.get("restricted_outcomes_masked"), **res,
             "basis": "Recalibrated walk-forward forecasts of the published fit; losses are Brier. Diagnostics only — "
                      "serving still follows the engine's promotion gate and human approval."}
    _MEMO[name] = {"key": key, "at": time.time(), "value": value}
    _disk_put(name, key, value)
    return value


def _disk_get(name: str, key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not key:
        return None
    from api.handlers.macro_inputs import _disk_load
    d = _disk_load(f"ml_diag_{name}") or {}
    return d.get("value") if d.get("key") == key and d.get("version") == DIAG_VERSION else None


def _disk_put(name: str, key: Optional[str], value: Dict[str, Any]) -> None:
    if key:
        from api.handlers.macro_inputs import _disk_save
        _disk_save(f"ml_diag_{name}", {"key": key, "version": DIAG_VERSION, "value": value})


def warm() -> Dict[str, Any]:
    """Compute (or load) every task's diagnostics so the first page view is instant; for the scheduler."""
    t0 = time.time()
    s = summary()
    return {"tasks": len(s["tasks"]), "errors": [r["task"] for r in s["tasks"] if r.get("error")],
            "seconds": round(time.time() - t0, 1)}


def summary() -> Dict[str, Any]:
    """Compact cross-task view: the confidence set, the best model and who significantly beats the champion."""
    from api.ml.tasks import TASKS
    rows = []
    for name in TASKS:
        try:
            d = task_diagnostics(name)
        except Exception as e:                                       # noqa: BLE001 — one task must not hide the rest
            rows.append({"task": name, "error": type(e).__name__})
            continue
        if not d:
            continue
        best = d["ranked"][0] if d["ranked"] else None
        m = d["models"]
        rows.append({"task": name, "title": d["title"], "months": d["months"], "horizon": d["horizon"],
                     "best": best, "best_name": m[best]["name"] if best else None,
                     "best_skill": m[best]["skill"] if best else None,
                     "mcs": d["mcs"]["full"]["members"],
                     "mcs_recent": (d["mcs"]["recent"] or {}).get("members"),
                     "champion_in_mcs": m.get("champion", {}).get("in_mcs"),
                     "significant_vs_champion": d["significant_vs_base"],
                     "significant_names": [m[k]["name"] for k in d["significant_vs_base"]],
                     "mcs_names": [m[k]["name"] for k in d["mcs"]["full"]["members"] if k in m],
                     "deep_in_mcs": m.get("deep_sequence", {}).get("in_mcs"),
                     "state_dependent_vs_champion": [m[k]["name"] for k in d.get("state_dependent_vs_base", [])],
                     "best_episodes": ({x: (m[best].get("episodes") or {}).get(x) for x in
                                        ("episodes", "caught", "median_delay", "false_alarm_runs")} if best else None),
                     "best_value_peak": (m[best].get("value") or {}).get("peak") if best else None,
                     "best_useful_range": ([m[best]["value"]["useful_from"], m[best]["value"]["useful_to"]]
                                           if best and (m[best].get("value") or {}).get("useful_from") is not None
                                           else None)})
    return {"tasks": rows, "alpha": ALPHA, "recent_from": RECENT_FROM,
            "method": "Model Confidence Set (Hansen, Lunde & Nason 2011), Diebold–Mariano with HLN correction, Murphy "
                      "decomposition, Giacomini–Rossi fluctuation test, relative economic value (Richardson 2000), Giacomini–White conditional ability, episode lead time."}
