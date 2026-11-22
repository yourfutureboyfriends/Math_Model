import asyncio

import pytest

from api.asset_coverage import MARKET_BASKETS
from api.markets import classify
from api.quant import codeserver
from api.routers.marketdata import mkt_coverage


def test_named_baskets_match_directory_and_ticket_support(monkeypatch):
    monkeypatch.setattr(codeserver, "_universe_stocks", lambda: [])
    groups = asyncio.run(mkt_coverage())["groups"]
    for group in groups:
        symbols = codeserver.tradable_universe(group["key"])
        assert symbols == sorted(MARKET_BASKETS[group["key"].lower()]["symbols"])
        for row in group["instruments"]:
            assert row["symbol"] in symbols
            assert row["simulation"] == (row["asset_class"] != "fx")
            assert row["broker_paper"] == (row["asset_class"] == "etf")


def test_mixed_basket_keeps_existing_listings_and_deduplicates(monkeypatch):
    monkeypatch.setattr(codeserver, "_universe_stocks", lambda: [{"symbol": "7203.T", "country": "JP"}])
    symbols = codeserver.tradable_universe("JP+CROSS_ASSET+BONDS_CREDIT")
    assert {"7203.T", "HYG", "SPY"} <= set(symbols)
    assert symbols.count("TLT") == 1


def test_fund_and_option_contract_identity():
    assert classify("MUB")["country"] == "US"
    assert classify("MUB")["asset_type"] == "ETF"
    assert classify("SPY261218C00500000")["asset_type"] == "Option"
    with pytest.raises(ValueError, match="options engine"):
        codeserver.check_tradable(["SPY261218C00500000"])


def test_fx_only_backtest_has_only_requested_pair_and_its_calendar(monkeypatch):
    import pandas as pd
    from api.quant import corpactions, rates

    dates = pd.bdate_range("2024-01-02", periods=12)
    close = pd.DataFrame({"EURUSD=X": [1.10 + i / 1000 for i in range(12)]}, index=dates)
    def panel(symbols, **kwargs):
        assert symbols == ["EURUSD=X"]
        return {k: close.copy() for k in ("close", "open", "high", "low", "volume")}, []
    monkeypatch.setattr(codeserver.qdata, "panel", panel)
    monkeypatch.setattr(codeserver, "_index_series", lambda *a: None)
    monkeypatch.setattr(rates, "daily", lambda idx, c: pd.Series(0., index=idx))
    monkeypatch.setattr(corpactions, "frames", lambda cols, idx: (pd.DataFrame(index=idx, columns=cols), pd.DataFrame(index=idx, columns=cols), []))
    result = codeserver.load_data(["EURUSD=X"], "2024-01-02")
    assert list(result.close.columns) == ["EURUSD=X"]
    assert result.close.index.equals(dates)


def test_search_fallback_resolves_exact_listing_and_basket(monkeypatch):
    from api import global_universe
    from api.marketdata import core
    import yfinance as yf

    def offline(*args, **kwargs):
        raise ConnectionError("offline")
    monkeypatch.setattr(yf, "Search", offline)
    monkeypatch.setattr(core, "_cached", lambda key, ttl, load: load())
    monkeypatch.setattr(global_universe, "load", lambda **kw: {"stocks": [
        {"symbol": "7203.T", "name": "Toyota Motor", "exchange": "Tokyo"},
    ]})
    assert core.search("7203.T")[0]["symbol"] == "7203.T"
    assert core.search("municipal credit")[0]["type"] == "ETF"
