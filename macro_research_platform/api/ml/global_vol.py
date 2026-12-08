"""Global volatility-regime forecast: shadow pipeline for 13 major equity markets (docs/ml_global_tasks_2026-12.md).

Question, per market and month m: will annualised realised volatility over the 63 trading days after the month's
first close exceed 1.25× the median 63-day volatility of the previous three years? Volatility clusters, so this is
the global question the research found forecastable (pooled models beat the base rate in 12 of 13 markets, and held
up after 2013); drawdowns were not.

Inputs, all from data through the end of month m − 1 (the month in progress is never used):
  own      HAR-style realised volatility over 1 week, 1 month and 3 months (Corsi 2009), 3-month volatility relative
           to its trailing 3-year median, 1- and 12-month returns, distance below the 12-month high
  global   VIX and VIX relative to its 1-year median, US Baa–10Y credit spread, US 10Y–3M term spread, S&P 500
           12-month return
  pooled   the market's base rate in the training window
Model: one gradient-boosting classifier pooled across every market (the issued probability), a pooled logistic
recorded beside it as a challenger, and a one-input persistence benchmark — a pooled logistic on the current
3-month volatility relative to its norm — so the record shows what the full model adds to "volatility persists". Neither is Platt-recalibrated per market — that hurt in the research, where each
market has few episodes.

Operations (shadow only — no served model, task or trading decision depends on it):
  * issue: once per month, on calendar days 1–7 (UTC), immutable per (version, month); a missed window stays missing
  * score: each issue is settled once its 63-day window has elapsed (Brier against the realised outcome, beside the
    base rate frozen at issue)
  * backtest: yearly walk-forward refits since 1998 on months whose outcome was known, scored with
    api/ml/forecast_diagnostics.analyse, cached on disk per data month
  * policy global-vol-brier-v1 (pre-registered): human review opens after 24 issued months have settled, consecutive,
    with ≥ 8 markets each; the one-sided 95% lower bound of a 3-month circular block bootstrap of the pooled monthly
    mean Brier improvement over the base rate must exceed 0. Eligibility opens review; nothing is promoted
    automatically.
"""
from __future__ import annotations

import hashlib
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from api.ml import research_ledger as ledger

VERSION = "global-vol-pooled-v1"
POLICY = {"id": "global-vol-brier-v1", "settled_months": 24, "min_markets": 8, "block_months": 3, "draws": 5000,
          "lower_quantile": 0.05, "margin": 0.0,
          "rule": "After 24 consecutive settled issue months with at least 8 markets each, the 5th percentile of a "
                  "3-month circular block bootstrap of the monthly mean Brier improvement over the frozen base rate "
                  "must exceed 0. Eligibility opens human review only."}
MARKETS = {
    "US": ("^GSPC", "S&P 500"), "Japan": ("^N225", "Nikkei 225"), "UK": ("^FTSE", "FTSE 100"),
    "Germany": ("^GDAXI", "DAX"), "France": ("^FCHI", "CAC 40"), "Hong Kong": ("^HSI", "Hang Seng"),
    "China": ("000001.SS", "Shanghai Composite"), "Korea": ("^KS11", "KOSPI"), "Taiwan": ("^TWII", "TAIEX"),
    "India": ("^BSESN", "Sensex"), "Australia": ("^AXJO", "S&P/ASX 200"), "Canada": ("^GSPTSE", "S&P/TSX"),
    "Brazil": ("^BVSP", "Ibovespa"),
}
OWN = ["rv_1w", "rv_1m", "rv_3m", "rv_ratio", "ret_1m", "ret_12m", "dd_12m"]
GLOBAL = ["vix", "vix_ratio", "us_credit", "us_curve", "spx_12m"]
FEATURES = OWN + GLOBAL + ["base_rate"]
_SIMPLE = [FEATURES.index("rv_ratio"), FEATURES.index("base_rate")]   # the persistence benchmark's inputs
WINDOW, THRESHOLD, LOOKBACK = 63, 1.25, 756          # trading days ahead, multiple of the norm, 3-year norm
KNOWN_AFTER, HORIZON = 4, 3
MIN_TRAIN, MIN_POS, FIRST_EVAL_YEAR = 96, 10, 1998
ISSUE_DAYS = range(1, 8)
_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"running": False}


