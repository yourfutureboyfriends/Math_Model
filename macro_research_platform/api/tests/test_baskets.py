"""Custom baskets (BSKT): the index arithmetic on synthetic prices (buy-and-hold, rebalancing, cash, shorts, FX,
inverse-vol, attribution adding up), and the fund-scoped store with owner-only changes, over the real login."""
import math
import secrets

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import baskets, funds
from api.marketdata import basket_index as bi


def D(members, **kw):
    return bi.clean_definition({"members": members, **kw})


def frame(cols, start="2025-01-02"):
    idx = pd.bdate_range(start, periods=len(next(iter(cols.values()))))
    return pd.DataFrame(cols, index=idx)


def test_buy_and_hold_equal_weight_is_the_average_of_relative_prices():
    p = frame({"A": [10, 11, 12, 9, 15], "B": [50, 50, 40, 45, 60]})
    o = bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], rebalance="none", benchmark=""), p)
    want = 100 * (0.5 * p["A"] / 10 + 0.5 * p["B"] / 50)
    assert [s["level"] for s in o["series"]] == pytest.approx(list(want), abs=1e-4)
    assert o["members"][0]["current_weight"] == pytest.approx(0.5 * 15 / 10 / (want.iloc[-1] / 100))


def test_monthly_rebalance_resets_to_target_on_the_first_day_of_the_month():
    idx = pd.to_datetime(["2025-01-30", "2025-01-31", "2025-02-03", "2025-02-04"])
    p = pd.DataFrame({"A": [100, 200, 200, 400], "B": [100, 100, 100, 100]}, index=idx)
    o = bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], rebalance="monthly", benchmark=""), p)
    # Jan 31: A doubles → 150. Feb 3 (rebalance, no move) → 75/75. Feb 4: A doubles → 75*2 + 75 = 225
    assert [s["level"] for s in o["series"]] == pytest.approx([100, 150, 150, 225])
    assert [r["date"] for r in o["rebalances"]] == ["2025-01-30", "2025-02-03"]
    assert [m["target_weight"] for m in o["members"]] == [0.5, 0.5] and o["members"][0]["current_weight"] == pytest.approx(150 / 225)
    none = bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], rebalance="none", benchmark=""), p)
    assert none["level"] == pytest.approx(250)                                      # drifted: 0.5*4 + 0.5*1


def test_custom_weights_leave_the_rest_in_cash_and_allow_shorts():
    p = frame({"A": [10, 12, 15], "B": [20, 18, 30]})
    half = bi.analyse(D([{"symbol": "A", "weight": 0.5}], weighting="custom", rebalance="none", benchmark=""), p)
    assert half["level"] == pytest.approx(100 * (0.5 + 0.5 * 1.5))
    assert half["cash"]["weight"] == pytest.approx(50 / 125)
    assert any("rest is cash" in n for n in half["notes"])
    ls = bi.analyse(D([{"symbol": "A", "weight": 1}, {"symbol": "B", "weight": -1}], weighting="custom", rebalance="none",
                      benchmark=""), p)
    assert ls["level"] == pytest.approx(100 + 100 * 0.5 - 100 * 0.5)               # +50 on A, −50 on B
    eq = bi.analyse(D([{"symbol": "A"}, {"symbol": "B", "weight": -1}], rebalance="none", benchmark=""), p)
    assert [m["target_weight"] for m in eq["members"]] == [0.5, -0.5]                # equal weight keeps the short's sign


def test_contributions_and_cash_add_up_to_the_index_return():
    rng = np.random.default_rng(3)
    p = frame({s: 100 * np.cumprod(1 + rng.normal(0.0004, 0.015, 300)) for s in ("A", "B", "C")})
    o = bi.analyse(D([{"symbol": "A", "weight": 0.6}, {"symbol": "B", "weight": 0.5}, {"symbol": "C", "weight": -0.3}],
                     weighting="custom", rebalance="quarterly", benchmark=""), p)
    assert sum(m["contribution"] for m in o["members"]) + o["cash"]["contribution"] == pytest.approx(o["stats"]["total_return"], abs=1e-12)
    assert sum(m["risk_contribution"] for m in o["members"]) == pytest.approx(1)
    assert o["correlation"]["symbols"] == ["A", "B", "C"] and o["correlation"]["matrix"][0][0] == 1


