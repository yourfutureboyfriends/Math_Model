"""Backup price sources (api/marketdata/price_fallback.py): used only when Yahoo is rate-limiting or failing (never for
a symbol that doesn't exist), US listings only, in order Finnhub → FMP → the Massive store for quotes and the store →
FMP for history, every answer labelled with its source — through core.quote, the HP table, the GP chart's bars and the
bulk close reader."""
import pandas as pd
import pytest

from api.marketdata import core, price_fallback as pf


@pytest.fixture()
def yahoo_down(monkeypatch):
    def boom(*a, **k):
        raise core.Upstream("Yahoo is rate-limiting this server — try again in a minute.")
    monkeypatch.setattr(core, "_info", boom)
    monkeypatch.setattr(core, "yahoo_call", boom)
    monkeypatch.setattr(core, "yahoo_download", boom)
    return boom


@pytest.fixture()
def store(monkeypatch):
    from api.providers import massive
    idx = pd.bdate_range("2026-11-02", periods=17)
    data = {"o": 100.0, "h": 102.0, "l": 99.0, "c": 101.0, "v": 1e6}

    def panel(tickers, days=520, field="c"):
        cols = {t: [data[field] + (i if field != "v" else 0) for i in range(len(idx))] for t in tickers if t in ("AAPL", "SPY")}
        return pd.DataFrame(cols, index=idx).tail(days)
    monkeypatch.setattr(massive, "available", lambda: True)
    monkeypatch.setattr(massive, "panel", panel)
    from api.providers import fmp
    monkeypatch.setattr(fmp, "available", lambda: False)
    return idx


def test_us_listing_rule():
    assert all(pf.us_listed(s) for s in ("AAPL", "BRK-B", "BRK.B", "SPY"))
    assert not any(pf.us_listed(s) for s in ("0700.HK", "^GSPC", "EURUSD=X", "BTC-USD", "SHEL.L"))


def test_quote_falls_back_in_order_and_is_labelled(yahoo_down, store, monkeypatch):
    monkeypatch.setattr(core, "_finnhub_quote", lambda s: {"c": 230.5, "pc": 228.0, "d": 2.5, "dp": 1.096, "o": 229, "h": 231, "l": 228.5, "t": 1795600000})
    q = core.quote("aapl")
    assert q["price"] == 230.5 and q["source"] == "Finnhub (real-time)" and q["fallback"]["source"] == "finnhub"
    assert "rate-limiting" in q["fallback"]["reason"] and q["change_pct"] == pytest.approx(0.01096)
    monkeypatch.setattr(core, "_finnhub_quote", lambda s: None)
    q = core.quote("AAPL")
    assert q["fallback"]["source"] == "massive" and q["price"] == 117.0 and q["previous_close"] == 116.0 and q["as_of"] == "2026-11-24"
    with pytest.raises(core.Upstream, match="rate-limiting"):
        core.quote("0700.HK")                                                   # no backup outside the US: Yahoo's error
    with pytest.raises(core.Upstream):
        core.quote("ZZZZ")                                                      # no backup has it either


def test_not_found_never_falls_back(monkeypatch, store):
    monkeypatch.setattr(core, "_info", lambda s: (_ for _ in ()).throw(core.NotFound("No instrument found for 'AAPLX'.")))
    called = []
    monkeypatch.setattr(pf, "quote", lambda *a: called.append(a))
    with pytest.raises(core.NotFound):
        core.quote("AAPLX")
    assert called == []


def test_hp_history_from_the_store(yahoo_down, store, monkeypatch):
    from api.marketdata import security
    monkeypatch.setattr(security, "_cached", lambda key, ttl, fn: fn(), raising=False)
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn: fn())
    h = security.history("AAPL", "1mo", "1d")
    assert h["fallback"]["source"] == "massive" and "Massive daily bars" in h["source"]
    assert h["rows"][0]["date"] == "2026-11-24" and h["rows"][0]["close"] == 117.0 and h["rows"][0]["change_pct"] == pytest.approx(117 / 116 - 1)
    wk = security.history("AAPL", "1mo", "1wk")
    assert all(pd.Timestamp(r["date"]).dayofweek == 4 for r in wk["rows"])        # weekly bars end on Fridays


def test_chart_bars_from_the_store_are_not_cached(store, monkeypatch):
    from api import market_bars as mb
    monkeypatch.setattr(mb, "_yahoo_frame", lambda *a: (_ for _ in ()).throw(RuntimeError("YFRateLimitError: Too Many Requests")))
    mb._CACHE.clear()
    b = mb.bars("SPY", "1d", "1mo")
    assert b["fallback"]["source"] == "massive" and b["adjusted"] is False and "as traded" in b["price_basis"]
    assert b["bars"][-1] == {"t": "2026-11-24", "o": 116.0, "h": 118.0, "l": 115.0, "c": 117.0, "v": 1e6}
    assert not mb._CACHE                                                         # Yahoo takes over as soon as it's back
    with pytest.raises(RuntimeError):
        mb.bars("SPY", "1h", "5d")                                              # intraday has no backup


def test_bulk_closes_fall_back_for_us_symbols(yahoo_down, store):
    from api.marketdata.basket_index import _closes_both
    adj, raw = _closes_both(["AAPL", "SPY", "0700.HK"], "1mo")
    assert list(adj.columns) == ["AAPL", "SPY"] and adj.attrs["fallback"] == "massive" and raw["AAPL"].iloc[-1] == 117.0