# ── target and inputs (pure, given daily closes) ─────────────────────────────
def volatility_target(close) -> Dict[str, int]:
    """1 if realised vol over the next 63 trading days exceeds 1.25× the trailing 3-year median 63-day vol."""
    import pandas as pd
    r = np.log(close).diff()
    v63 = r.rolling(WINDOW).std() * np.sqrt(252)
    out: Dict[str, int] = {}
    for m in sorted({d.strftime("%Y-%m") for d in close.index}):
        start = int(close.index.searchsorted(pd.Timestamp(m + "-01")))
        if start + WINDOW >= len(close) or start < 300:
            continue
        norm = v63.iloc[max(0, start - LOOKBACK):start].median()
        if not np.isfinite(norm):
            continue
        out[m] = int(float(r.iloc[start + 1:start + WINDOW + 1].std() * np.sqrt(252)) > THRESHOLD * float(norm))
    return out


def own_features(close, today: Optional[date] = None) -> Dict[str, Dict[str, float]]:
    """Inputs for month m from data through the end of month m − 1; the calendar month in progress is skipped."""
    import pandas as pd
    current = (today or datetime.now(timezone.utc).date()).strftime("%Y-%m")
    r = np.log(close).diff()
    ann = np.sqrt(252)
    v63 = r.rolling(WINDOW).std() * ann
    df = pd.DataFrame({
        "rv_1w": (r.rolling(5).std() * ann).resample("ME").last(),
        "rv_1m": (r.rolling(21).std() * ann).resample("ME").last(),
        "rv_3m": v63.resample("ME").last(),
        "rv_ratio": (v63 / v63.rolling(LOOKBACK, min_periods=250).median()).resample("ME").last(),
        "ret_1m": np.log(close.resample("ME").last()).diff(),
        "ret_12m": np.log(close.resample("ME").last()).diff(12),
        "dd_12m": (close / close.rolling(252, min_periods=200).max()).resample("ME").last() - 1,
    })
    out = {}
    for ts, row in df.iterrows():
        if ts.strftime("%Y-%m") >= current:
            continue
        if row.notna().all():
            out[(ts + pd.offsets.MonthBegin(1)).strftime("%Y-%m")] = {k: float(row[k]) for k in OWN}
    return out


def global_features(vix, spx, credit, curve, today: Optional[date] = None) -> Dict[str, Dict[str, float]]:
    """VIX (month-end and relative to its 1-year median), S&P 12-month return, FRED monthly means of month m − 1."""
    import pandas as pd
    current = (today or datetime.now(timezone.utc).date()).strftime("%Y-%m")
    vme = vix.resample("ME").last()
    vratio = (vix / vix.rolling(252, min_periods=200).median()).resample("ME").last()
    s12 = np.log(spx.resample("ME").last()).diff(12)
    out: Dict[str, Dict[str, float]] = {}
    for ts in vme.index:
        prev = ts.strftime("%Y-%m")
        if prev >= current:
            continue
        key = pd.Timestamp(prev + "-01")
        vals = {"vix": vme.get(ts), "vix_ratio": vratio.get(ts), "us_credit": credit.get(key),
                "us_curve": curve.get(key), "spx_12m": s12.get(ts)}
        if all(v is not None and np.isfinite(v) for v in vals.values()):
            out[(ts + pd.offsets.MonthBegin(1)).strftime("%Y-%m")] = {k: float(v) for k, v in vals.items()}
    return out


def _load_sources():
    from api.ml.features import _fred_monthly, _yahoo_daily
    closes = {m: _yahoo_daily(sym) for m, (sym, _) in MARKETS.items()}
    return closes, _yahoo_daily("^VIX"), _fred_monthly("BAA10Y"), _fred_monthly("T10Y3M")