def test_dollar_returns_convert_with_the_currency_and_local_ignores_it():
    p = frame({"0700.HK": [100, 100, 100], "SPY": [1, 1, 1]})
    fx = frame({"HKD=X": [7.8, 7.65, 7.5]})                                          # HKD per USD: the HKD strengthens
    usd = bi.analyse(D([{"symbol": "0700.HK"}], benchmark=""), p, fx)
    assert usd["level"] == pytest.approx(100 * 7.8 / 7.5)
    assert usd["members"][0]["currency"] == "HKD" and usd["fx"] == ["HKD=X"]
    local = bi.analyse(D([{"symbol": "0700.HK"}], currency="local", benchmark=""), p, None)
    assert local["level"] == pytest.approx(100)
    vs_us = bi.analyse(D([{"symbol": "0700.HK"}], benchmark="SPY"), frame({"0700.HK": [100, 101, 99]}), fx, frame({"SPY": [1, 1.01, 1.02]})["SPY"])
    assert any("0700.HK closes hours before US markets" in n for n in vs_us["notes"])
    with pytest.raises(bi.NotFound, match="HKD exchange rate"):
        bi.analyse(D([{"symbol": "0700.HK"}], benchmark=""), p, frame({"EUR=X": [1, 1, 1]}))


def test_benchmark_statistics_against_itself_and_windows():
    rng = np.random.default_rng(7)
    s = pd.Series(100 * np.cumprod(1 + rng.normal(0.0003, 0.01, 400)), index=pd.bdate_range("2024-01-01", periods=400))
    o = bi.analyse(D([{"symbol": "X"}], benchmark="X"), pd.DataFrame({"X": s}), None, s)
    st = o["stats"]
    assert st["beta"] == pytest.approx(1) and st["correlation"] == pytest.approx(1) and st["tracking_error"] == pytest.approx(0, abs=1e-12)
    assert st["excess_return"] == pytest.approx(0, abs=1e-12)
    assert o["windows"]["1y"] == pytest.approx(s.iloc[-1] / s[s.index <= s.index[-1] - pd.DateOffset(years=1)].iloc[-1] - 1)
    peak = s.cummax()
    assert st["max_drawdown"] == pytest.approx(float((s / peak - 1).min()))


def test_inverse_vol_gives_the_calmer_member_more_weight_from_data_before_the_rebalance():
    rng = np.random.default_rng(11)
    n = 260
    p = frame({"CALM": 100 * np.cumprod(1 + rng.normal(0, 0.005, n)), "WILD": 100 * np.cumprod(1 + rng.normal(0, 0.02, n))})
    o = bi.analyse(D([{"symbol": "CALM"}, {"symbol": "WILD"}], weighting="inverse_vol", rebalance="quarterly", benchmark=""), p)
    w = {m["symbol"]: m["target_weight"] for m in o["members"]}
    assert w["CALM"] / w["WILD"] == pytest.approx(4, rel=0.35)                       # vol ratio ≈ 4
    assert sum(w.values()) == pytest.approx(1)
    assert o["start"] == p.index[bi.VOL_WINDOW].strftime("%Y-%m-%d")                 # after the first window


def test_definition_checks_currency_guess_and_data_warnings():
    with pytest.raises(ValueError, match="twice"):
        D([{"symbol": "AAPL"}, {"symbol": "aapl"}])
    with pytest.raises(ValueError, match="every member"):
        D([{"symbol": "AAPL", "weight": 1}, {"symbol": "MSFT"}], weighting="custom")
    with pytest.raises(ValueError, match="at least one"):
        D([])
    with pytest.raises(ValueError, match="not a ticker"):
        D([{"symbol": "AA PL"}])
    assert bi.currency_of("7203.T") == ("JPY", False) and bi.currency_of("ASML.AS") == ("EUR", False)
    assert bi.currency_of("EURUSD=X") == ("USD", False) and bi.currency_of("^XYZ") == ("USD", True)
    p = frame({"A": [10, 10, 1, 1.1], "B": [5, 5, 5, 5]})                              # a 90% one-day "fall"
    o = bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], benchmark=""), p)
    assert any("data error" in n and "A (" in n for n in o["notes"])
    with pytest.raises(bi.NotFound, match="No price history for B"):
        bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], benchmark=""), frame({"A": [1, 2]}))


