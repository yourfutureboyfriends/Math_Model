"""Liquidity stress test (api/liquidity_stress.py): assets sold at 20% of volume (halved in stress) against the largest
investors' and flat redemptions within the monthly dealing horizon; recorded runs."""
import pytest

from api import liquidity_stress as ls
from api.tests.test_oms_http import env  # noqa: F401

POS = [{"symbol": "CSPX.L", "quantity": 1000, "market_value": 500_000},       # 1,000 / (20% × 100,000) = 0.05 days
       {"symbol": "SMALL.L", "quantity": 210_000, "market_value": 300_000},   # 210,000 / (20% × 10,000) = 105 days
       {"symbol": "GBPUSD=X", "quantity": 1, "market_value": 50_000},         # no exchange volume: a day
       {"symbol": "NOVOL.L", "quantity": 10, "market_value": 50_000},         # no data: unsellable
       {"symbol": "SHORT.L", "quantity": -10, "market_value": -20_000}]
ADV = {"CSPX.L": 100_000, "SMALL.L": 10_000, "NOVOL.L": None}


def test_asset_profile():
    p = ls.asset_profile(POS, cash=100_000, nav=1_000_000, adv=ADV)
    b = p["buckets"]
    assert b["1 day"]["value"] == pytest.approx(100_000 + 500_000 + 50_000 + 300_000 / 105)
    assert b["1 month"]["value"] == pytest.approx(100_000 + 500_000 + 50_000 + 300_000 * 21 / 105)
    assert b["1 quarter"]["pct_nav"] == pytest.approx((650_000 + 300_000 * 63 / 105) / 1e6, abs=1e-4)
    assert p["unknown_volume"] == ["NOVOL.L"] and p["shorts"] == ["SHORT.L"]
    s = ls.asset_profile(POS, cash=100_000, nav=1_000_000, adv=ADV, volume_factor=0.5)
    assert s["buckets"]["1 month"]["value"] == pytest.approx(650_000 + 300_000 * 21 / 210)   # half the volume: twice the days


def test_scenarios_and_coverage():
    inv = [{"name": "Seed LP", "balance": 600_000}, {"name": "B", "balance": 300_000}, {"name": "C", "balance": 100_000},
           {"name": "Gone", "balance": 0}]
    sc = ls.scenarios(inv, nav=1_000_000)
    assert [s["name"] for s in sc] == ["Largest investor redeems (Seed LP)", "Three largest investors redeem",
                                      "10% of NAV redeemed", "25% of NAV redeemed"]
    assert [s["amount"] for s in sc] == [600_000, 1_000_000, 100_000, 250_000]
    r = ls.run(POS, 100_000, 1_000_000, ADV, inv)
    avail = 650_000 + 300_000 * 21 / 210                                          # stressed, within a month
    by = {s["name"]: s for s in r["scenarios"]}
    assert by["10% of NAV redeemed"]["status"] == "OK" and by["10% of NAV redeemed"]["coverage_stressed"] == pytest.approx(avail / 100_000, abs=0.01)
    assert by["Largest investor redeems (Seed LP)"]["status"] == "WARN"           # 680k / 600k = 1.13
    assert by["Three largest investors redeem"]["status"] == "FAIL" and r["overall"] == "FAIL"
    assert [s["name"] for s in ls.scenarios([], 1e6)] == ["10% of NAV redeemed", "25% of NAV redeemed"]   # no register


def test_record_and_routes(env, monkeypatch):                                       # noqa: F811
    c, _ = env
    ls._ready.clear()
    from api.routers import liquidity_stress as rt

    async def fake():
        return ls.run(POS, 100_000, 1_000_000, ADV, [{"name": "Seed LP", "balance": 600_000}])
    monkeypatch.setattr(rt, "_current", fake)
    assert c["analyst"].get("/api/v1/risk/liquidity-stress").status_code == 403      # investor names: PM and compliance
    r = c["pm"].get("/api/v1/risk/liquidity-stress").json()
    assert r["scenarios"][0]["name"].startswith("Largest investor") and r["history"] == []
    assert c["pm"].post("/api/v1/risk/liquidity-stress/record", json={"note": "x"}).status_code == 403
    rec = c["risk"].post("/api/v1/risk/liquidity-stress/record", json={"note": "Covered except a full exit of the only investor."}).json()
    assert rec["overall"] == "FAIL"                                              # the only investor owns 100% of NAV
    assert c["risk"].get("/api/v1/risk/liquidity-stress").json()["history"][0]["note"].startswith("Covered")
