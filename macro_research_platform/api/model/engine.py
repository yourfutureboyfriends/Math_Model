"""
Systematic macro model — orchestration, persistence and order generation.

run_model(params, economy) produces one reproducible model run for an economy (api/model/economies.py: the US,
the euro area, or the rest of the world): the current economic state (factors, regime probabilities, recession
probability), expected returns, the strategic and tactical portfolios with risk contributions, and the walk-forward
backtest. Every run is stored (model_runs) with its economy and parameters, so any allocation can be traced back to
the exact model state that produced it.

Orders: the US model manages its own sleeve (its ten ETFs, book "Macro Model"); other holdings are never touched.
The euro-area and rest-of-world models are research views — their portfolios are not staged as orders.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import asyncio
import hashlib
import json
import logging
import math
import time
from api.core.freshness import stamp_age
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from api.model.core import ModelParams, decide, risk_contributions, MAX_INPUT_STALE_MONTHS
from api.model.data import ASSETS, build_macro_panel
from api.model.economies import Economy, get as get_economy

logger = logging.getLogger(__name__)

MODEL_VERSION = "1.5"
MODEL_BOOK = "Macro Model"
_CACHE: Dict[str, tuple] = {}
_TTL = 6 * 3600
# A cold run takes minutes (FRED + Yahoo history, then the fit and the backtest). The model
# is monthly, so the last result on disk is served at once after a restart (flagged) while
# one background task recomputes it.
_SNAPSHOT_DIR = __import__("pathlib").Path(__file__).resolve().parents[2] / "data" / "processed" / "live"
_SNAPSHOT_MAX_AGE = 3 * 86400
_REFRESHING: Dict[str, "asyncio.Task"] = {}
_REFRESH_FAILURES: Dict[str, tuple] = {}


def _refresh_finished(key, task):
    try:
        result = task.result()
        reason = result.get("reason", "Model unavailable") if not result.get("available") else None
    except asyncio.CancelledError:
        return
    except Exception as exc:
        reason = str(exc)[:240]
    if reason:
        _REFRESH_FAILURES[key] = (time.time(), reason)
    else:
        _REFRESH_FAILURES.pop(key, None)


def _snapshot_path(key: str):
    return _SNAPSHOT_DIR / f"model_{key}.json"


def _save_snapshot(key: str, result: Dict[str, Any]) -> None:
    try:
        _SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _snapshot_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps({"ts": time.time(), "result": result}, default=str))
        tmp.replace(_snapshot_path(key))
    except Exception as e:
        logger.debug("[model] snapshot save failed: %s", e)


def _load_snapshot(key: str) -> Optional[Dict[str, Any]]:
    try:
        raw = json.loads(_snapshot_path(key).read_text())
    except Exception:
        return None
    if stamp_age(raw.get("ts")) > _SNAPSHOT_MAX_AGE:
        return None
    out = dict(raw["result"])
    if out.get("version") != MODEL_VERSION:
        out["data_quality"] = {"status": "refresh_required", "warnings": ["This saved run predates the current data-quality checks; refreshed results are computing."], "drivers": [], "point_in_time_verified": False}
    out["snapshot"] = {"saved_at": datetime.fromtimestamp(raw["ts"], timezone.utc).strftime("%Y-%m-%dT%H:%M+00:00"),
                       "note": "Last computed run, served while the model refreshes in the background.", "age_seconds": max(0.0, time.time() - float(raw["ts"]))}
    return out


# A non-US input whose latest observation is this many months behind the newest panel month is left out of the
# factors (and reported), so a discontinued or lagging series does not freeze at its mean.
STALE_MONTHS = MAX_INPUT_STALE_MONTHS


def _series_status(e: Economy, raw: Dict[str, pd.Series], panel: pd.DataFrame, as_of=None) -> list:
    """Coverage of each input series: first / last observation, publication lag, and whether it is used."""
    end = pd.Timestamp(as_of) if as_of is not None else panel.dropna(how="all").index.max()
    out = []
    for k, (block, how, lag) in e.series.items():
        s = raw.get(k)
        col = panel.loc[panel.index <= end, k].replace([np.inf, -np.inf], np.nan).dropna() if k in panel else pd.Series(dtype=float)
        last = col.index.max() if not col.empty else None
        behind = (end.year - last.year) * 12 + end.month - last.month if last is not None and end is not None else None
        out.append({"key": k, "label": e.labels.get(k, k), "block": block, "transform": how, "lag_months": lag,
                    "first": s.dropna().index.min().strftime("%Y-%m") if s is not None and not s.dropna().empty else None,
                    "last": s.dropna().index.max().strftime("%Y-%m") if s is not None and not s.dropna().empty else None,
                    "months_behind": behind, "available_month": last.strftime("%Y-%m") if last is not None else None,
                    "latest_transformed": float(col.iloc[-1]) if not col.empty else None,
                    "exclusion_reason": "No transformed observation available by decision month" if last is None else "Stale input" if behind is not None and behind > STALE_MONTHS else None,
                    "used": bool(last is not None and (behind is None or behind <= STALE_MONTHS))})
    return out


def params_hash(p: ModelParams) -> str:
    """Short stable hash of the parameters, identifying a model configuration."""
    return hashlib.sha256(json.dumps(p.__dict__, sort_keys=True).encode()).hexdigest()[:12]


# ── Persistence ──────────────────────────────────────────────────────────────
def _conn():
    # the macro model's run history is market-level, shared by every fund: always the main database
    import sqlite3
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=5)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS model_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, version TEXT, params_hash TEXT,
        params TEXT, as_of TEXT, regime_probs TEXT, strategic TEXT, tactical TEXT,
        backtest_summary TEXT, user TEXT)""")
    if "economy" not in {r[1] for r in c.execute("PRAGMA table_info(model_runs)")}:
        c.execute("ALTER TABLE model_runs ADD COLUMN economy TEXT DEFAULT 'us'")
    return c


