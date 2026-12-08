"""Source monitor checks that misfired on the first day of a month or a normal weekly publication lag (1 Dec 2026)."""
from datetime import date, timedelta

from api import source_monitor as S


def test_yahoo_check_looks_back_ten_days_not_to_the_first(monkeypatch):
    import pandas as pd
    from api.quant import data as qdata
    seen = {}

    def panel(symbols, start):
        seen["start"] = start
        idx = pd.DatetimeIndex([pd.Timestamp(date.today() - timedelta(days=1))])
        return {"close": pd.DataFrame({"SPY": [1.0]}, index=idx)}, []
    monkeypatch.setattr(qdata, "panel", panel)
    out = S._yahoo_latest()
    assert seen["start"] == (date.today() - timedelta(days=10)).isoformat()
    assert out["latest"] == (date.today() - timedelta(days=1)).isoformat()


def test_gsw_curve_allows_its_weekly_publication_lag():
    gsw = next(s for s in S._sources() if "GSW" in s["name"])
    assert gsw["max_age"] >= 13


def test_treasury_curve_tries_the_archive_then_the_old_export(monkeypatch):
    from api.marketdata import curves as C
    seen = []

    class R:
        def __init__(self, text):
            self.text = text

    def get(url, **kw):
        seen.append(url)
        if "rate-archives" in url:
            raise RuntimeError("404")
        return R('Date,"10 Yr"\n12/01/2026,5.06\n')
    monkeypatch.setattr(C, "_get", get)
    assert C.treasury_par_curve_csv(2026).startswith("Date")
    assert "par-yield-curve-rates-2026.csv" in seen[0] and "daily-treasury-rates.csv/2026" in seen[1]


def test_treasury_curve_rejects_an_html_page(monkeypatch):
    import pytest
    from api.marketdata import curves as C

    class R:
        text = "<!doctype html><title>404 Page not found</title>"
    monkeypatch.setattr(C, "_get", lambda url, **kw: R())
    with pytest.raises(ValueError):
        C.treasury_par_curve_csv(2026)


def test_treasury_is_monitored():
    assert any(s["name"].startswith("US Treasury — daily par yield curve") for s in S._sources())


def test_gdelt_allows_its_slow_handshake(monkeypatch):
    import requests
    from api.marketdata import china_context as CC
    seen = {}

    class R:
        content = b"{}"
        def raise_for_status(self): pass
        def json(self): return {"articles": []}

    def get(url, **kw):
        seen.update(kw)
        return R()
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(CC, "_cached", lambda key, ttl, fn: fn())
    monkeypatch.setattr(CC, "_news_last", 0.0)
    CC.news("english")
    connect, read = seen["timeout"]
    assert connect >= 30 and read >= 20


def test_portwatch_trade_calendar_allows_the_slow_service():
    from api.marketdata import core, tracking_trade as T
    assert T.PW_PAGE_TIMEOUT_S >= 45 and T.PW_DEADLINE_S >= 120       # a query took 31 s just to count rows
    assert any("tracking:trade-calendar".startswith(p) for p in core.PERSIST_PREFIXES)
