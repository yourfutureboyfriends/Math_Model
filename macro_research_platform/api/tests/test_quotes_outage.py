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


def test_quotes_carry_their_source(fake_yahoo, monkeypatch):
    from api.marketdata import core, usertools
    idx = pd.bdate_range("2026-10-01", periods=22)
    cols = pd.MultiIndex.from_product([["SPY", "BTC-USD"], ["Close"]])
    fake_yahoo["frame"] = pd.DataFrame({("SPY", "Close"): range(500, 522), ("BTC-USD", "Close"): range(60000, 60022)}, index=idx)[cols]

    def overlay(rows, **_):
        for r in rows:
            if r["symbol"] == "BTC-USD":
                r["price"], r["live"] = 61000.0, True
        return "Test exchange"
    monkeypatch.setattr(core, "crypto_overlay", overlay)
    out = {r["symbol"]: r for r in usertools.quotes(["SPY", "BTC-USD"])}
    assert out["SPY"]["source"] == usertools.QUOTE_SOURCE and not out["SPY"].get("live")
    assert out["BTC-USD"]["source"].startswith("Test exchange") and out["BTC-USD"]["live"]
    assert out["SPY"]["feed"] == "daily_bar" and out["SPY"]["price_time"] is None and out["SPY"]["fetched_at"]
    assert out["BTC-USD"]["feed"] == "live_spot"


def test_a_live_row_is_dated_by_its_fetch_and_says_the_time_is_a_fetch_time(fake_yahoo, monkeypatch):
    from api.marketdata import core, usertools
    from api.providers import crypto_live
    idx = pd.bdate_range("2026-10-01", periods=22)
    cols = pd.MultiIndex.from_product([["BTC-USD"], ["Close"]])
    fake_yahoo["frame"] = pd.DataFrame({("BTC-USD", "Close"): range(60000, 60022)}, index=idx)[cols]

    def overlay(rows, **_):
        rows[0]["price"], rows[0]["live"] = 61000.0, True
        return "Test exchange"
    monkeypatch.setattr(core, "crypto_overlay", overlay)
    monkeypatch.setattr(crypto_live, "last_fetched_at", lambda: "2026-11-14T03:00:05+00:00")
    r = usertools.quotes(["BTC-USD"])[0]
    assert r["date"] == "2026-11-14" and r["price_time"] == "2026-11-14T03:00:05+00:00"
    assert "fetched" in r["source"]


def test_a_live_row_without_a_known_fetch_time_keeps_its_bar_date(fake_yahoo, monkeypatch):
    from api.marketdata import core, usertools
    from api.providers import crypto_live
    idx = pd.bdate_range("2026-10-01", periods=22)
    cols = pd.MultiIndex.from_product([["BTC-USD"], ["Close"]])
    fake_yahoo["frame"] = pd.DataFrame({("BTC-USD", "Close"): range(60000, 60022)}, index=idx)[cols]

    def overlay(rows, **_):
        rows[0]["price"], rows[0]["live"] = 61000.0, True
        return "Test exchange"
    monkeypatch.setattr(core, "crypto_overlay", overlay)
    monkeypatch.setattr(crypto_live, "last_fetched_at", lambda: None)
    r = usertools.quotes(["BTC-USD"])[0]
    assert r["date"] == idx[-1].strftime("%Y-%m-%d") and r["price_time"] is None   # unknown stays unknown


def test_every_symbol_a_watchlist_can_hold_is_quoted(fake_yahoo):
    from api.marketdata import usertools
    syms = [f"T{i:03d}" for i in range(usertools.MAX_SYMBOLS)]
    idx = pd.bdate_range("2026-10-01", periods=3)
    cols = pd.MultiIndex.from_product([syms, ["Close"]])
    fake_yahoo["frame"] = pd.DataFrame({(s, "Close"): [1.0, 2.0, 3.0] for s in syms}, index=idx)[cols]
    out = usertools.quotes(syms)
    assert len(out) == usertools.MAX_SYMBOLS == 200 and all(r["price"] == 3.0 for r in out)


def test_the_route_reports_retrieval_time_and_source(fake_yahoo):
    import asyncio
    from api.routers import marketdata
    idx = pd.bdate_range("2026-10-01", periods=22)
    cols = pd.MultiIndex.from_product([["SPY", "QQQ"], ["Close"]])
    fake_yahoo["frame"] = pd.DataFrame({("SPY", "Close"): range(500, 522), ("QQQ", "Close"): range(400, 422)}, index=idx)[cols]
    body = asyncio.run(marketdata.mkt_quotes(symbols="SPY,QQQ"))
    assert body["retrieved_at"].endswith("+00:00") and "Yahoo" in body["source"]
    assert body["cache_seconds"] == 60 and "not an exchange holiday calendar" in body["freshness_rule"]