def save_run(result: Dict[str, Any], user: str) -> int:
    """Record a model run (economy, parameters, regime probabilities, portfolios, backtest summary) and return its
    id."""
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO model_runs (ts, version, params_hash, params, as_of, regime_probs, strategic, tactical, "
            "backtest_summary, user, economy) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (result["run_at"], MODEL_VERSION, result["params_hash"], json.dumps(result["params"]),
             result["as_of"], json.dumps(result["regime"]["probabilities"]),
             json.dumps(result["portfolios"]["strategic"]["weights"]), json.dumps(result["portfolios"]["tactical"]["weights"]),
             json.dumps({k: result["backtest"].get(k) for k in ("start", "end", "stats", "tactical_vs_strategic")}), user,
             (result.get("economy") or {}).get("id", "us")))
        c.commit()
        return int(cur.lastrowid)


def list_runs(limit: int = 50, economy: Optional[str] = None):
    """The most recent model runs, newest first (one economy's, or all)."""
    with _conn() as c:
        q = ("SELECT id, ts, version, params_hash, as_of, regime_probs, strategic, tactical, user, "
             "COALESCE(economy, 'us') AS economy FROM model_runs")
        args: tuple = ()
        if economy:
            q += " WHERE COALESCE(economy, 'us') = ?"
            args = (economy,)
        rows = c.execute(q + " ORDER BY id DESC LIMIT ?", (*args, int(limit))).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("regime_probs", "strategic", "tactical"):
            d[k] = json.loads(d[k]) if d[k] else None
        out.append(d)
    return out


# ── Run ──────────────────────────────────────────────────────────────────────
def _portfolio_block(assets, w, cov, mu_annual, instruments=None) -> Dict[str, Any]:
    rc = risk_contributions(w, cov)
    vol = math.sqrt(max(w @ cov @ w, 0)) * math.sqrt(12)
    return {
        "weights": {a: round(float(x), 4) for a, x in zip(assets, w)},
        "cash": round(float(1 - w.sum()), 4), "gross": round(float(np.abs(w).sum()), 4), "net": round(float(w.sum()), 4),
        "expected_vol": round(vol, 4),
        "expected_excess_return": round(float(w @ mu_annual), 4),
        "risk_contributions": {a: round(float(x), 4) for a, x in zip(assets, rc)},
        "etfs": {a: (instruments or ASSETS)[a][1] for a in assets},
    }


