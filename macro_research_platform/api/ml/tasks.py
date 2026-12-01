"""
ML tasks: the forecasting questions the engine answers, each tied to a decision on the platform.

A task is a binary question about the future, its inputs (from api/ml/features.py), and how long after the forecast
the answer is known (`known_after`, months) — training only ever uses months whose answer was known by then.
Inputs are chosen per task from the economics of the question (fixed, not searched).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import numpy as np


@dataclass(frozen=True)
class Task:
    name: str
    title: str
    question: str
    used_for: str
    features: List[str]
    known_after: int
    target: Callable[[], Dict[str, int]]
    start_year: int = 1985
    notes: List[str] = field(default_factory=list)


# ── targets ───────────────────────────────────────────────────────────────────
def _recession() -> Dict[str, int]:
    from api.models_ml import recession_ensemble as R
    data, _ = R._inputs()
    return {r["month"]: int(r["y"]) for r in (data or {}).get("rows", []) if r.get("y") is not None}


def _spx_fall_6m() -> Dict[str, int]:
    """1 if the S&P 500 closes 10%+ below the month's first close at any point in the next six months."""
    from api.ml.features import _yahoo_daily
    spx = _yahoo_daily("^GSPC")
    out: Dict[str, int] = {}
    months = sorted({d.strftime("%Y-%m") for d in spx.index})
    for m in months:
        y, mo = map(int, m.split("-"))
        start = spx[spx.index >= f"{m}-01"]
        if start.empty:
            continue
        end_y, end_m = y + (mo - 1 + 6) // 12, (mo - 1 + 6) % 12 + 1
        window = start[start.index < f"{end_y}-{end_m:02d}-01"]
        if window.empty or window.index[-1] < start.index[0]:
            continue
        if spx.index[-1] < np.datetime64(f"{end_y}-{end_m:02d}-01"):
            continue                                              # the six months are not over yet
        out[m] = int(window.min() <= 0.9 * start.iloc[0])
    return out


def _fred_up(series_id: str, horizon: int, transform=None) -> Dict[str, int]:
    """1 if the series' monthly value is higher `horizon` months later."""
    from api.ml.features import _fred_monthly
    s = _fred_monthly(series_id)
    if transform:
        s = transform(s)
    fut = s.shift(-horizon)
    return {d.strftime("%Y-%m"): int(f > v) for d, v, f in zip(s.index, s.values, fut.values)
            if np.isfinite(v) and np.isfinite(f)}


def _fred_down(series_id: str, horizon: int) -> Dict[str, int]:
    """1 if the series' monthly value is lower `horizon` months later."""
    return {m: 1 - v for m, v in _fred_up(series_id, horizon).items()}


def _housing_down_6m() -> Dict[str, int]:
    """1 if the 3-month average of housing starts is lower six months later (one month is too noisy to call)."""
    from api.ml.features import _fred_monthly
    s = _fred_monthly("HOUST").rolling(3).mean()
    fut = s.shift(-6)
    return {d.strftime("%Y-%m"): int(f < v) for d, v, f in zip(s.index, s.values, fut.values)
            if np.isfinite(v) and np.isfinite(f)}


def _fed_cut_6m() -> Dict[str, int]:
    """1 if the monthly average fed funds rate six months later is at least 20bp lower."""
    from api.ml.features import _fred_monthly
    s = _fred_monthly("FEDFUNDS")
    fut = s.shift(-6)
    return {d.strftime("%Y-%m"): int(f <= v - 0.20) for d, v, f in zip(s.index, s.values, fut.values)
            if np.isfinite(v) and np.isfinite(f)}


