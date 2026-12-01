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
