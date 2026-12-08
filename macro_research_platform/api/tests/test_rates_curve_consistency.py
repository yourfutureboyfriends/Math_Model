"""The US curve's spreads must come from the same single-date points the chart shows.

Offline and deterministic: FRED, Yahoo and the credit-spread feed are replaced by a small fixture in which the
tenors publish on different days (the 10Y and 30Y have a newer print than the 2Y) — the situation that once put a
day's 10Y move into the 2s10s spread. The live-endpoint version of this check is
`regression/test_consistency_scan.py::test_spreads_same_date` (marked `network`).
"""
import asyncio

import pytest

from api.handlers.dashboard_sections import US_TENORS
from api.handlers.macro_inputs import DatedSeries

OLD, COMMON, NEWER = "2026-11-10", "2026-11-11", "2026-11-12"
BASE = {"DGS1MO": 4.50, "DGS3MO": 4.45, "DGS6MO": 4.35, "DGS1": 4.20, "DGS2": 4.05, "DGS3": 4.00, "DGS5": 4.02,
        "DGS7": 4.10, "DGS10": 4.25, "DGS20": 4.55, "DGS30": 4.60}


def _fred():
    out = {}
    for _, sid in US_TENORS:
        obs = {OLD: BASE[sid] - 0.03, COMMON: BASE[sid]}
        if sid in ("DGS10", "DGS30"):
            obs[NEWER] = BASE[sid] + 0.20        # published a day ahead of the rest of the curve
        out[sid] = DatedSeries.from_mapping(sid, obs)
    return out


@pytest.fixture
def rates(monkeypatch):
    from api.handlers import macro_inputs, market_handler

    fred = _fred()

    async def load_fred_series(ids, *a, **k):
        return {sid: fred.get(sid, DatedSeries(sid)) for sid in ids}

    async def load_inputs():
        return {"dgs10": fred["DGS10"], "dgs2": fred["DGS2"], "dgs3mo": fred["DGS3MO"],
                "dff": DatedSeries.from_mapping("DFF", {OLD: 4.33, COMMON: 4.33})}

    class _NoYahoo:
        async def fetch_latest_async(self, _keys):
            return type("R", (), {"success": False, "data": None})()

    async def no_credit(name, *_a, **_k):
        return {"name": name, "spreadBps": None}

    monkeypatch.setattr(macro_inputs, "load_fred_series", load_fred_series)
    monkeypatch.setattr(macro_inputs, "load_macro_inputs", load_inputs)
    monkeypatch.setattr(market_handler, "_yahoo_provider", _NoYahoo())
    monkeypatch.setattr(market_handler, "_credit_spread", no_credit)

    def no_official_curves():                       # hermetic: no issuer is contacted (OECD fallback is used)
        raise RuntimeError("offline")
    monkeypatch.setattr("api.marketdata.curves.curves", no_official_curves)
    monkeypatch.setattr(market_handler, "_official_build", None)
    return asyncio.run(market_handler.get_rates_data())


def test_spreads_use_the_curve_date_not_each_series_latest(rates):
    us = rates["yieldCurves"]["US"]
    pts = {p["tenor"]: p["yield"] for p in us["points"]}
    assert us["asOf"] == {"spreads": COMMON}                    # the latest date every tenor has
    assert pts[10.0] == pytest.approx(BASE["DGS10"]) and pts[2.0] == pytest.approx(BASE["DGS2"])
    assert us["spread2s10s"] / 100 == pytest.approx(pts[10.0] - pts[2.0], abs=1e-9)
    assert us["spread3m10y"] / 100 == pytest.approx(pts[10.0] - pts[0.25], abs=1e-9)
    # the 10Y's newer print (4.45 on NEWER) must not leak into the spread
    assert us["spread2s10s"] == pytest.approx((BASE["DGS10"] - BASE["DGS2"]) * 100)
