"""Watchlist quotes: a provider outage is reported as unavailable, never as a list of empty quotes."""
import pandas as pd
import pytest


@pytest.fixture
def fake_yahoo(monkeypatch):
    import yfinance as yf
    from api.marketdata import core
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn: fn())          # no cache: exercise the fetch itself
    state = {"frame": pd.DataFrame(columns=pd.MultiIndex.from_product([["SPY", "QQQ"], ["Close"]]), index=pd.DatetimeIndex([]))}
    monkeypatch.setattr(yf, "download", lambda *a, **k: state["frame"])
    return state


def test_every_symbol_empty_is_an_outage(fake_yahoo):
    from api.marketdata import usertools
    with pytest.raises(RuntimeError, match="no data for any symbol"):
        usertools.quotes(["SPY", "QQQ"])


def test_a_partial_answer_keeps_missing_symbols_empty(fake_yahoo):
    from api.marketdata import usertools
    idx = pd.bdate_range("2026-10-01", periods=22)
    cols = pd.MultiIndex.from_product([["SPY", "QQQ"], ["Close"]])
    fake_yahoo["frame"] = pd.DataFrame({("SPY", "Close"): range(500, 522), ("QQQ", "Close"): [float("nan")] * 22}, index=idx)[cols]
    out = {r["symbol"]: r for r in usertools.quotes(["SPY", "QQQ"])}
    assert out["SPY"]["price"] == 521.0 and out["SPY"]["date"] == idx[-1].strftime("%Y-%m-%d")
    assert out["QQQ"]["price"] is None                                          # missing stays missing, never 0


def test_the_route_answers_503_for_an_outage(fake_yahoo):
    import asyncio
    from fastapi import HTTPException
    from api.routers import marketdata
    with pytest.raises(HTTPException) as e:
        asyncio.run(marketdata.mkt_quotes(symbols="SPY,QQQ"))
    assert e.value.status_code == 503
