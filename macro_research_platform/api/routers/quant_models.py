"""
Institutional Econometric, Volatility, Term-Structure & Portfolio Models API Router.

Exposes the platform's upgraded quantitative modeling suite (`api/calculations/quant_models.py`)
and live official-curve Diebold-Li analysis:

  GET  /api/v1/models/catalog          — Complete model catalog, citations & active endpoints
  POST /api/v1/models/har-rv           — Corsi (2009) asymmetric HAR-RV realized volatility forecast
  POST /api/v1/models/gjr-garch-t      — GJR-GARCH(1,1)-t MLE + multi-step fat-tailed Monte Carlo VaR/ES
  POST /api/v1/models/diebold-li       — Dynamic Diebold-Li (2006) yield curve factors, forecasts & roll-down
  GET  /api/v1/models/diebold-li/live  — Live US Treasury curve fitted through Diebold-Li (zero paid feeds)
  POST /api/v1/models/dcc-garch        — Engle (2002) two-step DCC-GARCH(1,1) dynamic correlations
  POST /api/v1/models/mean-cvar        — Rockafellar-Uryasev (2000) exact LP Mean-CVaR optimizer
  POST /api/v1/models/bvar             — Litterman/Minnesota-Prior Bayesian VAR(p), GIRFs & FEVD spillovers
  POST /api/v1/models/kalman-dfm       — Ragged-edge EM-Kalman Dynamic Factor Model with sign anchoring
  POST /api/v1/models/growth-at-risk   — Adrian-Boyarchenko-Giannone (2019) conditional Growth-at-Risk
  POST /api/v1/models/hedge-ensemble   — Adaptive Discounted Hedge / Online BMA ensemble combiner
  POST /api/v1/models/meta-labeling    — López de Prado (2018) Triple-Barrier + Meta-Labeling signal filter
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.calculations import quant_models as qm

router = APIRouter(tags=["quant-models"])


class HarRvIn(BaseModel):
    returns: List[float] = Field(..., min_length=65)
    horizon: int = Field(5, ge=1, le=63)
    ridge_alpha: float = Field(0.01, ge=0.0, le=10.0)


class GjrGarchIn(BaseModel):
    returns: List[float] = Field(..., min_length=80)
    horizon: int = Field(10, ge=1, le=63)
    n_paths: int = Field(2000, ge=400, le=10000)
    seed: int = 42


class DieboldLiIn(BaseModel):
    maturities_yr: List[float] = Field(..., min_length=3)
    yield_history_pct: List[List[float]] = Field(..., min_length=1)
    forecast_horizons_months: List[int] = Field(default_factory=lambda: [1, 3, 6, 12])
    lam: Optional[float] = None


class DccGarchIn(BaseModel):
    returns_matrix: List[List[float]] = Field(..., min_length=80)
    names: Optional[List[str]] = None


class MeanCvarIn(BaseModel):
    returns_matrix: List[List[float]] = Field(..., min_length=30)
    alpha: float = Field(0.95, ge=0.80, le=0.995)
    min_return_annual: Optional[float] = None
    max_weight: float = Field(0.40, gt=0.0, le=1.0)
    names: Optional[List[str]] = None


class BvarIn(BaseModel):
    data_matrix: List[List[float]] = Field(..., min_length=15)
    var_names: List[str] = Field(..., min_length=2)
    lags: int = Field(2, ge=1, le=6)
    horizon: int = Field(6, ge=1, le=24)
    lambda1: float = Field(0.20, gt=0.01, le=5.0)
    lambda2: float = Field(0.50, gt=0.01, le=2.0)


class KalmanDfmIn(BaseModel):
    panel_matrix: List[List[Optional[float]]] = Field(..., min_length=12)
    var_names: Optional[List[str]] = None
    n_factors: int = Field(1, ge=1, le=3)
    max_iter: int = Field(12, ge=1, le=40)


class GrowthAtRiskIn(BaseModel):
    fci: List[float] = Field(..., min_length=25)
    growth_current: List[float] = Field(..., min_length=25)
    growth_future: List[float] = Field(..., min_length=25)
    quantiles: List[float] = Field(default_factory=lambda: [0.05, 0.10, 0.25, 0.50, 0.75, 0.90])
    current_fci: Optional[float] = None
    current_growth: Optional[float] = None


class HedgeEnsembleIn(BaseModel):
    model_names: List[str] = Field(..., min_length=2)
    loss_history: List[List[float]] = Field(..., min_length=1)
    latest_predictions: Optional[List[float]] = None
    eta: float = Field(1.5, gt=0.0, le=20.0)
    discount: float = Field(0.96, ge=0.50, le=1.0)
    min_weight: float = Field(0.02, ge=0.0, le=0.25)


class MetaLabelingIn(BaseModel):
    prices: List[float] = Field(..., min_length=45)
    primary_signals: List[float] = Field(..., min_length=45)
    context_features: Optional[List[List[float]]] = None
    current_features: Optional[List[float]] = None
    primary_side: int = 1
    pt_mult: float = Field(2.0, gt=0.1, le=10.0)
    sl_mult: float = Field(1.5, gt=0.1, le=10.0)
    max_horizon: int = Field(20, ge=2, le=126)


def _run_or_400(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/v1/models/catalog")
async def models_catalog() -> Dict[str, Any]:
    """Full inventory of institutional econometric, volatility, term-structure, portfolio & small-N neural models."""
    return {
        "suite": "Institutional Quantitative Models v2",
        "models": [
            {
                "id": "har_rv",
                "name": "HAR-RV Asymmetric Volatility",
                "citation": "Corsi (2009); Patton & Sheppard (2015)",
                "endpoint": "POST /api/v1/models/har-rv",
                "domain": "volatility",
            },
            {
                "id": "gjr_garch_t",
                "name": "GJR-GARCH(1,1)-t Fat-Tail Simulation",
                "citation": "Glosten, Jagannathan & Runkle (1993)",
                "endpoint": "POST /api/v1/models/gjr-garch-t",
                "domain": "volatility_risk",
            },
            {
                "id": "diebold_li",
                "name": "Dynamic Diebold-Li State-Space Yield Curve",
                "citation": "Diebold & Li (2006), J. Econometrics",
                "endpoint": "GET /api/v1/models/diebold-li/live",
                "domain": "rates_term_structure",
            },
            {
                "id": "dcc_garch",
                "name": "DCC-GARCH(1,1) Dynamic Correlations",
                "citation": "Engle (2002), JBES",
                "endpoint": "POST /api/v1/models/dcc-garch",
                "domain": "covariance_risk",
            },
            {
                "id": "mean_cvar",
                "name": "Rockafellar-Uryasev Mean-CVaR LP Optimizer",
                "citation": "Rockafellar & Uryasev (2000), J. Risk",
                "endpoint": "POST /api/v1/models/mean-cvar",
                "domain": "portfolio_construction",
            },
            {
                "id": "minnesota_bvar",
                "name": "Minnesota-Prior Bayesian VAR + GIRF/FEVD",
                "citation": "Litterman (1986); Pesaran & Shin (1998)",
                "endpoint": "POST /api/v1/models/bvar",
                "domain": "macro_spillovers",
            },
            {
                "id": "kalman_dfm",
                "name": "EM-Kalman Ragged-Edge Dynamic Factor Model",
                "citation": "Giannone, Reichlin & Small (2008), JME",
                "endpoint": "POST /api/v1/models/kalman-dfm",
                "domain": "macro_nowcasting",
            },
            {
                "id": "growth_at_risk",
                "name": "Growth-at-Risk Quantile Regression",
                "citation": "Adrian, Boyarchenko & Giannone (2019), AER",
                "endpoint": "POST /api/v1/models/growth-at-risk",
                "domain": "macro_tail_risk",
            },
            {
                "id": "discounted_hedge_bma",
                "name": "Adaptive Discounted Hedge / Online BMA",
                "citation": "Cesa-Bianchi & Lugosi (2006); Raftery et al. (2010)",
                "endpoint": "POST /api/v1/models/hedge-ensemble",
                "domain": "ensemble_meta_learning",
            },
            {
                "id": "meta_labeling",
                "name": "Triple-Barrier + Meta-Labeling Filter",
                "citation": "López de Prado (2018), AFML Ch. 3",
                "endpoint": "POST /api/v1/models/meta-labeling",
                "domain": "alpha_signal_filtering",
            },
            {
                "id": "small_n_neural",
                "name": "DLinear & PatchTST Small-N Neural Baselines",
                "citation": "Zeng et al. (AAAI 2023); Nie et al. (ICLR 2023)",
                "endpoint": "GET /api/v1/ml/institutional/capabilities",
                "domain": "deep_learning",
            },
        ],
    }


@router.post("/api/v1/models/har-rv")
async def post_har_rv(body: HarRvIn) -> Dict[str, Any]:
    return _run_or_400(qm.fit_har_rv, body.returns, horizon=body.horizon, ridge_alpha=body.ridge_alpha)


@router.post("/api/v1/models/gjr-garch-t")
async def post_gjr_garch_t(body: GjrGarchIn) -> Dict[str, Any]:
    return await asyncio.to_thread(
        _run_or_400, qm.fit_gjr_garch_t, body.returns, horizon=body.horizon, n_paths=body.n_paths, seed=body.seed
    )


@router.post("/api/v1/models/diebold-li")
async def post_diebold_li(body: DieboldLiIn) -> Dict[str, Any]:
    return _run_or_400(
        qm.fit_diebold_li_curve,
        body.maturities_yr,
        body.yield_history_pct,
        forecast_horizons_months=body.forecast_horizons_months,
        lam=body.lam,
    )


@router.get("/api/v1/models/diebold-li/live")
async def get_diebold_li_live() -> Dict[str, Any]:
    """Fit Dynamic Diebold-Li (2006) directly on live official US Treasury daily par yields (zero paid feeds)."""
    from api.providers import official_rates_credit_feeds as feeds

    def _work() -> Dict[str, Any]:
        raw = feeds.fetch_us_treasury_curve(curve_type="par")
        if not raw.get("available"):
            return {"available": False, "error": raw.get("error", "US Treasury official par curve unreachable")}
        tenor_map = [
            ("3 Mo", 0.25), ("6 Mo", 0.5), ("1 Yr", 1.0), ("2 Yr", 2.0),
            ("3 Yr", 3.0), ("5 Yr", 5.0), ("7 Yr", 7.0), ("10 Yr", 10.0),
            ("20 Yr", 20.0), ("30 Yr", 30.0),
        ]
        # Prefer historical rows when returned, else latest curve snapshot
        history_rows = raw.get("history") or []
        maturities: List[float] = []
        yield_matrix: List[List[float]] = []

        if isinstance(history_rows, list) and len(history_rows) >= 6:
            valid_keys = [
                (k, yr) for k, yr in tenor_map
                if all(isinstance(row.get(k), (int, float)) for row in history_rows[-24:])
            ]
            if len(valid_keys) >= 4:
                maturities = [yr for _, yr in valid_keys]
                yield_matrix = [[float(row[k]) for k, _ in valid_keys] for row in history_rows[-24:]]

        if not yield_matrix:
            curve_dict = raw.get("curve_pct") or raw.get("yields_pct") or {}
            # Map float/str tenor keys cleanly
            pts: List[tuple[float, float]] = []
            for k, v in curve_dict.items():
                if v is None:
                    continue
                try:
                    yr = float(str(k).lower().replace("y", "").replace("yr", "").strip())
                    pts.append((yr, float(v)))
                except ValueError:
                    for lbl, yr in tenor_map:
                        if str(k).strip().lower() == lbl.lower():
                            pts.append((yr, float(v)))
                            break
            pts.sort(key=lambda x: x[0])
            if len(pts) < 3:
                return {"available": False, "error": "Insufficient Treasury curve tenors for Diebold-Li fit"}
            maturities = [p[0] for p in pts]
            yield_matrix = [[p[1] for p in pts]]

        fitted = qm.fit_diebold_li_curve(maturities, yield_matrix, forecast_horizons_months=(1, 3, 6, 12))
        return {
            "available": True,
            "source": "US Treasury Official Par Curve (home.treasury.gov)",
            "as_of": raw.get("as_of"),
            **fitted,
        }

    return await asyncio.to_thread(_work)


@router.post("/api/v1/models/dcc-garch")
async def post_dcc_garch(body: DccGarchIn) -> Dict[str, Any]:
    return await asyncio.to_thread(_run_or_400, qm.fit_dcc_garch, body.returns_matrix, names=body.names)


@router.post("/api/v1/models/mean-cvar")
async def post_mean_cvar(body: MeanCvarIn) -> Dict[str, Any]:
    return _run_or_400(
        qm.optimize_mean_cvar,
        body.returns_matrix,
        alpha=body.alpha,
        min_return_annual=body.min_return_annual,
        max_weight=body.max_weight,
        names=body.names,
    )


@router.post("/api/v1/models/bvar")
async def post_bvar(body: BvarIn) -> Dict[str, Any]:
    return _run_or_400(
        qm.fit_minnesota_bvar,
        body.data_matrix,
        body.var_names,
        lags=body.lags,
        horizon=body.horizon,
        lambda1=body.lambda1,
        lambda2=body.lambda2,
    )


@router.post("/api/v1/models/kalman-dfm")
async def post_kalman_dfm(body: KalmanDfmIn) -> Dict[str, Any]:
    matrix = [[float("nan") if v is None else float(v) for v in row] for row in body.panel_matrix]
    return _run_or_400(qm.fit_kalman_dfm, matrix, var_names=body.var_names, n_factors=body.n_factors, max_iter=body.max_iter)


@router.post("/api/v1/models/growth-at-risk")
async def post_growth_at_risk(body: GrowthAtRiskIn) -> Dict[str, Any]:
    return _run_or_400(
        qm.fit_growth_at_risk,
        body.fci,
        body.growth_current,
        body.growth_future,
        quantiles=body.quantiles,
        current_fci=body.current_fci,
        current_growth=body.current_growth,
    )


@router.post("/api/v1/models/hedge-ensemble")
async def post_hedge_ensemble(body: HedgeEnsembleIn) -> Dict[str, Any]:
    def _work() -> Dict[str, Any]:
        ens = qm.DiscountedHedgeEnsemble(
            body.model_names, eta=body.eta, discount=body.discount, min_weight=body.min_weight
        )
        for row in body.loss_history:
            ens.update(row)
        out: Dict[str, Any] = {
            "model": "Discounted-Hedge-BMA",
            "steps": ens.steps,
            "weights": ens.weight_map(),
            "discounted_cum_loss": {body.model_names[i]: round(float(ens.cum_loss[i]), 5) for i in range(len(body.model_names))},
        }
        if body.latest_predictions is not None and len(body.latest_predictions) == len(body.model_names):
            out["blended_prediction"] = round(ens.predict(body.latest_predictions), 5)
        return out

    return _run_or_400(_work)


@router.post("/api/v1/models/meta-labeling")
async def post_meta_labeling(body: MetaLabelingIn) -> Dict[str, Any]:
    def _work() -> Dict[str, Any]:
        tb = qm.triple_barrier_labels(
            body.prices,
            body.primary_signals,
            pt_mult=body.pt_mult,
            sl_mult=body.sl_mult,
            max_horizon=body.max_horizon,
        )
        out: Dict[str, Any] = {"triple_barrier": tb}
        if body.context_features is not None and body.current_features is not None and tb["records"]:
            feats = [body.context_features[r["index"]] for r in tb["records"] if r["index"] < len(body.context_features)]
            labels = [r["meta_label"] for r in tb["records"] if r["index"] < len(body.context_features)]
            if len(feats) >= 15:
                out["meta_filter"] = qm.fit_meta_labeling_filter(
                    feats, labels, body.current_features, primary_side=body.primary_side
                )
        return out

    return _run_or_400(_work)