async def run_model(params: Optional[Dict] = None, user: str = "system", persist: bool = True,
                    force: bool = False, economy: str = "us") -> Dict[str, Any]:
    """Run the macro model for an economy: regime probabilities, strategic and tactical portfolios and the
    walk-forward backtest. Results are cached by economy and parameters; a saved snapshot is served at once while a
    refresh runs in the background.

    Args:
        params: parameter overrides (see ModelParams).
        user: recorded with the run.
        persist: save the run.
        force: recompute even when a cached result exists.
        economy: "us", "ea" (euro area) or "row" (rest of the world).

    Raises:
        LookupError: unknown economy.
    """
    e = get_economy(economy)
    p = ModelParams.from_dict(params)
    key = params_hash(p) if e.id == "us" else f"{e.id}-{params_hash(p)}"     # US keys unchanged (existing snapshots)
    hit = _CACHE.get(key)
    if not force and (not hit or time.time() - hit[0] >= _TTL):
        snap = _load_snapshot(key)
        if snap:
            age = (snap.get("snapshot") or {}).get("age_seconds", _TTL)
            if snap.get("version") == MODEL_VERSION and age < _TTL:
                current = dict(snap); current.pop("snapshot", None); current["cache_source"] = "disk"
                _CACHE[key] = (time.time() - age, current)
                return await run_model(params, user=user, persist=persist, economy=e.id)
            t = _REFRESHING.get(key)
            failure = _REFRESH_FAILURES.get(key)
            if (t is None or t.done()) and (failure is None or time.time() - failure[0] >= 60):
                _REFRESHING[key] = asyncio.get_running_loop().create_task(
                    run_model(params, user=user, persist=persist, force=True, economy=e.id))
                _REFRESHING[key].add_done_callback(lambda task: _refresh_finished(key, task))
            if failure:
                snap.setdefault("snapshot", {})["refresh_error"] = failure[1]
                quality = dict(snap.get("data_quality") or {})
                quality.update(status="refresh_failed", warnings=[*quality.get("warnings", []), "Refresh failed: " + failure[1]])
                snap["data_quality"] = quality
            return snap
    if hit and not force and time.time() - hit[0] < _TTL:
        cached = hit[1]
        if persist and cached.get("available") and not cached.get("run_id"):
            try:   # computed by a preview without saving: record it before anything cites it
                cached["run_id"] = await asyncio.to_thread(save_run, cached, user)
            except Exception as e:
                logger.warning("[model] could not persist run: %s", e)
        return cached

    raw, rets = await e.loader()
    panel = build_macro_panel(raw, e.series)
    if panel.empty or rets.dropna(how="all").empty:
        return {"available": False, "reason": f"no data for the {e.name} model (sources unreachable)",
                "economy": _economy_info(e)}
    rets = rets.replace([np.inf, -np.inf], np.nan).dropna(how="all")
    completed = pd.Timestamp.now(tz="UTC").tz_localize(None).to_period("M").to_timestamp()
    rets = rets.loc[rets.index < completed]
    if rets.empty:
        return {"available": False, "reason": "No completed-month asset returns", "economy": _economy_info(e)}
    as_of = rets.index[-1]
    panel = panel.loc[panel.index <= as_of]
    coverage = _series_status(e, raw, panel, as_of)
    blocks = {k: b for k, b in e.blocks().items() if k in panel}
    d = await asyncio.to_thread(decide, panel, rets, blocks, e.env(), as_of, p, e.anchors)
    if d is None:
        return {"available": False, "reason": "Insufficient usable history or growth/inflation factors are not synchronized to the decision month", "economy": _economy_info(e)}
    from api.model.backtest import run_backtest
    bt = await asyncio.to_thread(run_backtest, panel, rets, blocks, e.env(), p, None, e.anchors, e.benchmark,
                                 f"monthly excess returns in {e.currency} over the {e.cash_label}")

    # Markov-switching recession probability on the growth factor (Hamilton, 1989) — a
    # diagnostic shown alongside, not an input to the allocation.
    ms = await asyncio.to_thread(_markov_switching, d.growth)
    mu_ann = d.exp_bl * 12
    g, i = d.growth.dropna(), d.inflation.dropna()
    result = {
        "available": True, "version": MODEL_VERSION, "economy": _economy_info(e),
        "run_at": datetime.now(timezone.utc).isoformat(), "as_of": as_of.strftime("%Y-%m"),
        "params": p.__dict__, "params_hash": key,
        "state": {
            "growth_factor": round(float(g.iloc[-1]), 3), "growth_change_3m": round(float(g.iloc[-1] - g.iloc[-4]), 3),
            "inflation_factor": round(float(i.iloc[-1]), 3), "inflation_change_3m": round(float(i.iloc[-1] - i.iloc[-4]), 3),
            "factor_as_of": g.index[-1].strftime("%Y-%m"),
            "loadings": d.loadings,
            "history": [{"month": m.strftime("%Y-%m"), "growth": round(float(a), 3), "inflation": round(float(b), 3)}
                        for m, a, b in zip(g.index[-120:], g.iloc[-120:], i.reindex(g.index).iloc[-120:])],
        },
        "regime": {
            "probabilities": {k: round(v, 4) for k, v in d.regime_probs.items()},
            "most_likely": max(d.regime_probs, key=d.regime_probs.get),
            "p_growth_rising": round(d.p_growth_up["probability"], 4),
            "p_inflation_rising": round(d.p_inflation_up["probability"], 4),
            "base_rates": {"growth_rising": round(d.p_growth_up["base_rate"], 3),
                           "inflation_rising": round(d.p_inflation_up["base_rate"], 3)},
            "independence_assumption": not p.use_joint_quadrants,
            "markov_switching": ms,
            "observations_per_regime": d.regime_counts,
        },
        "expected_returns": {
            a: {"model": round(float(m) * 12, 4), "posterior": round(float(b) * 12, 4),
                "prior_implied": round(float(pr) * 12, 4),
                "by_regime": {q: round(float(d.cond_means.loc[a, q]) * 12, 4) for q in d.cond_means.columns}}
            for a, m, b, pr in zip(d.assets, d.exp_model, d.exp_bl,
                                   p.risk_aversion * d.cov @ d.prior)
        },
        "portfolios": {
            "strategic": _portfolio_block(d.assets, d.strategic, d.cov, mu_ann, e.assets),
            "tactical": _portfolio_block(d.assets, d.weights, d.cov, mu_ann, e.assets),
        },
        "backtest": bt,
        "data": {"series": coverage, "sources": e.sources, "stale_after_months": STALE_MONTHS},
        "methodology": {
            "factors": "Diffusion-index growth and inflation factors (Stock & Watson, 2002): first principal "
                       f"component of {sum(1 for b in blocks.values() if b == 'growth')} growth and "
                       f"{sum(1 for b in blocks.values() if b == 'inflation')} inflation series"
                       f"{' across nine economies' if e.id == 'row' else ''}, each shifted by an approximate monthly publication lag (not exact release timestamps).",
            "regimes": "Logistic models of next month's 3-month factor direction; four growth × inflation regime "
                       "probabilities as their product. Markov-switching model (Hamilton, 1989) shown as a diagnostic.",
            "expected_returns": f"Asset excess returns in {e.currency} over the {e.cash_label} by realised regime, "
                                "shrunk toward each asset's mean, weighted by the regime probabilities.",
            "portfolio": "Black–Litterman (prior = environment-balanced portfolio, views = regime-conditional expected "
                         "returns), mean–variance with a volatility target, long-only, per-asset cap. The strategic "
                         "portfolio is the prior alone, scaled to the target.",
            "limitations": e.limitations,
        },
    }
    from api.model.quality import decision_quality
    result["data_quality"] = decision_quality(coverage, d, as_of, rets, anchors=e.anchors)
    result["computed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M+00:00")
    _CACHE[key] = (time.time(), result)
    if result.get("available"):
        await asyncio.to_thread(_save_snapshot, key, result)
    if persist:
        try:
            result["run_id"] = await asyncio.to_thread(save_run, result, user)
        except Exception as e:
            logger.warning("[model] could not persist run: %s", e)
    return result