def build_panel(sources=None, today: Optional[date] = None) -> Dict[str, Any]:
    """{market: [{month, x (without base rate), y or None}]} plus data provenance."""
    closes, vix, credit, curve = sources or _load_sources()
    glob = global_features(vix, closes["US"], credit, curve, today)
    rows, latest = {}, {}
    for mkt, close in closes.items():
        own, tgt = own_features(close, today), volatility_target(close)
        rows[mkt] = [{"month": m, "x": [own[m][k] for k in OWN] + [glob[m][k] for k in GLOBAL], "y": tgt.get(m)}
                     for m in sorted(own) if m in glob]
        latest[mkt] = str(close.index[-1].date())
    return {"rows": rows, "latest_close": latest}


# ── models ───────────────────────────────────────────────────────────────────
def _boost():
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150, l2_regularization=1.0,
                                          min_samples_leaf=40, random_state=0)


def fit(train: Dict[str, List[dict]]):
    """Pooled boosting and logistic on markets with enough history; returns (models, base rates) or None."""
    from api.ml.engine import Logit
    ready = {m: t for m, t in train.items() if len(t) >= MIN_TRAIN and sum(r["y"] for r in t) >= MIN_POS}
    if not ready:
        return None
    base = {m: float(np.mean([r["y"] for r in t])) for m, t in ready.items()}
    X = np.array([r["x"] + [base[m]] for m, t in ready.items() for r in t])
    y = np.array([r["y"] for t in ready.values() for r in t])
    return {"boost": _boost().fit(X, y), "logit": Logit().fit(X, y), "simple": Logit().fit(X[:, _SIMPLE], y)}, base


def predict(models, x: List[float], base: float) -> Dict[str, float]:
    z = np.array([x + [base]])
    return {"probability": float(models["boost"].predict_proba(z)[0, 1]), "challenger": float(models["logit"].predict(z)[0]),
            "persistence": float(models["simple"].predict(z[:, _SIMPLE])[0])}


def backtest(panel: Dict[str, Any]) -> Dict[str, Any]:
    """Yearly walk-forward (answers known by each January, `engine.cutoff`) scored per market with the diagnostics."""
    from api.ml.engine import cutoff
    from api.ml.forecast_diagnostics import analyse, expanding_base
    rows = panel["rows"]
    last = max(int(r["month"][:4]) for v in rows.values() for r in v if r["y"] is not None)
    pred: Dict[str, Dict[str, Dict[str, float]]] = {m: {} for m in rows}
    for year in range(FIRST_EVAL_YEAR, last + 1):
        cut = cutoff(year, KNOWN_AFTER)
        res = fit({m: [r for r in v if r["month"] < cut and r["y"] is not None] for m, v in rows.items()})
        if not res:
            continue
        models, base = res
        for m in base:
            for r in rows[m]:
                if r["month"][:4] == str(year) and r["y"] is not None:
                    pred[m][r["month"]] = predict(models, r["x"], base[m])
    names = {"probability": "Pooled boosting (issued)", "challenger": "Pooled logistic",
             "persistence": "Persistence benchmark", "champion": "Base rate"}
    markets, pooled_gain, pooled_recent = {}, [], []
    for m, pm in pred.items():
        months = sorted(pm)
        if len(months) < 60:
            continue
        y = np.array([next(r["y"] for r in rows[m] if r["month"] == t) for t in months], float)
        base = expanding_base(y, months, KNOWN_AFTER)
        series = {"champion": base, "probability": [pm[t]["probability"] for t in months],
                  "challenger": [pm[t]["challenger"] for t in months],
                  "persistence": [pm[t]["persistence"] for t in months]}
        a = analyse(series, y, months, HORIZON, KNOWN_AFTER, names, draws=500)
        recent = np.array([t >= "2013" for t in months])
        sk = lambda p, k: 1 - float(np.mean((np.asarray(p)[k] - y[k]) ** 2)) / float(np.mean((base[k] - y[k]) ** 2))
        p = a["models"]["probability"]
        markets[m] = {"index": MARKETS[m][1], "period": a["period"], "months": a["months"], "positives": a["positives"],
                      "skill": p["skill"], "skill_since_2013": round(sk(series["probability"], recent), 4),
                      "challenger_skill": a["models"]["challenger"]["skill"],
                      "persistence_skill": a["models"]["persistence"]["skill"],
                      "persistence_auc": a["models"]["persistence"]["auc"],
                      "in_mcs": [k for k in a["mcs"]["full"]["members"]],
                      "dm_p_vs_persistence": _dm(series["persistence"], series["probability"], y),
                      "auc": p["auc"],
                      "value_peak": p["value"]["peak"], "dm_p_vs_base": (p.get("dm_vs_champion") or {}).get("p"),
                      "episodes": {k: p["episodes"][k] for k in ("episodes", "caught", "false_positive_rate")}}
        pooled_gain.append(float(np.mean((base - y) ** 2 - (np.asarray(series["probability"]) - y) ** 2)))
        pooled_recent.append(markets[m]["skill_since_2013"])
    skills = [v["skill"] for v in markets.values()]
    pers = [v["persistence_skill"] for v in markets.values()]
    return {"markets": markets, "mean_skill": round(float(np.mean(skills)), 4) if skills else None,
            "mean_persistence_skill": round(float(np.mean(pers)), 4) if pers else None,
            "beats_persistence": sum(v["dm_p_vs_persistence"] is not None and v["dm_p_vs_persistence"] < 0.05
                                     for v in markets.values()),
            "mean_skill_since_2013": round(float(np.mean(pooled_recent)), 4) if pooled_recent else None,
            "positive_markets": sum(s > 0 for s in skills), "first_year": FIRST_EVAL_YEAR}


