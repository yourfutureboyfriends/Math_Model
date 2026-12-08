"""Global equity-drawdown forecasts: can the ML engine's S&P 500 task be extended to the other major markets?

    ../.venv/bin/python -m scripts.ml_global_drawdown_experiment                      (drawdown target)
    ../.venv/bin/python -m scripts.ml_global_drawdown_experiment --target volatility  (high-volatility target)
    (run from macro_research_platform)

Target (as the engine's `spx_drawdown_6m`, `api/ml/tasks._spx_fall_6m`): 1 if the market's main index closes 10%+
below the month's first close at any point in the next six months. Price indices in local currency (Yahoo), so this is
the local investor's drawdown.

Second target (`--target volatility`): 1 if annualised realised volatility over the 63 trading days after the
month's first close exceeds 1.25× the median 63-day volatility of the previous three years (known at the origin) —
"will the next three months be unusually turbulent for this market?" Volatility clusters, so this is the more
forecastable global question (Andersen, Bollerslev, Diebold & Labys 2003; Corsi 2009).

Inputs, all known at the end of the previous month:
  own market   1-month and 12-month log return, 3-month realised volatility (annualised), distance below 12-month high
  global       VIX, US Baa–10Y credit spread (FRED BAA10Y), US 10Y–3M term spread (FRED T10Y3M), S&P 500 12-month
               return — free for every market, unlike local rates and credit

Models, refitted each January only on months whose answer was known by then (`engine.cutoff`, known_after = 7):
  champion       per-market regularised logistic (the engine's `Logit`)
  pooled_logit   one logistic on every market stacked, plus the market's training-window base rate as an input
  pooled_boost   shallow gradient boosting on the same pooled rows (sklearn HistGradientBoosting)
  pooled_small   pooled logistic on four inputs only (volatility, distance below the high, VIX, US credit) + base rate
  average        equal-weight mean of champion, pooled_logit and pooled_boost
Each is scored raw and Platt-recalibrated on its own earlier forecasts (`engine._platt_series`, suffix `_cal`): the
per-market recalibration the engine applies turned out to hurt here (few drawdown episodes per market, shifting base
rates), so both are reported. A market is scored from the first
January with ≥ 96 known training months and ≥ 10 drawdown months, on identical months for every model, with
`api/ml/forecast_diagnostics.analyse` (skill against the expanding base rate, MCS, Diebold–Mariano, decision value,
episodes). Research evidence only: nothing here changes the engine's tasks or served models.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Dict

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MARKETS = {                                   # market: (Yahoo symbol, index)
    "US": ("^GSPC", "S&P 500"), "Japan": ("^N225", "Nikkei 225"), "UK": ("^FTSE", "FTSE 100"),
    "Germany": ("^GDAXI", "DAX"), "France": ("^FCHI", "CAC 40"), "Hong Kong": ("^HSI", "Hang Seng"),
    "China": ("000001.SS", "Shanghai Composite"), "Korea": ("^KS11", "KOSPI"), "Taiwan": ("^TWII", "TAIEX"),
    "India": ("^BSESN", "Sensex"), "Australia": ("^AXJO", "S&P/ASX 200"), "Canada": ("^GSPTSE", "S&P/TSX"),
    "Brazil": ("^BVSP", "Ibovespa"),
}
OWN = ["ret_1m", "ret_12m", "vol_3m", "dd_12m"]
GLOBAL = ["vix", "us_credit", "us_curve", "spx_12m"]
FEATURES = OWN + GLOBAL
SMALL = ["vol_3m", "dd_12m", "vix", "us_credit"]
SMALL_IDX = [FEATURES.index(k) for k in SMALL]
FITTED = ("champion", "pooled_logit", "pooled_boost", "pooled_small")
KNOWN_AFTER, HORIZON = 7, 6                    # set per target in main()
TARGET = "drawdown"
MIN_TRAIN, MIN_POS = 96, 10
FIRST_EVAL_YEAR = 1998


def drawdown_target(close) -> Dict[str, int]:
    """Same rule as `_spx_fall_6m`, for any daily close series."""
    import pandas as pd
    out: Dict[str, int] = {}
    months = sorted({d.strftime("%Y-%m") for d in close.index})
    for m in months:
        y, mo = map(int, m.split("-"))
        start = close[close.index >= f"{m}-01"]
        if start.empty:
            continue
        end_y, end_m = y + (mo - 1 + 6) // 12, (mo - 1 + 6) % 12 + 1
        end = pd.Timestamp(f"{end_y}-{end_m:02d}-01")
        if close.index[-1] < end:
            continue
        window = start[start.index < end]
        out[m] = int(window.min() <= 0.9 * start.iloc[0])
    return out


def volatility_target(close) -> Dict[str, int]:
    """1 if realised volatility over the next 63 trading days exceeds 1.25× the trailing 3-year median 63-day vol."""
    import pandas as pd
    r = np.log(close).diff()
    v63 = r.rolling(63).std() * np.sqrt(252)
    out: Dict[str, int] = {}
    for m in sorted({d.strftime("%Y-%m") for d in close.index}):
        start = int(close.index.searchsorted(pd.Timestamp(m + "-01")))
        if start + 63 >= len(close) or start < 300:
            continue
        hist = v63.iloc[max(0, start - 756):start].median()
        if not np.isfinite(hist):
            continue
        out[m] = int(float(r.iloc[start + 1:start + 64].std() * np.sqrt(252)) > 1.25 * float(hist))
    return out


TARGETS = {"drawdown": (drawdown_target, 7, 6, "10%+ close below the month's first close within 6 months"),
           "volatility": (volatility_target, 4, 3, "next-63-day realised vol above 1.25x the trailing 3-year median")}


def own_features(close) -> Dict[str, Dict[str, float]]:
    """Inputs for month m from data through the end of month m − 1."""
    import pandas as pd
    lc = np.log(close)
    me = close.resample("ME").last()
    lme = np.log(me)
    vol = lc.diff().rolling(63).std().resample("ME").last() * np.sqrt(252)
    high = close.rolling(252, min_periods=200).max().resample("ME").last()
    df = pd.DataFrame({"ret_1m": lme.diff(), "ret_12m": lme.diff(12), "vol_3m": vol, "dd_12m": me / high - 1})
    out = {}
    for ts, row in df.iterrows():
        if ts > close.index[-1]:                                     # the current month is not over yet
            continue
        nxt = (ts + pd.offsets.MonthBegin(1)).strftime("%Y-%m")    # the month these inputs forecast
        if row.notna().all():
            out[nxt] = {k: float(row[k]) for k in OWN}
    return out


def global_features() -> Dict[str, Dict[str, float]]:
    import pandas as pd
    from api.ml.features import _fred_monthly, _yahoo_daily
    vix = _yahoo_daily("^VIX").resample("ME").last()
    spx = np.log(_yahoo_daily("^GSPC").resample("ME").last()).diff(12)
    credit, curve = _fred_monthly("BAA10Y"), _fred_monthly("T10Y3M")      # monthly means, indexed at month start
    out: Dict[str, Dict[str, float]] = {}
    last = _yahoo_daily("^VIX").index[-1]
    for ts in vix.index:
        if ts > last:                                                # the current month is not over yet
            continue
        prev = ts.strftime("%Y-%m")
        nxt = (ts + pd.offsets.MonthBegin(1)).strftime("%Y-%m")
        c, t = credit.get(pd.Timestamp(prev + "-01")), curve.get(pd.Timestamp(prev + "-01"))
        s = spx.get(ts)
        if all(v is not None and np.isfinite(v) for v in (vix[ts], c, t, s)):
            out[nxt] = {"vix": float(vix[ts]), "us_credit": float(c), "us_curve": float(t), "spx_12m": float(s)}
    return out


def build_panel() -> Dict[str, dict]:
    from api.ml.features import _yahoo_daily
    glob = global_features()
    panel = {}
    for mkt, (sym, _) in MARKETS.items():
        close = _yahoo_daily(sym)
        tgt, own = TARGETS[TARGET][0](close), own_features(close)
        months = sorted(m for m in own if m in glob)
        rows = [{"month": m, "x": [own[m][k] for k in OWN] + [glob[m][k] for k in GLOBAL], "y": tgt.get(m)}
                for m in months]
        panel[mkt] = {"rows": rows, "latest_close": str(close.index[-1].date())}
    return panel


def _boost():
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150, l2_regularization=1.0,
                                          min_samples_leaf=40, random_state=0)


def walk_forward(panel: Dict[str, dict]) -> Dict[str, dict]:
    from api.ml.engine import Logit, _platt_series, cutoff
    last_year = max(int(r["month"][:4]) for p in panel.values() for r in p["rows"] if r["y"] is not None)
    raw: Dict[str, Dict[str, Dict[str, float]]] = {m: {k: {} for k in FITTED} for m in panel}
    now: Dict[str, Dict[str, float]] = {m: {} for m in panel}
    for year in range(FIRST_EVAL_YEAR, last_year + 2):
        cut = cutoff(year, KNOWN_AFTER)
        train = {m: [r for r in p["rows"] if r["month"] < cut and r["y"] is not None] for m, p in panel.items()}
        ready = {m for m, t in train.items() if len(t) >= MIN_TRAIN and sum(r["y"] for r in t) >= MIN_POS}
        if not ready:
            continue
        base = {m: float(np.mean([r["y"] for r in t])) for m, t in train.items() if t}
        Xp = np.array([r["x"] + [base[m]] for m in ready for r in train[m]])
        yp = np.array([r["y"] for m in ready for r in train[m]])
        plog, pboost = Logit().fit(Xp, yp), _boost().fit(Xp, yp)
        psmall = Logit().fit(Xp[:, SMALL_IDX + [-1]], yp)
        for m in ready:
            loc = Logit().fit(np.array([r["x"] for r in train[m]]), np.array([r["y"] for r in train[m]]))
            test = [r for r in panel[m]["rows"] if r["month"][:4] == str(year)]
            if not test:
                continue
            X = np.array([r["x"] for r in test])
            Xb = np.column_stack([X, np.full(len(X), base[m])])
            for name, p in (("champion", loc.predict(X)), ("pooled_logit", plog.predict(Xb)),
                            ("pooled_boost", pboost.predict_proba(Xb)[:, 1]),
                            ("pooled_small", psmall.predict(Xb[:, SMALL_IDX + [-1]]))):
                for r, v in zip(test, p):
                    if r["y"] is not None:
                        raw[m][name][r["month"]] = float(v)
                    else:
                        now[m].setdefault(r["month"], {})[name] = float(v)
    out = {}
    for m in panel:
        months = sorted(set.intersection(*(set(v) for v in raw[m].values()))) if raw[m]["champion"] else []
        if not months:
            continue
        ymap = {r["month"]: r["y"] for r in panel[m]["rows"]}
        ys = [int(ymap[t]) for t in months]
        series = {}
        for k in raw[m]:
            r_ = [raw[m][k][t] for t in months]
            series[k] = np.asarray(r_)
            series[k + "_cal"] = _platt_series(r_, ys, months, KNOWN_AFTER)
        series["average"] = np.mean([series[k] for k in ("champion", "pooled_logit", "pooled_boost")], axis=0)
        series["average_cal"] = np.mean([series[k + "_cal"] for k in ("champion", "pooled_logit", "pooled_boost")], axis=0)
        cal = series
        latest = max(now[m]) if now[m] else None
        out[m] = {"months": months, "y": ys, "models": {k: [float(v) for v in s] for k, s in cal.items()},
                  "latest_month": latest, "latest_raw": now[m].get(latest) if latest else None}
    return out


def _recent_skill(r: dict, start: str) -> Dict[str, float]:
    from api.ml.forecast_diagnostics import expanding_base
    y = np.array(r["y"], float)
    b = expanding_base(y, r["months"], KNOWN_AFTER)
    keep = np.array([t >= start for t in r["months"]])
    bb = float(np.mean((b[keep] - y[keep]) ** 2)) if keep.any() else 0.0
    return {k: round(1 - float(np.mean((np.asarray(p)[keep] - y[keep]) ** 2)) / bb, 4) if bb else None
            for k, p in r["models"].items()}


def score(results: Dict[str, dict]) -> Dict[str, dict]:
    from api.ml.forecast_diagnostics import analyse
    base_names = {"champion": "Per-market logistic", "pooled_logit": "Pooled logistic", "pooled_boost": "Pooled boosting",
                  "pooled_small": "Pooled logistic, 4 inputs", "average": "Average of three"}
    names = {**base_names, **{k + "_cal": v + " (recalibrated)" for k, v in base_names.items()}}
    report = {}
    for m, r in results.items():
        a = analyse(r["models"], r["y"], r["months"], HORIZON, KNOWN_AFTER, names, draws=1000)
        best = a["ranked"][0]
        report[m] = {
            "index": MARKETS[m][1], "period": a["period"], "months": a["months"], "positives": a["positives"],
            "base_share": round(a["positives"] / a["months"], 3),
            "skill": {k: v["skill"] for k, v in a["models"].items()},
            "skill_since_2013": _recent_skill(r, "2013"),
            "auc": {k: v["auc"] for k, v in a["models"].items()},
            "best": best, "mcs": a["mcs"]["full"]["members"], "significant_vs_local": a["significant_vs_base"],
            "dm_p": {k: (v.get("dm_vs_champion") or {}).get("p") for k, v in a["models"].items()},
            "value_peak": {k: v["value"]["peak"] for k, v in a["models"].items()},
            "episodes": {k: {x: v["episodes"][x] for x in ("episodes", "caught", "false_positive_rate")}
                         for k, v in a["models"].items()},
            "latest_month": r["latest_month"],
            "latest_raw": {k: round(v, 3) for k, v in (r["latest_raw"] or {}).items()},
        }
    return report


def main():
    global TARGET, KNOWN_AFTER, HORIZON
    if "--target" in sys.argv:
        TARGET = sys.argv[sys.argv.index("--target") + 1]
    _, KNOWN_AFTER, HORIZON, _ = TARGETS[TARGET]
    panel = build_panel()
    results = walk_forward(panel)
    report = score(results)
    keys = ["champion_cal", "pooled_logit", "pooled_boost", "pooled_small", "pooled_small_cal", "average"]
    print(f"{'market':10}{'months':>7}{'yes%':>6}" + "".join(f"{k[:12]:>14}" for k in keys) + "   best  (AUC)    MCS / beats local")
    for m, r in report.items():
        print(f"{m:10}{r['months']:>7}{r['base_share'] * 100:>6.0f}"
              + "".join(f"{r['skill'].get(k, float('nan')):>14.3f}" for k in keys)
              + f"   {r['best'][:12]} ({r['auc'][r['best']]})  {len(r['mcs'])} / {','.join(r['significant_vs_local']) or '-'}")
    allk = list(next(iter(report.values()))["skill"])
    mean = {k: round(float(np.mean([r["skill"][k] for r in report.values()])), 4) for k in allk}
    mean_recent = {k: round(float(np.mean([r["skill_since_2013"][k] for r in report.values()])), 4) for k in allk}
    positive = {k: sum((r["skill"][k] or 0) > 0 for r in report.values()) for k in allk}
    print("mean skill:", mean)
    print("mean skill since 2013:", mean_recent)
    print("markets with positive skill:", positive)
    path = ROOT / "data" / "processed" / "ml_experiments" / f"global_{TARGET}_{date.today().isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"markets": report, "mean_skill": mean, "mean_skill_since_2013": mean_recent,
                                "markets_positive": positive, "features": FEATURES, "small_features": SMALL,
                                "target": TARGETS[TARGET][3], "known_after": KNOWN_AFTER, "horizon": HORIZON}, indent=1))
    print("written", path)


if __name__ == "__main__":
    main()