def _economy_info(e: Economy) -> Dict[str, Any]:
    return {"id": e.id, "name": e.name, "currency": e.currency, "cash": e.cash_label, "tradeable": e.tradeable,
            "benchmark_6040": {"equity": e.benchmark[0], "bonds": e.benchmark[1]}}


async def world_summary(params: Optional[Dict] = None) -> Dict[str, Any]:
    """Every economy's current regime side by side (each run served from its cache or snapshot when available)."""
    from api.model.economies import ECONOMIES

    async def one(eid: str) -> Dict[str, Any]:
        try:
            r = await run_model(params, persist=False, economy=eid)
        except Exception as ex:                                                # noqa: BLE001 — one economy failing is shown, not fatal
            return {"economy": _economy_info(ECONOMIES[eid]), "available": False, "reason": str(ex)[:200]}
        if not r.get("available"):
            return {"economy": r.get("economy") or _economy_info(ECONOMIES[eid]), "available": False, "reason": r.get("reason")}
        tac = r["portfolios"]["tactical"]
        return {"economy": r["economy"], "available": True, "as_of": r["as_of"], "factor_as_of": r["state"]["factor_as_of"],
                "growth_factor": r["state"]["growth_factor"], "growth_change_3m": r["state"]["growth_change_3m"],
                "inflation_factor": r["state"]["inflation_factor"], "inflation_change_3m": r["state"]["inflation_change_3m"],
                "regime": r["regime"]["most_likely"], "probabilities": r["regime"]["probabilities"],
                "p_growth_rising": r["regime"]["p_growth_rising"], "p_inflation_rising": r["regime"]["p_inflation_rising"],
                "p_contraction": (r["regime"].get("markov_switching") or {}).get("p_contraction_regime"),
                "top_weights": sorted(((a, w) for a, w in tac["weights"].items() if abs(w) > 0.005), key=lambda x: -abs(x[1]))[:4],
                "cash": tac["cash"], "snapshot": bool(r.get("snapshot")), "data_quality": r.get("data_quality"), "version": r.get("version")}

    rows = await asyncio.gather(*[one(k) for k in ECONOMIES])
    return {"economies": rows, "computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M+00:00")}