# ── the store, inside each fund ────────────────────────────────────────────
@pytest.fixture()
def fundset(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    import api.core.app_db as app_db
    import api.core.auth as auth
    from api.core import accounts
    monkeypatch.setattr(app_db, "app_db_path", lambda: db)
    monkeypatch.setattr(auth, "get_db_path", lambda: db)
    monkeypatch.setattr(funds, "FUNDS_DIR", tmp_path / "funds")
    baskets._ready.clear()
    accounts.invalidate_cache()
    accounts.migrate()
    funds.create("tbifs", "Test BIFS", "admin", members=["pm"])
    yield
    baskets._ready.clear()
    accounts.invalidate_cache()


def _in(fid):
    tok = funds.CURRENT.set(fid)
    return tok


DEF = {"members": [{"symbol": "AAPL"}, {"symbol": "MSFT"}]}


def test_baskets_stay_in_their_fund_and_keep_versions(fundset):
    b = baskets.create("pm", "Mega tech", DEF)
    assert b["definition"]["weighting"] == "equal" and b["mine"]
    tok = _in("tbifs")
    try:
        assert baskets.list_all("pm") == []
        with pytest.raises(LookupError):
            baskets.get(b["id"])
    finally:
        funds.CURRENT.reset(tok)
    with pytest.raises(ValueError, match="already a basket"):
        baskets.create("analyst", "mega TECH", DEF)
    with pytest.raises(PermissionError, match="Only pm"):
        baskets.update("analyst", b["id"], "Mega tech", DEF)
    u = baskets.update("pm", b["id"], "Mega tech", {**DEF, "rebalance": "monthly"})
    assert u["definition"]["rebalance"] == "monthly" and u["versions"] == 1
    assert baskets.versions(b["id"])[0]["definition"]["rebalance"] == "quarterly"
    baskets.update("pm", b["id"], "Mega tech", {**DEF, "rebalance": "monthly"}, note="same definition")
    assert baskets.get(b["id"])["versions"] == 1                                      # no change, no new version
    baskets.delete("analyst", b["id"], is_admin=True)
    assert baskets.list_all() == []


@pytest.fixture()
def http(fundset, monkeypatch):
    from api.core import accounts
    pw = {u: "Bskt-" + secrets.token_urlsafe(16) for u in ("pm", "analyst")}
    for u, p in pw.items():
        accounts.set_password(u, p)
    accounts.invalidate_cache()
    seen = []
    monkeypatch.setattr(bi, "compute", lambda d, period="3y": seen.append((d, period)) or {
        "level": 101.0, "period": period, "method": "m", "series": [{"date": "2026-11-24", "level": 101.0}]})
    monkeypatch.setattr(bi, "latest_metrics", lambda d: {"day": 0.5, "1m": 2.0, "dd": -3.0})
    from api.main import app
    with TestClient(app) as c:
        yield c, pw, seen


def _h(c, user, pw, fund=None):
    r = c.post("/api/auth/login", data={"username": user, "password": pw[user]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"} | ({"X-Fund": fund} if fund else {})


def test_http_permissions_fund_isolation_and_index(http):
    c, pw, seen = http
    assert c.get("/api/v1/baskets").status_code == 401
    pm, an = _h(c, "pm", pw), _h(c, "analyst", pw)
    r = c.post("/api/v1/baskets", json={"name": "Japan autos", "definition": {"members": [{"symbol": "7203.t"}, {"symbol": "7267.T"}],
                                                                                 "currency": "local", "benchmark": "^N225"}}, headers=pm)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    assert c.get("/api/v1/baskets", headers=an).json()["baskets"][0]["name"] == "Japan autos"   # the fund sees it
    assert c.get("/api/v1/baskets", headers=_h(c, "pm", pw, "tbifs")).json()["baskets"] == []    # another fund doesn't
    assert c.get("/api/v1/baskets", headers=_h(c, "analyst", pw, "tbifs")).status_code == 403    # not a member there
    body = {"name": "Japan autos", "definition": {"members": [{"symbol": "7203.T"}]}}
    assert c.put(f"/api/v1/baskets/{bid}", json=body, headers=an).status_code == 403              # not the owner
    assert c.delete(f"/api/v1/baskets/{bid}", headers=an).status_code == 403
    ix = c.get(f"/api/v1/baskets/{bid}/index?period=5y", headers=an).json()
    assert ix["level"] == 101.0 and ix["basket"]["name"] == "Japan autos" and not ix["basket"]["mine"]
    assert seen[-1][0]["members"][0]["symbol"] == "7203.T" and seen[-1][1] == "5y"
    bad = {"definition": {"members": [{"symbol": "A", "weight": 1}, {"symbol": "B"}], "weighting": "custom"}}
    assert c.post("/api/v1/baskets/preview", json=bad, headers=an).status_code == 400
    assert c.post("/api/v1/baskets/preview", json={"definition": {"members": [{"symbol": "SPY"}]}, "period": "1y"}, headers=an).json()["period"] == "1y"
    assert c.get(f"/api/v1/baskets/{bid}/index?period=7y", headers=an).status_code == 422
    assert math.isfinite(c.get(f"/api/v1/baskets/{bid}/index", headers=pm).json()["level"])
    hp = c.get(f"/api/v1/mkt/hp/BSKT-{bid}?period=1y", headers=an)
    assert hp.status_code == 200 and hp.json()["name"] == "Japan autos" and hp.json()["rows"][0]["close"] == 101.0
    assert c.get(f"/api/v1/mkt/hp/BSKT-{bid}").status_code == 401                 # never anonymous
    assert c.get(f"/api/v1/mkt/hp/BSKT-{bid}", headers=_h(c, "pm", pw, "tbifs")).status_code == 404   # not in that fund
    q = c.get(f"/api/v1/mkt/quote/BSKT-{bid}", headers=an)
    assert q.status_code == 200 and q.json()["price"] == 101.0 and q.json()["type"] == "Custom basket"
    assert c.get(f"/api/v1/mkt/quote/BSKT-{bid}").status_code == 401
    gb = c.get(f"/api/v1/market/bars?symbol=BSKT-{bid}&interval=1d&period=1y", headers=an)
    assert gb.status_code == 200 and gb.json()["bars"][-1]["c"] == 101.0 and "Japan autos" in gb.json()["price_basis"]
    assert c.get(f"/api/v1/market/bars?symbol=BSKT-{bid}&interval=1h&period=1mo", headers=an).status_code == 400
    al = c.post(f"/api/v1/baskets/{bid}/alert", json={"metric": "dd", "kind": "field_below", "value": -15}, headers=an)
    assert al.status_code == 200, al.text
    assert al.json()["symbol"] == f"basket:main:{bid}:dd"


# ── market-cap weights, trading costs, dividend withholding ────────────────
def test_market_cap_weights_follow_price_times_shares_in_dollars_and_pence_are_scaled():
    p = frame({"BIG": [100.0, 100, 100], "VOD.L": [1000.0, 1000, 1000]})            # 1000 pence = £10
    fx = frame({"GBP=X": [0.8, 0.8, 0.8]})                                            # £0.80 per $ → $12.50 a share
    shares = {"BIG": pd.Series([3e9], index=pd.to_datetime(["2020-01-01"])), "VOD.L": pd.Series([8e9], index=pd.to_datetime(["2020-01-01"]))}
    o = bi.analyse(D([{"symbol": "BIG"}, {"symbol": "VOD.L"}], weighting="market_cap", benchmark=""), p, fx, raw=p, shares=shares)
    w = {m["symbol"]: m["target_weight"] for m in o["members"]}
    assert w["BIG"] == pytest.approx(300 / (300 + 100))                              # $300bn vs $100bn
    with pytest.raises(bi.NotFound, match="share counts; none for SPY"):
        bi.analyse(D([{"symbol": "SPY"}], weighting="market_cap", benchmark=""), frame({"SPY": [1.0, 2]}), None, shares={"SPY": None})


def test_costs_are_charged_on_rebalance_turnover_only():
    idx = pd.to_datetime(["2025-01-30", "2025-01-31", "2025-02-03", "2025-02-04"])
    p = pd.DataFrame({"A": [100, 200, 200, 400], "B": [100, 100, 100, 100]}, index=idx)
    o = bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], rebalance="monthly", benchmark="", cost_bps=50), p)
    # Feb 3: weights drifted to 2/3, 1/3 → back to 1/2, 1/2: turnover 1/3; cost 1/3 × 0.5% × 150 = 0.25 points
    assert o["costs"]["points"] == pytest.approx(0.25)
    assert [s["level"] for s in o["series"]][2] == pytest.approx(149.75)
    assert o["level"] == pytest.approx(149.75 / 2 * 3)
    assert o["costs"]["rebalances"] == 1 and "50 bp charged" in o["method"]
    free = bi.analyse(D([{"symbol": "A"}, {"symbol": "B"}], rebalance="monthly", benchmark=""), p)
    assert free["costs"]["points"] == 0 and "cost_bps" not in free["definition"]                # old definitions unchanged


