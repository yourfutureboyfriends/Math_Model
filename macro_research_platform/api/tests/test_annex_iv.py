"""AIFMD Annex IV draft (api/annex_iv.py): exposures, concentrations, geography by listing, investor concentration,
portfolio and investor liquidity periods, leverage and the gaps; prepare after the period, compliance approves (not
the preparer) and the return is frozen."""
from datetime import date

import pytest

from api import annex_iv as ax
from api.tests.test_oms_http import env  # noqa: F401

POS = [{"symbol": "AAPL", "quantity": 1000, "market_value": 400_000, "asset_class": "Equity"},
       {"symbol": "SAP.DE", "quantity": 1000, "market_value": 200_000, "asset_class": "Equity"},
       {"symbol": "IGLT.L", "quantity": 10_000, "market_value": 150_000, "asset_class": "Government bonds"},
       {"symbol": "SMALL.L", "quantity": 200_000, "market_value": 100_000, "asset_class": None},
       {"symbol": "GBPUSD=X", "quantity": 1, "market_value": 50_000, "asset_class": "FX"}]
ADV = {"AAPL": 50_000_000, "SAP.DE": 2_000_000, "IGLT.L": 500_000, "SMALL.L": 20_000}      # SMALL.L: 200k / 4k = 50 days
INV = [{"name": f"LP{i}", "balance": b} for i, b in enumerate([500, 300, 100, 50, 30, 20])]


def test_periods_and_regions():
    assert ax.period_end("2026") == date(2026, 12, 31) and ax.period_end("2026-H1") == date(2026, 6, 30)
    assert ax.period_end("2026-Q3") == date(2026, 9, 30)
    with pytest.raises(ValueError):
        ax.period_end("2026-M1")
    assert (ax.region("AAPL"), ax.region("SAP.DE"), ax.region("IGLT.L"), ax.region("7203.T"), ax.region("2222.SR")) == \
        ("North America", "EEA", "Europe (non-EEA)", "Asia and Pacific", "Middle East")
    assert ax.region("GBPUSD=X") is None


def test_compiled_return():
    r = ax.compile_return("2026", {"name": "Moriah", "currency": "GBP"}, POS, cash=100_000, nav=1_000_000, adv=ADV, balances=INV)
    assert r["identification"]["aum"] == 900_000 and r["leverage"] == {"gross": 0.9, "commitment": 0.9}
    assert r["principal_exposures"][0] == {"symbol": "AAPL", "position": "long", "value": 400_000, "pct_nav": 0.4}
    assert [c["asset_class"] for c in r["concentrations"]][:2] == ["Equity", "Government bonds"]
    geo = {g["region"]: g["pct_nav"] for g in r["geography"]}
    assert geo == {"North America": 0.4, "EEA": 0.2, "Europe (non-EEA)": 0.25}       # IGLT + SMALL listed in London
    assert r["investors"] == {"count": 6, "top5_share": 0.98}
    liq = {b["period"]: b["pct"] for b in r["portfolio_liquidity"]}
    assert liq["≤ 1 day"] == pytest.approx((100_000 + 400_000 + 200_000 + 150_000 + 50_000 + 100_000 / 50) / 1_000_000, abs=1e-4)
    assert liq["31–90 days"] == pytest.approx(100_000 * (1 - 30 / 50) / 1_000_000, abs=1e-4)
    assert sum(liq.values()) == pytest.approx(1.0)
    inv = {b["period"]: b["pct"] for b in r["investor_liquidity"]}
    assert inv["8–30 days"] == 1.0 and sum(inv.values()) == 1.0
    assert any("no asset class" in g for g in r["gaps"]) and any("GBPUSD=X" in g for g in r["gaps"])
    assert any("commitment method equals the gross" in g for g in r["gaps"])
    none = ax.compile_return("2026", {"name": "X", "currency": "GBP"}, [], 25_000, 25_000, {}, [])
    assert none["investors"]["top5_share"] is None and any("No investors" in g for g in none["gaps"])


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    ax._ready.clear()
    yield p
    ax._ready.clear()


def test_prepare_and_approve(fund_db):
    data = {"period": "2026-Q3"}
    with pytest.raises(ValueError, match="after the period"):
        ax.prepare("2026-Q4", "pm1", data, today=date(2026, 12, 31))
    r = ax.prepare("2026-Q3", "pm1", data, today=date(2026, 11, 30))
    assert r["status"] == "draft"
    with pytest.raises(PermissionError):
        ax.approve("2026-Q3", "pm1", "checked")
    with pytest.raises(ValueError, match="note what was checked"):
        ax.approve("2026-Q3", "cco", " ")
    assert ax.approve("2026-Q3", "cco", "Checked against the FCA form; gaps noted")["status"] == "approved"
    with pytest.raises(ValueError, match="already approved"):
        ax.prepare("2026-Q3", "pm1", data, today=date(2026, 11, 30))
    assert ax.listing()[0]["approved_by"] == "cco"


def test_routes(env, monkeypatch):                                                  # noqa: F811
    c, _ = env
    ax._ready.clear()
    from api.routers import annex_iv as rt

    async def fake(period):
        return ax.compile_return(period, {"name": "Moriah", "currency": "GBP"}, POS, 100_000, 1_000_000, ADV, INV)
    monkeypatch.setattr(rt, "_compile", fake)
    assert c["analyst"].get("/api/v1/regulatory/annex-iv").status_code == 403
    o = c["pm"].get("/api/v1/regulatory/annex-iv").json()
    assert o["returns"] == [] and o["preview"]["identification"]["fund"] == "Moriah"
    assert c["pm"].post("/api/v1/regulatory/annex-iv/2026-Q3/prepare").json()["status"] == "draft"
    assert c["pm"].post("/api/v1/regulatory/annex-iv/2026-Q3/approve", json={"note": "x"}).status_code == 403
    assert c["risk"].post("/api/v1/regulatory/annex-iv/2026-Q3/approve", json={"note": "Checked"}).json()["status"] == "approved"
    assert c["pm"].get("/api/v1/regulatory/annex-iv/2026-Q3").json()["data"]["leverage"]["gross"] == 0.9
    assert c["pm"].get("/api/v1/regulatory/annex-iv/2025-Q1").status_code == 404