def _markov_switching(growth: pd.Series) -> Dict[str, Any]:
    try:
        import warnings
        from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression
        y = growth.dropna().iloc[-480:].reset_index(drop=True)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = MarkovRegression(y, k_regimes=2, switching_variance=True).fit(disp=False)
        means = [float(res.params[f"const[{k}]"]) for k in range(2)]
        low = int(np.argmin(means))
        filt = np.asarray(res.filtered_marginal_probabilities)
        p_low = float(filt[-1, low])
        trans = np.asarray(res.regime_transition)
        stay_low = float(trans[low, low, 0]) if trans.ndim == 3 else float(trans[low, low])
        return {"p_contraction_regime": round(p_low, 4), "regime_means": [round(m, 3) for m in means],
                "expected_duration_months": round(1 / (1 - stay_low), 1) if stay_low and stay_low < 1 else None,
                "method": "2-state Markov-switching mean/variance on the growth factor (filtered probability)"}
    except Exception as e:
        return {"available": False, "reason": str(e)[:120]}


# ── Orders ───────────────────────────────────────────────────────────────────
async def model_orders(result: Dict[str, Any], which: str, sleeve_capital: Optional[float]) -> Dict[str, Any]:
    """Orders that move the model sleeve (its ETFs only) to the chosen portfolio. US model only.

    Raises:
        ValueError: the result is from a research-only economy (euro area, rest of the world).
    """
    if not (result.get("economy") or {"tradeable": True}).get("tradeable", True):
        raise ValueError("Only the US model has a tradeable sleeve; the euro-area and rest-of-world models are research views.")
    from api import fund_store, portfolio_store
    from api.calculations.rebalance import rebalance_orders
    from api.handlers.market_handler import _fetch_dated_closes_literal
    port = result["portfolios"][which]
    etf_w: Dict[str, float] = {}
    for a, w in port["weights"].items():
        if abs(w) > 1e-6:
            etf_w[port["etfs"][a]] = etf_w.get(port["etfs"][a], 0.0) + w
    universe = {v[1] for v in ASSETS.values()}
    positions = await asyncio.to_thread(portfolio_store.list_positions, None)
    syms = sorted(universe | {str(p["symbol"]).upper() for p in positions})
    closes = await asyncio.gather(*[_fetch_dated_closes_literal(s) for s in syms])
    prices = {s: c[max(c)] for s, c in zip(syms, closes) if c}
    # The sleeve is the "Macro Model" book only: the same ETF held in another (discretionary)
    # book is not the model's to trade.
    # The model's ETFs are US-listed and priced in dollars, while the fund's capital is in its base currency (GBP for
    # Moriah): everything below is in USD — capital converted at today's rate, other books' holdings valued in USD
    # (a London line is in pence) — so a £25,000 sleeve buys £25,000 of ETFs, not $25,000.
    from api.calculations.fx_accounting import usd_per_major
    from api.handlers.portfolio_analytics import _usd_per_unit
    settings = await asyncio.to_thread(fund_store.get_settings)
    base = (settings.get("base_currency") or "USD").upper()
    fx = (await asyncio.to_thread(usd_per_major, base)) if base != "USD" else 1.0
    if not fx:
        raise ValueError(f"No {base}/USD rate available to size the US-listed model sleeve.")
    current: Dict[str, float] = {}
    other_mv = 0.0
    other_by_sym: Dict[str, float] = {}
    for pos in positions:
        s = str(pos["symbol"]).upper()
        if pos.get("book") == MODEL_BOOK:
            current[s] = current.get(s, 0.0) + float(pos["quantity"])
        else:
            unit = (await asyncio.to_thread(_usd_per_unit, s))[1] or 1.0
            mv = abs(float(pos["quantity"]) * float(prices.get(s) or pos.get("avg_cost") or 0)) * unit
            other_mv += mv
            other_by_sym[s] = other_by_sym.get(s, 0.0) + mv
    nav = float(settings.get("capital") or 0) * fx
    basis = "given"
    if sleeve_capital is None:
        # Default: fund NAV not already deployed in other books.
        sleeve_capital = max(0.0, nav - other_mv)
        basis = "fund capital less holdings in other books"
    else:
        sleeve_capital = float(sleeve_capital) * fx                 # entered in the fund's base currency
    # Respect the fund's hard single-name limit (pre-trade compliance would BLOCK above it):
    # the position in each ETF across ALL books stays below it; the excess is held as cash.
    from api.calculations.limits import merge_limits
    limits = merge_limits(await asyncio.to_thread(fund_store.get_limit_overrides))
    hard = float(limits["single_name"]["hard"])
    clipped: Dict[str, Dict[str, float]] = {}
    if nav > 0 and sleeve_capital > 0:
        for sym, w in list(etf_w.items()):
            cap = max(0.0, (hard * 0.98 * nav - other_by_sym.get(sym, 0.0)) / sleeve_capital)
            if abs(w) > cap:
                capped = math.copysign(cap, w)
                clipped[sym] = {"model_weight": round(w, 4), "capped_weight": round(capped, 4)}
                etf_w[sym] = capped
    plan = rebalance_orders(etf_w, sleeve_capital, prices, current)
    holdings = []
    for sym in sorted(universe | set(current)):
        qty = current.get(sym, 0.0)
        px = prices.get(sym)
        val = qty * px if px else None
        holdings.append({"symbol": sym, "quantity": qty, "price": round(px, 2) if px else None,
                         "market_value": round(val, 2) if val is not None else None,
                         "weight": round(val / sleeve_capital, 4) if val is not None and sleeve_capital else None,
                         "target_weight": round(etf_w.get(sym, 0.0), 4)})
    return {**plan, "holdings": holdings, "portfolio": which, "sleeve_capital": round(sleeve_capital, 2), "sleeve_capital_basis": basis,
            "currency": "USD", "base_currency": base, "usd_per_base": round(fx, 6),
            "sleeve_capital_base": round(sleeve_capital / fx, 2),
            "other_books_market_value": round(other_mv, 2), "book": MODEL_BOOK,
            "single_name_limit": hard, "clipped_by_limits": clipped,
            "target_weights": etf_w, "run_id": result.get("run_id"), "as_of": result["as_of"]}