def test_withholding_takes_a_share_of_the_dividend_from_the_adjusted_return():
    raw = frame({"D": [100.0, 98.0, 98.0]})                                           # goes ex a $2 dividend on day 2
    adj = frame({"D": [100.0, 100.0, 100.0]})                                         # total return flat
    o = bi.analyse(D([{"symbol": "D"}], benchmark="", withholding=0.3), adj, raw=raw)
    assert o["level"] == pytest.approx(100 * (1 - 0.3 * (0.0 - (98 / 100 - 1))))    # 30% of the 2% dividend lost
    assert any("30% of every dividend withheld" in n for n in o["notes"])
    with pytest.raises(ValueError, match="0–50%"):
        D([{"symbol": "D"}], withholding=0.6)


def test_basket_alert_fields_stay_in_their_fund(fundset, monkeypatch):
    from api.marketdata import field_alerts as fa
    b = baskets.create("pm", "Mega tech", DEF)
    f = f"basket:main:{b['id']}:dd"
    assert fa.valid_field(f) and not fa.valid_field(f"basket:main:{b['id'] + 1}:dd")
    tok = _in("tbifs")
    try:
        assert not fa.valid_field(f)                                                  # set from another fund: refused
    finally:
        funds.CURRENT.reset(tok)
    seen = []
    monkeypatch.setattr(bi, "latest_metrics", lambda d: seen.append((funds.current(), d)) or {"day": 1.5, "1m": -4.0, "dd": -12.3456789})
    tok = _in("tbifs")                                                                # the background check runs anywhere…
    try:
        assert fa.value(f) == pytest.approx(-12.3457)
    finally:
        funds.CURRENT.reset(tok)
    assert seen[-1][0] == "main" and seen[-1][1]["members"][0]["symbol"] == "AAPL"   # …and reads the basket in its fund
    assert fa.field_label(f) == "Basket Mega tech drawdown from 1-year high %"
    baskets.delete("pm", b["id"])
    assert fa.value(f) is None                                                        # deleted basket: nothing to read


def test_share_counts_keep_their_values_by_date(monkeypatch):
    monkeypatch.setattr(bi, "_cached", lambda key, ttl, fn: {"2020-01-01": 5e9, "2021-06-30": 6e9})
    s = bi._shares("XYZ")
    assert s.tolist() == [5e9, 6e9] and str(s.index[1].date()) == "2021-06-30"     # was all NaN (string keys reindexed)