def _dm(base_p, model_p, y) -> Optional[float]:
    from api.ml.forecast_diagnostics import diebold_mariano
    y = np.asarray(y, float)
    return diebold_mariano((np.asarray(base_p) - y) ** 2, (np.asarray(model_p) - y) ** 2, HORIZON)["p"]


# ── ledger: issue, settle, review ─────────────────────────────────────────────
def _identity(month: str) -> str:
    return f"{VERSION}/{month}"


def issue(panel: Dict[str, Any], now: Optional[datetime] = None) -> str:
    """Issue this month's forecasts once, inside the window; never backfills."""
    now = now or datetime.now(timezone.utc)
    month = now.strftime("%Y-%m")
    if now.day not in ISSUE_DAYS:
        return "Outside issuance window"
    if any(e["identity"] == _identity(month) for e in ledger.events("global_vol_issue", 10000)):
        return "Already issued"
    rows = panel["rows"]
    known = {m: [r for r in v if r["y"] is not None] for m, v in rows.items()}
    res = fit(known)
    if not res:
        return "Insufficient history"
    models, base = res
    forecasts, missing = {}, []
    for m in MARKETS:
        r = next((r for r in rows.get(m, []) if r["month"] == month), None)
        if r is None or m not in base:
            missing.append(m)
            continue
        forecasts[m] = {**{k: round(v, 5) for k, v in predict(models, r["x"], base[m]).items()},
                        "base_rate": round(base[m], 5), "inputs_through": panel["latest_close"].get(m)}
    if not forecasts:
        return "No market has complete inputs"
    snapshot = ledger.snapshot({m: next(r for r in rows[m] if r["month"] == month)["x"] for m in forecasts})
    added = ledger.append("global_vol_issue", _identity(month), {
        "version": VERSION, "month": month, "forecasts": forecasts, "abstained": missing, "snapshot": snapshot,
        "features": FEATURES, "training_months": {m: len(known[m]) for m in base},
        "model_code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    return "Issued" if added else "Already issued"


def preview(panel: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The latest month's readings from a fit on every known outcome — shown before or between issues, never
    recorded as an issued forecast and never scored."""
    rows = panel["rows"]
    res = fit({m: [r for r in v if r["y"] is not None] for m, v in rows.items()})
    if not res:
        return None
    models, base = res
    month = max((v[-1]["month"] for v in rows.values() if v), default=None)
    out = {}
    for m, v in rows.items():
        r = next((r for r in v if r["month"] == month), None)
        if r is not None and m in base:
            out[m] = {**{k: round(x, 5) for k, x in predict(models, r["x"], base[m]).items()},
                      "base_rate": round(base[m], 5)}
    return {"month": month, "forecasts": out, "note": "Preview: not an issued forecast and never scored."}


def settle(panel: Dict[str, Any]) -> int:
    """Score every issued month whose 63-day windows have elapsed; each market is settled once."""
    outcomes = {m: {r["month"]: r["y"] for r in v if r["y"] is not None} for m, v in panel["rows"].items()}
    done = {e["identity"] for e in ledger.events("global_vol_score", 100000)}
    n = 0
    for e in ledger.events("global_vol_issue", 10000):
        for m, f in e["forecasts"].items():
            ident = f"{e['identity']}/{m}"
            y = outcomes.get(m, {}).get(e["month"])
            if ident in done or y is None:
                continue
            ledger.append("global_vol_score", ident, {
                "month": e["month"], "market": m, "outcome": y, "probability": f["probability"],
                "challenger": f["challenger"], "persistence": f.get("persistence"), "base_rate": f["base_rate"],
                "brier": (f["probability"] - y) ** 2, "base_brier": (f["base_rate"] - y) ** 2,
                "challenger_brier": (f["challenger"] - y) ** 2})
            n += 1
    return n


def review(scores: List[dict], issued_months: List[str], seed: int = 0) -> Dict[str, Any]:
    """Pre-registered policy: status, required vs actual evidence, and the bootstrap bound once eligible."""
    by_month: Dict[str, List[dict]] = {}
    for s in scores:
        by_month.setdefault(s["month"], []).append(s)
    settled = [m for m in sorted(by_month) if len(by_month[m]) >= POLICY["min_markets"]]
    status = {"policy": POLICY, "issued_months": len(issued_months), "settled_months": len(settled),
              "scored_forecasts": len(scores)}
    if scores:
        b = float(np.mean([s["brier"] for s in scores]))
        bb = float(np.mean([s["base_brier"] for s in scores]))
        status["prospective_skill"] = round(1 - b / bb, 4) if bb else None
        status["challenger_skill"] = round(1 - float(np.mean([s["challenger_brier"] for s in scores])) / bb, 4) if bb else None
        pers = [s for s in scores if s.get("persistence") is not None]
        if pers:                                                     # informational: does the model add to persistence?
            status["gain_vs_persistence"] = round(float(np.mean([(s["persistence"] - s["outcome"]) ** 2 - s["brier"]
                                                                 for s in pers])), 5)
    need = POLICY["settled_months"]
    if len(settled) < need:
        status.update(state="awaiting data", needed_months=need - len(settled),
                      reason=f"{len(settled)} of {need} settled issue months")
        return status
    window = settled[:need]
    consecutive = all(_next_month(a) == b for a, b in zip(window, window[1:]))
    if not consecutive:
        status.update(state="review required", reason="Settled months are not consecutive; a person decides")
        return status
    gains = np.array([np.mean([s["base_brier"] - s["brier"] for s in by_month[m]]) for m in window])
    from api.ml.forecast_diagnostics import block_indices
    idx = block_indices(len(gains), POLICY["block_months"], POLICY["draws"], seed)
    lower = float(np.quantile(gains[idx].mean(1), POLICY["lower_quantile"]))
    status.update(mean_gain=round(float(gains.mean()), 5), lower_bound=round(lower, 5),
                  state="eligible for review" if lower > POLICY["margin"] else "not eligible",
                  reason="Lower bound above 0" if lower > POLICY["margin"] else "Lower bound at or below 0")
    return status


def _next_window(today: date) -> str:
    """First day of the next issue window (today when inside one)."""
    if today.day in ISSUE_DAYS:
        return today.isoformat()
    nm = _next_month(today.strftime("%Y-%m"))
    return f"{nm}-{ISSUE_DAYS[0]:02d}"


def _next_month(m: str) -> str:
    y, mo = map(int, m.split("-"))
    return f"{y + mo // 12}-{mo % 12 + 1:02d}"


# ── cycle, cache, report ─────────────────────────────────────────────────────
def _cache_key(today: date) -> str:
    return f"ml_global_vol_{VERSION}_{today.strftime('%Y-%m')}"


def cycle(sources=None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Settle, issue (in the window) and refresh the month's backtest. For the scheduler; safe to repeat."""
    from api.handlers.macro_inputs import _disk_load, _disk_save
    now = now or datetime.now(timezone.utc)
    started = now.isoformat()
    try:
        panel = build_panel(sources, now.date())
        settled = settle(panel)
        issued = issue(panel, now)
        key = _cache_key(now.date())
        if not (_disk_load(key) or {}).get("backtest"):
            _disk_save(key, {"backtest": backtest(panel), "preview": preview(panel), "latest_close": panel["latest_close"],
                             "computed_at": datetime.now(timezone.utc).isoformat()})
    except Exception as exc:
        ledger.append("global_vol_cycle", started, {"status": "Failed", "error_type": type(exc).__name__})
        raise
    result = {"issued": issued, "settled": settled}
    ledger.append("global_vol_cycle", started, {"status": issued, "settled": settled})
    return result


def refresh_in_background() -> bool:
    """Start one background cycle if none is running (the first page view after a restart)."""
    with _LOCK:
        if _STATE["running"]:
            return False
        _STATE["running"] = True

    def run():
        try:
            cycle()
        except Exception:                                            # noqa: BLE001 — recorded in the ledger
            pass
        finally:
            _STATE["running"] = False
    threading.Thread(target=run, name="global-vol-cycle", daemon=True).start()
    return True


def report(trigger: Callable[[], bool] = refresh_in_background) -> Dict[str, Any]:
    from api.handlers.macro_inputs import _disk_load
    today = datetime.now(timezone.utc).date()
    cached = _disk_load(_cache_key(today)) or {}
    issues = ledger.events("global_vol_issue", 10000)
    scores = ledger.events("global_vol_score", 100000)
    cycles = ledger.events("global_vol_cycle", 1)
    latest = max(issues, key=lambda e: e["month"]) if issues else None
    computing = False
    if not cached.get("backtest"):
        computing = trigger() or _STATE["running"]
    by_market: Dict[str, Dict[str, Any]] = {}
    for s in scores:
        d = by_market.setdefault(s["market"], {"scored": 0, "brier": 0.0, "base_brier": 0.0})
        d["scored"] += 1
        d["brier"] += s["brier"]
        d["base_brier"] += s["base_brier"]
    prospective = {m: {"scored": d["scored"], "skill": round(1 - d["brier"] / d["base_brier"], 4) if d["base_brier"] else None}
                   for m, d in by_market.items()}
    return {"version": VERSION, "markets": {m: {"symbol": s, "index": i} for m, (s, i) in MARKETS.items()},
            "question": "Will realised volatility over the next 63 trading days exceed 1.25× the market's trailing "
                        "3-year median 63-day volatility?",
            "features": FEATURES, "latest_issue": latest, "issues": len(issues),
            "backtest": cached.get("backtest"), "backtest_computed_at": cached.get("computed_at"),
            "preview": cached.get("preview"), "next_issue_window": _next_window(today),
            "latest_close": cached.get("latest_close"), "computing": computing,
            "prospective": prospective, "review": review(scores, [e["month"] for e in issues]),
            "last_cycle": cycles[0] if cycles else None, "issue_window_days": [ISSUE_DAYS[0], ISSUE_DAYS[-1]],
            "shadow": "Research shadow forecast: no served model, task, alert or trading decision uses it."}


def register_job(scheduler, misfire_grace_time):
    from apscheduler.triggers.cron import CronTrigger
    return scheduler.add_job(func=cycle, trigger=CronTrigger(hour=6, minute=50, timezone="UTC"), id="global_vol_shadow",
                             replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=misfire_grace_time)
