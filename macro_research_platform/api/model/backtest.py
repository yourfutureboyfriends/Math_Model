"""
Walk-forward backtest of the systematic macro model.

At every month-end t the whole model is re-estimated on data available at t (factors,
regime models, conditional means, covariance, Black–Litterman, optimiser) and the
resulting weights are held over month t+1. Costs are charged on turnover from the drifted
prior weights. Benchmarks use the same months: 60/40 (US equity / intermediate Treasuries),
equal weight, and inverse-volatility risk parity across the same available assets.

Forecast skill: the growth/inflation direction probabilities are scored against the
realised regime with the Brier score and the Brier skill score vs the training base rate, and against persistence
(a two-state Markov chain on the training months: does the direction known now carry on?). The target shares k−1 of
its k months with what is already known, so the base rate is an easy bar; persistence is the honest one.

Timeline (the "time machine"): for every decision month, what the model knew and decided then — its growth and
inflation factors as estimated with data up to that month (real-time, not today's revised history), the regime
probabilities, the tactical weights — and, in hindsight, the regime that followed and the next 12 months' returns.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from api.model.core import ModelParams, decide, realized_regimes, decision_factors


def _stats(r: pd.Series) -> Dict[str, Optional[float]]:
    r = r.dropna()
    if len(r) < 12:
        return {"months": len(r)}
    growth = (1 + r).cumprod()
    years = len(r) / 12
    cagr = growth.iloc[-1] ** (1 / years) - 1
    vol = r.std() * math.sqrt(12)
    peak=np.maximum.accumulate(np.r_[1.,growth.values])[1:]
    dd = (growth / peak - 1).min()
    downside = r[r < 0].std() * math.sqrt(12)
    return {"months": len(r), "cagr": round(float(cagr), 4), "vol": round(float(vol), 4),
            "sharpe": round(float(r.mean() * 12 / vol), 2) if vol > 0 else None,
            "sortino": round(float(r.mean() * 12 / downside), 2) if downside > 0 else None,
            "max_drawdown": round(float(dd), 4),
            "calmar": round(float(cagr / abs(dd)), 2) if dd < 0 else None,
            "hit_rate": round(float((r > 0).mean()), 3)}


def run_backtest(panel: pd.DataFrame, rets: pd.DataFrame, blocks: Dict[str, str], env_class: Dict[str, str],
                 p: ModelParams, start: Optional[str] = None, anchors: Tuple[str, str] = ("INDPRO", "CPIAUCSL"),
                 benchmark: Tuple[str, str] = ("US equity", "Intermediate Treasuries"),
                 returns_are: str = "monthly excess returns over 3-month T-bills", panel_at=None,
                 research_challengers=False, vintage_mode: Optional[str] = None) -> Dict:
    """Monthly walk-forward backtest of the macro model: at each month-end the model decides weights from data
    available then, and is credited with the next month's excess returns.

    Args:
        panel: monthly macro panel.
        rets: monthly excess returns by asset.
        blocks, env_class: model configuration (feature blocks, asset environment classes).
        p: model parameters.
        start: first decision month (earlier months are warm-up).
        anchors: sign anchors of the growth and inflation factors (see core.decide).
        benchmark: (equity asset, bond asset) of the 60/40 benchmark.
        returns_are: description of the return basis, reported with the result.

    Returns:
        Monthly rows, weights, forecasts and summary statistics for strategic and tactical portfolios.
    """
    eff_vintage_mode = vintage_mode or ("pit" if panel_at is not None else "revised")
    months = list(rets.index)
    first = pd.Timestamp(start) if start else None
    rows, weights_log, fc, timeline = [], [], [], []
    pit_realized: Dict[pd.Timestamp, Dict[str, Any]] = {}
    w_prev = pd.Series(dtype=float)
    ws_prev = pd.Series(dtype=float)
    if research_challengers:
        from api.model.challengers import Laboratory
        laboratory=Laboratory(p,env_class)
    for t, t_next in zip(months[:-1], months[1:]):
        if first is not None and t < first:
            continue
        decision_panel = panel_at(t) if panel_at is not None else panel
        d = decide(decision_panel, rets, blocks, env_class, t, p, anchors)
        if d is None:
            continue
        w = pd.Series(d.weights, index=d.assets)
        held = [a for a, wt, sw in zip(d.assets, d.weights, d.strategic) if abs(wt) > 1e-8 or abs(sw) > 1e-8]
        missing = [a for a in held if not np.isfinite(rets.loc[t_next, a])]
        missing += [a for a in w_prev.index.union(ws_prev.index) if (abs(w_prev.get(a, 0)) > 1e-8 or abs(ws_prev.get(a, 0)) > 1e-8) and (a not in rets or not np.isfinite(rets.loc[t, a]))]
        if missing:
            return {"available": False, "reason": "Backtest cannot be scored: missing realized returns for held assets; no zero-return substitution was made.",
                    "missing_month": t_next.strftime("%Y-%m"), "missing_assets": sorted(set(missing))}
        r_next = rets.loc[t_next, d.assets].fillna(0.0)  # only unheld assets can be missing
        # turnover vs the previous weights after they drifted through month t
        if not w_prev.empty:
            r_t = rets.loc[t].reindex(w_prev.index).fillna(0.0)
            drifted = w_prev * (1 + r_t) / (1 + float((w_prev * r_t).sum()))
        else:
            drifted = pd.Series(dtype=float)
        all_idx = w.index.union(drifted.index)
        turnover = float((w.reindex(all_idx, fill_value=0) - drifted.reindex(all_idx, fill_value=0)).abs().sum())
        gross = float((w * r_next).sum())
        net = gross - turnover * p.cost_bps / 1e4
        ws = pd.Series(d.strategic, index=d.assets)
        ws_drift=ws_prev
        if not ws_prev.empty:
            prior_returns=rets.loc[t].reindex(ws_prev.index).fillna(0.) # held inputs validated above
            ws_drift=ws_prev*(1+prior_returns)/(1+float((ws_prev*prior_returns).sum()))
        strategic_idx=ws.index.union(ws_drift.index)
        s_turn=float((ws.reindex(strategic_idx,fill_value=0)-ws_drift.reindex(strategic_idx,fill_value=0)).abs().sum())
        strat = float((ws * r_next).sum()) - s_turn * p.cost_bps / 1e4
        # benchmarks on the same assets/month
        avail = [a for a in d.assets if not math.isnan(rets.loc[t_next, a])]
        hist = rets.loc[:t, avail].tail(36)
        iv = 1 / hist.std().replace(0, np.nan)
        iv = (iv / iv.sum()).fillna(0)
        bench_6040 = (0.6 * rets.loc[t_next, benchmark[0]] + 0.4 * rets.loc[t_next, benchmark[1]]
                      if set(benchmark) <= set(avail) else np.nan)
        rows.append({"month": t_next, "model": net, "strategic": strat, "model_gross": gross, "turnover": turnover,
                     "cash": d.cash, "equal_weight": float(rets.loc[t_next, avail].mean()),
                     "risk_parity": float((iv * rets.loc[t_next, avail]).sum()), "sixty_forty": bench_6040,
                     "top_regime": max(d.regime_probs, key=d.regime_probs.get)})
        weights_log.append({"month": t_next.strftime("%Y-%m"), **{a: round(float(x), 4) for a, x in w.items()},
                            "Cash": round(d.cash, 4)})
        timeline.append({"decided": t.strftime("%Y-%m"), "month": t_next.strftime("%Y-%m"),
                         "growth": round(float(d.growth.iloc[-1]), 3), "inflation": round(float(d.inflation.iloc[-1]), 3),
                         "probs": {q: round(v, 3) for q, v in d.regime_probs.items()},
                         "top": max(d.regime_probs, key=d.regime_probs.get),
                         "p_g": round(d.p_growth_up["probability"], 3), "p_i": round(d.p_inflation_up["probability"], 3),
                         "weights": {a: round(float(x), 3) for a, x in w.items() if abs(x) >= 0.0005},
                         "cash": round(d.cash, 3)})
        fc.append({"month": t_next, "p_g": d.p_growth_up["probability"], "base_g": d.p_growth_up["base_rate"],
                   "persist_g": d.p_growth_up.get("persistence"), "persist_i": d.p_inflation_up.get("persistence"),
                   "p_i": d.p_inflation_up["probability"], "base_i": d.p_inflation_up["base_rate"],
                   "probs": d.regime_probs})
        # Record real-time first-observed factor direction at t_next when PIT panel_at is supplied
        if panel_at is not None:
            next_panel = panel_at(t_next)
            g_rt, i_rt, _ = decision_factors(next_panel, blocks, t_next, anchors)
            if not g_rt.empty and not i_rt.empty and t_next in g_rt.index and t_next in i_rt.index:
                gc_rt = g_rt.asfreq("MS").diff(p.momentum_months)
                ic_rt = i_rt.asfreq("MS").diff(p.momentum_months)
                if t_next in gc_rt.index and t_next in ic_rt.index and pd.notna(gc_rt.loc[t_next]) and pd.notna(ic_rt.loc[t_next]):
                    rt_lab = realized_regimes(g_rt, i_rt, p.momentum_months)
                    pit_realized[t_next] = {
                        "yg": float(gc_rt.loc[t_next] > 0),
                        "yi": float(ic_rt.loc[t_next] > 0),
                        "regime": rt_lab.get(t_next),
                    }
        w_prev, ws_prev = w, ws
        if research_challengers:laboratory.observe(d,t,t_next,rets)
    if not rows:
        return {"available": False, "reason": "not enough history to run the model"}
    df = pd.DataFrame(rows).set_index("month")

    # Forecast skill vs realised direction (labels from the final factor history)
    last = decide(panel_at(months[-1]) if panel_at is not None else panel, rets, blocks, env_class, months[-1], p, anchors)
    evaluation_panel=panel_at(months[-1]) if panel_at is not None else panel
    eval_growth,eval_inflation,_=decision_factors(evaluation_panel,blocks,months[-1],anchors)
    skill = {}
    if not eval_growth.empty and not eval_inflation.empty:
        labels = realized_regimes(eval_growth, eval_inflation, p.momentum_months)
        growth, inflation = eval_growth.asfreq("MS"), eval_inflation.asfreq("MS")
        gc, ic = growth.diff(p.momentum_months), inflation.diff(p.momentum_months)
        dg, di = (gc > 0).astype(float).where(gc.notna()), (ic > 0).astype(float).where(ic.notna())
        f = pd.DataFrame(fc).set_index("month")
        f = f[f.index.isin(dg.index)]
        if len(f):
            yg, yi = dg.reindex(f.index).astype(float), di.reindex(f.index).astype(float)
            def _brier(pcol, base, y):
                valid = y.notna() & f[pcol].notna() & f[base].notna()
                y = y[valid]; scored = f.loc[valid]
                if scored.empty:
                    return {"brier": None, "brier_base_rate": None, "skill": None, "accuracy": None, "months_scored": 0}
                bs = float(((scored[pcol] - y) ** 2).mean())
                ref = float(((scored[base] - y) ** 2).mean())
                pers_col = "persist_" + pcol[-1]
                pers = scored[pers_col].astype(float) if pers_col in scored else None
                bp = float(((pers - y) ** 2).mean()) if pers is not None and pers.notna().all() else None
                from api.model.calibration import probability_diagnostics
                return {"reliability": probability_diagnostics(scored[pcol].tolist(), y.tolist(), scored[base].tolist()),
                        "brier": round(bs, 4), "brier_base_rate": round(ref, 4),
                        "skill": round(1 - bs / ref, 3) if ref > 0 else None,
                        "brier_persistence": round(bp, 4) if bp is not None else None,
                        "skill_vs_persistence": round(1 - bs / bp, 3) if bp else None,
                        "persistence_skill": round(1 - bp / ref, 3) if bp is not None and ref > 0 else None,
                        "accuracy": round(float(((scored[pcol] > 0.5) == (y > 0.5)).mean()), 3), "months_scored": int(valid.sum())}
            lab = labels.reindex(f.index)
            hits = [max(pr, key=pr.get) == l for pr, l in zip(f["probs"], lab) if isinstance(l, str)]
            hit = float(np.mean(hits)) if hits else None
            skill = {"growth_direction": _brier("p_g", "base_g", yg),
                     "inflation_direction": _brier("p_i", "base_i", yi),
                     "top_regime_hit_rate": round(hit, 3) if hit is not None else None, "months_scored": len(hits),
                     "vintage_mode": eff_vintage_mode,
                     "target_basis": "Factor labels re-estimated at the final evaluation vintage; not immutable realized GDP/CPI outcomes" if panel_at is not None else "Ex-post revised factor history; not real-time vintage verification"}
            if panel_at is not None and pit_realized:
                yg_pit = pd.Series({m: v["yg"] for m, v in pit_realized.items()}).reindex(f.index)
                yi_pit = pd.Series({m: v["yi"] for m, v in pit_realized.items()}).reindex(f.index)
                lab_pit = pd.Series({m: v["regime"] for m, v in pit_realized.items()}).reindex(f.index)
                hits_pit = [max(pr, key=pr.get) == l for pr, l in zip(f["probs"], lab_pit) if isinstance(l, str)]
                skill["pit_first_observed"] = {
                    "growth_direction": _brier("p_g", "base_g", yg_pit),
                    "inflation_direction": _brier("p_i", "base_i", yi_pit),
                    "top_regime_hit_rate": round(float(np.mean(hits_pit)), 3) if hits_pit else None,
                    "months_scored": len(hits_pit),
                }

    # Timeline, in hindsight: the regime that was realised in each allocated month, and the next 12 months' returns
    realised = realized_regimes(eval_growth, eval_inflation, p.momentum_months) if not eval_growth.empty and not eval_inflation.empty else pd.Series(dtype=object)
    fwd = {}
    for c in ("model", "strategic", "sixty_forty"):
        s_ = df[c]
        fwd[c] = [float((1 + s_.iloc[i:i + 12]).prod() - 1) if i + 12 <= len(s_) and s_.iloc[i:i + 12].notna().all() else None
                  for i in range(len(s_))]
    for i, row in enumerate(timeline):
        lab = realised.get(pd.Timestamp(row["month"] + "-01")) if len(realised) else None
        row["realised"] = lab if isinstance(lab, str) else None
        row["next_12m"] = {k: (round(v[i], 4) if v[i] is not None else None) for k, v in fwd.items()}
    # The live decision: made with the latest month's data for the month ahead. Without it the timeline ended a month
    # early, so "today" showed last month's call while the model's current regime said something else.
    if last is not None and (not timeline or timeline[-1]["decided"] != pd.Timestamp(months[-1]).strftime("%Y-%m")):
        t_last = pd.Timestamp(months[-1])
        timeline.append({"decided": t_last.strftime("%Y-%m"), "month": (t_last + pd.offsets.MonthBegin(1)).strftime("%Y-%m"),
                         "growth": round(float(last.growth.iloc[-1]), 3), "inflation": round(float(last.inflation.iloc[-1]), 3),
                         "probs": {q: round(v, 3) for q, v in last.regime_probs.items()},
                         "top": max(last.regime_probs, key=last.regime_probs.get),
                         "p_g": round(last.p_growth_up["probability"], 3), "p_i": round(last.p_inflation_up["probability"], 3),
                         "weights": {a: round(float(x), 3) for a, x in zip(last.assets, last.weights) if abs(x) >= 0.0005},
                         "cash": round(last.cash, 3), "realised": None, "next_12m": {k: None for k in fwd}, "live": True})

    # Growth of $1 per strategy from its own first month: a benchmark whose assets start later
    # (60/40 needs both legs) is blank before then, not a flat line of zero returns.
    cols = ["model", "strategic", "sixty_forty", "risk_parity", "equal_weight"]
    curve = pd.DataFrame({c: (1 + df[c].fillna(0)).cumprod().where(df[c].notna().cummax()) for c in cols})
    # Does the tactical tilt add value? Paired test on monthly return differences
    # (Sharpe-matched comparison would also be reasonable; this is the simple, transparent one).
    diff = (df["model"] - df["strategic"]).dropna()
    t_stat = float(diff.mean() / (diff.std(ddof=1) / math.sqrt(len(diff)))) if len(diff) > 12 and diff.std() > 0 else None
    tilt = {"mean_monthly_diff": round(float(diff.mean()), 5), "annualised_diff": round(float(diff.mean() * 12), 4),
            "t_stat": round(t_stat, 2) if t_stat is not None else None,
            "significant_5pct": bool(t_stat is not None and abs(t_stat) >= 1.96),
            "tracking_error": round(float(diff.std() * math.sqrt(12)), 4),
            "information_ratio": round(float(diff.mean() * 12 / (diff.std() * math.sqrt(12))), 2) if diff.std() > 0 else None}
    return {
        "available": True,
        **({'research_challengers':laboratory.result(last,eval_growth,eval_inflation)} if research_challengers else {}),
        "start": df.index[0].strftime("%Y-%m"), "end": df.index[-1].strftime("%Y-%m"),
        "stats": {"Tactical (net of costs)": _stats(df["model"]), "Strategic (net of costs)": _stats(df["strategic"]),
                  "60/40": _stats(df["sixty_forty"]),
                  "Risk parity (inverse vol)": _stats(df["risk_parity"]), "Equal weight": _stats(df["equal_weight"])},
        "tactical_vs_strategic": tilt,
        "avg_turnover_monthly": round(float(df["turnover"].mean()), 3),
        "avg_cash": round(float(df["cash"].mean()), 3),
        "forecast_skill": skill,
        "equity_curve": [{"month": m.strftime("%Y-%m"), **{k: (round(float(v), 4) if pd.notna(v) else None) for k, v in row.items()}}
                         for m, row in curve.iterrows()],
        "weights": weights_log[-60:],
        "monthly_returns":[{'month':m.strftime('%Y-%m'),'net':float(r['model'])} for m,r in df.iterrows()],
        "timeline": timeline,
        "returns_are": returns_are,
        "sixty_forty": {"equity": benchmark[0], "bonds": benchmark[1]},
    }