TASKS: Dict[str, Task] = {t.name: t for t in [
    Task("recession_12m", "US recession within 12 months", "Will an NBER recession be under way at any point in the next 12 months?",
         "Recession risk on the desk; the headline model's challenger",
         ["ts", "ntfs", "ebp", "pay6", "spx6", "unemp_d6", "baa"], known_after=24, target=_recession,
         notes=["Answer known 12 months later plus the NBER's announcement lag (≈12 months)."]),
    Task("spx_drawdown_6m", "S&P 500 falls 10%+ within 6 months", "Will the S&P 500 close 10% or more below today's level within six months?",
         "Equity risk sizing and the desk's drawdown warning",
         ["spx6", "spx_vol3", "ts", "ebp", "baa", "ff", "unemp_d6", "sent_d6"], known_after=7, target=_spx_fall_6m),
    Task("yields_up_3m", "10Y yield higher in 3 months", "Will the 10-year Treasury yield be higher in three months?",
         "The playbook's duration call (short duration if likely)",
         ["y10_d3", "ts", "ff", "cpi_yoy", "cpi_d3", "unemp_d6", "spx6", "usd6"], known_after=4,
         target=lambda: _fred_up("GS10", 3)),
    Task("inflation_up_3m", "CPI inflation higher in 3 months", "Will year-on-year CPI inflation be higher in three months?",
         "The inflation axis and the commodity call",
         ["cpi_yoy", "cpi_d3", "oil6", "usd6", "unemp_d6", "pay6", "y10_d3", "cpi_base", "cpi_mom3"], known_after=5,
         target=lambda: _fred_up("CPIAUCSL", 3, lambda m: (m / m.shift(12) - 1) * 100),
         notes=["Base effects: whether y/y inflation rises is largely the latest monthly pace against the monthly changes "
                "about to leave the 12-month window (cpi_mom3, cpi_base). Adding them lifted the logistic model's walk-forward "
                "skill from +0.005 to +0.21 (Nov 2026)."]),
    Task("oil_up_3m", "Oil higher in 3 months", "Will WTI crude be higher in three months?",
         "The commodity call",
         ["oil6", "usd6", "cpi_d3", "pay6", "spx6", "ts"], known_after=4, target=lambda: _fred_up("WTISPLC", 3)),
    Task("unemployment_up_6m", "Unemployment higher in 6 months", "Will the unemployment rate be higher in six months?",
         "Labour-market turn; early recession warning",
         ["unemp_d6", "pay6", "ts", "ebp", "spx6", "sent_d6"], known_after=7, target=lambda: _fred_up("UNRATE", 6)),
    Task("fed_cut_6m", "Fed cut within 6 months", "Will the fed funds rate be at least 20bp lower in six months?",
         "Duration and front-end positioning; the policy leg of the regime playbook",
         ["y2_ff_room", "cut_room", "unemp_d6", "ebp"], known_after=7, target=_fed_cut_6m,
         notes=["Monthly average effective fed funds rate (FRED FEDFUNDS), 6 months ahead vs this month; 20bp so that drift "
                "inside the target range does not count.",
                "Inputs keep the zero floor in view: an inverted 2Y counts only when funds are above 0.5%. Four input sets "
                "were compared on the walk-forward before this one was fixed (Nov 2026)."]),
    Task("indpro_down_6m", "Industrial production lower in 6 months", "Will industrial production be lower in six months?",
         "The growth leg of the regime call; cyclical exposure",
         ["ts", "ntfs", "ebp", "pay6", "spx6", "sent_d6", "unemp_d6", "oil6"], known_after=8,
         target=lambda: _fred_down("INDPRO", 6),
         notes=["FRED INDPRO as revised today (not first-published values)."]),
    Task("housing_down_6m", "Housing starts lower in 6 months",
         "Will housing starts (3-month average) be lower in six months?",
         "Housing and rate-sensitive cyclical exposure; the growth leg of the regime call",
         ["mort_d6", "mort_gap", "ts", "sent_d6"], known_after=8, target=_housing_down_6m,
         notes=["Inputs chosen on a walk-forward test (Dec 2026): the 6-month change in the 30-year mortgage rate alone "
                "ranked downturns at 0.62–0.67 AUROC in each era since 1985; with its 3-year gap, the curve and "
                "sentiment, 0.65 overall and above the base rate in every era; the engine's walk-forward champion scored "
                "+9% skill against the base rate (+16%, +9%, +3% by era). FRED HOUST as revised today."]),
]}


def get(name: str) -> Optional[Task]:
    return TASKS.get(name)
