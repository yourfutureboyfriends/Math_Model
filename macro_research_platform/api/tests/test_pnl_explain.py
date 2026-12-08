"""Daily P&L explained (api/pnl_explain.py): betas recovered from synthetic returns; a position's price P&L split into
market, sector and specific that add back up; FX P&L on a foreign listing; a position opened today counts from its entry;
roll-ups by book and sector in currency and basis points of NAV; the whole explain offline."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from api import pnl_explain as px

TODAY = date(2026, 11, 25)


def test_betas_recover_market_and_sector_loadings():
    rng = np.random.default_rng(4)
    n = 250
    spy = pd.Series(rng.normal(0, 0.01, n))
    sec = spy + pd.Series(rng.normal(0, 0.008, n))
    stock = 1.2 * spy + 0.7 * (sec - spy) + pd.Series(rng.normal(0, 0.002, n))
    b = px.betas(stock, spy, sec)
    assert b["market"] == pytest.approx(1.2, abs=0.05) and b["sector"] == pytest.approx(0.7, abs=0.06)
    assert px.betas(stock, spy)["sector"] is None
    assert px.betas(stock.head(30), spy.head(30))["market"] is None              # too little history


def test_a_position_splits_into_legs_that_add_up():
    p = {"symbol": "NVDA", "book": "Equity L/S", "asset_class": "Equity", "quantity": 1000, "fx_rate_to_base": 1.0, "currency": "USD"}
    r = px.explain_position(p, {"price": 110.0, "previous_close": 100.0, "source": "Yahoo"}, {"market": 1.5, "sector": 0.8}, 0.02, 0.05, None, TODAY)
    assert r["price_pnl"] == pytest.approx(10_000) and r["fx_pnl"] == 0 and r["move"] == pytest.approx(0.10)
    assert r["market"] == pytest.approx(1.5 * 0.02 * 100_000) and r["sector"] == pytest.approx(0.8 * 0.03 * 100_000)
    assert r["market"] + r["sector"] + r["specific"] == pytest.approx(r["price_pnl"])
    short = px.explain_position({**p, "quantity": -1000}, {"price": 110.0, "previous_close": 100.0}, {"market": 1.5, "sector": None}, 0.02, None, None, TODAY)
    assert short["pnl"] == pytest.approx(-10_000) and short["market"] == pytest.approx(-3_000) and short["sector"] is None


def test_fx_and_opened_today():
    p = {"symbol": "SHEL.L", "quantity": 1000, "fx_rate_to_base": 0.0127, "currency": "GBp"}   # pence → USD today
    r = px.explain_position(p, {"price": 2700.0, "previous_close": 2700.0}, {"market": None}, None, None, 0.0125, TODAY)
    assert r["price_pnl"] == 0 and r["fx_pnl"] == pytest.approx(1000 * 2700 * (0.0127 - 0.0125))
    new = px.explain_position({"symbol": "AAPL", "quantity": 10, "fx_rate_to_base": 1.0, "entry_date": "2026-11-25", "avg_cost": 200.0},
                              {"price": 205.0, "previous_close": 190.0}, {"market": None}, None, None, 0.9, TODAY)
    assert new["opened_today"] and new["price_pnl"] == pytest.approx(50.0) and new["fx_pnl"] == 0
    assert px.explain_position({"symbol": "X", "quantity": 5}, {"price": None}, {}, None, None, None, TODAY)["priced"] is False


def test_rollups_and_bps():
    rows = [{"symbol": "A", "book": "Macro", "asset_class": "Equity", "sector_name": "Energy", "priced": True, "pnl": 300.0, "price_pnl": 300.0, "fx_pnl": 0.0, "market": 100.0, "sector": 50.0, "specific": 150.0},
            {"symbol": "B", "book": "Macro", "asset_class": "Equity", "sector_name": "Technology", "priced": True, "pnl": -500.0, "price_pnl": -450.0, "fx_pnl": -50.0, "market": -200.0, "sector": None, "specific": -250.0},
            {"symbol": "C", "book": "Credit", "asset_class": "Bond", "sector_name": None, "priced": True, "pnl": 40.0, "price_pnl": 40.0, "fx_pnl": 0.0, "market": None, "sector": None, "specific": None},
            {"symbol": "D", "priced": False}]
    s = px.summarise(rows, 1_000_000)
    assert s["total"] == pytest.approx(-160.0) and s["total_bps"] == pytest.approx(-1.6)
    assert s["components"] == {"market": -100.0, "sector": 50.0, "specific": -100.0, "fx": -50.0, "unexplained": 40.0}
    assert s["by_book"] == {"Macro": -200.0, "Credit": 40.0} and s["by_sector"]["Unassigned"] == 40.0
    assert s["contributors"] == ["A", "C"] and s["detractors"] == ["B"] and s["unpriced"] == ["D"]
    assert rows[0]["pnl_bps"] == pytest.approx(3.0)


def test_explain_offline(monkeypatch):
    from api.marketdata import basket_index, core
    quotes = {"NVDA": {"price": 110.0, "previous_close": 100.0, "source": "Yahoo"}, "SPY": {"price": 102.0, "previous_close": 100.0},
              "XLK": {"price": 105.0, "previous_close": 100.0}, "TLT": {"price": 90.0, "previous_close": 91.0, "type": "ETF",
                                                                        "fallback": {"source": "massive", "reason": "429"}}}
    monkeypatch.setattr(core, "quote", lambda s: quotes[s])
    monkeypatch.setattr(core, "_info", lambda s: {"quoteType": "EQUITY", "sector": "Technology"} if s == "NVDA" else {"quoteType": "ETF"})
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn: fn())
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2025-11-01", periods=260)
    spy = 100 * np.cumprod(1 + rng.normal(0, 0.01, 260))
    frame = pd.DataFrame({"SPY": spy, "XLK": spy * np.cumprod(1 + rng.normal(0, 0.005, 260)), "NVDA": spy ** 1.5 / 10,
                          "TLT": 100 * np.cumprod(1 + rng.normal(0, 0.006, 260))}, index=idx)
    monkeypatch.setattr(basket_index, "_closes", lambda syms, period: frame[[s for s in syms if s in frame]])
    pos = [{"symbol": "NVDA", "book": "Equity", "asset_class": "Equity", "quantity": 1000, "fx_rate_to_base": 1.0, "currency": "USD"},
           {"symbol": "TLT", "book": "Macro", "asset_class": "Bond", "quantity": 500, "fx_rate_to_base": 1.0, "currency": "USD"}]
    o = px.explain(pos, "USD", 1_000_000, TODAY)
    assert o["total"] == pytest.approx(10_000 - 500) and o["spy_move"] == pytest.approx(0.02)
    nv = next(r for r in o["rows"] if r["symbol"] == "NVDA")
    assert nv["sector_etf"] == "XLK" and nv["beta_market"] > 1 and nv["market"] + nv["sector"] + nv["specific"] == pytest.approx(10_000)
    tlt = next(r for r in o["rows"] if r["symbol"] == "TLT")
    assert tlt["sector"] is None and tlt["backup_price"] and any("backup source" in n for n in o["notes"])
    assert px.explain([], "USD", None)["positions"] == 0


def test_fx_move_from_the_live_pair_quote(monkeypatch):
    from api.marketdata import core
    seen = []
    monkeypatch.setattr(core, "quote", lambda s: seen.append(s) or {"price": 1.3111, "previous_close": 1.3000})
    cache = {}
    assert px.fx_move("GBp", "USD", cache) == pytest.approx(1.3111 / 1.3 - 1)
    assert px.fx_move("GBP", "USD", cache) == pytest.approx(1.3111 / 1.3 - 1) and seen == ["GBPUSD=X"]      # cached per pair
    assert px.fx_move("USD", "USD", cache) is None
