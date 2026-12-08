"""Hourly bars in the Quant Lab (§115): once-a-day accrual on intraday data, scheduled events at their clock time,
resolution routing from both headers, and the hourly loader's scope."""
import numpy as np
import pandas as pd
import pytest

from api.quant import codelab, codeserver, qcalgo, sandbox


def _hourly_index(days=30, start="2026-03-02"):
    dates = pd.bdate_range(start, periods=days)
    return pd.DatetimeIndex([d + pd.Timedelta(hours=h) for d in dates for h in range(10, 16)])   # LEAN slots 10:00…15:00


def _data(idx, rf_daily=0.0002):
    rng = np.random.default_rng(0)
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.002, (len(idx), 1)), axis=0)), index=idx, columns=["AAA"])
    rf = pd.Series(rf_daily, index=idx)
    return codelab.Data(close, close.shift(1).fillna(close.iloc[0]), close * 1.001, close * 0.999,
                        pd.DataFrame(1e7, index=idx, columns=["AAA"]), rf=rf)


def test_intraday_data_accrues_one_day_of_interest_per_date():
    idx = _hourly_index(10)
    d = _data(idx)
    assert d.intraday and d.day_weight.sum() == 10 and d.day_weight[0] == 1 and d.day_weight[1] == 0
    assert d.rf.sum() == pytest.approx(10 * 0.0002)                       # one day's rate per date, not six
    daily = _data(pd.bdate_range("2026-03-02", periods=10))
    assert not daily.intraday and daily.rf.sum() == pytest.approx(10 * 0.0002)


def test_cash_earns_the_same_interest_hourly_as_daily():
    w_h = pd.DataFrame(0.0, index=_hourly_index(40), columns=["AAA"])
    w_d = pd.DataFrame(0.0, index=pd.bdate_range("2026-03-02", periods=40), columns=["AAA"])
    rh = codelab.backtest(w_h, _data(w_h.index), {"capital": 1_000_000, "cash_spread": 0.0}, "2026-03-02")
    rd = codelab.backtest(w_d, _data(w_d.index), {"capital": 1_000_000, "cash_spread": 0.0}, "2026-03-02")
    gain_h = float((1 + rh["ret"].fillna(0)).prod())
    gain_d = float((1 + rd["ret"].fillna(0)).prod())
    assert gain_h == pytest.approx(gain_d, rel=1e-9)                      # 39 daily accruals in both


def test_scheduled_events_fire_at_their_bar_once_a_day():
    idx = _hourly_index(5)
    tr = qcalgo.TimeRules(None)
    dr = qcalgo.DateRules(None)
    events = [(dr.every_day(), tr.before_market_close(None, 30), "eod"), (dr.every_day(), tr.at(12, 0), "noon"),
              (dr.every_day(), tr.every(), "bar"), (dr.month_start(), tr.after_market_open(None, 30), "mstart")]
    fired = {k: [] for k in ("eod", "noon", "bar", "mstart")}
    for i in range(len(idx)):
        for name in qcalgo._intraday_events(events, idx, i):
            fired[name].append(idx[i])
    assert len(fired["eod"]) == 5 and all(t.hour == 15 for t in fired["eod"])          # the bar ending 16:00
    assert len(fired["noon"]) == 5 and all(t.hour == 11 for t in fired["noon"])        # the bar ending 12:00
    assert len(fired["bar"]) == len(idx)
    assert fired["mstart"] == [idx[0]]                                                 # 10:00 bar ends 11:00 ≥ 10:00


def test_resolution_is_read_from_both_headers():
    qc = qcalgo.static_header('class A(QCAlgorithm):\n    def initialize(self):\n        self.set_start_date(2026, 1, 5)\n'
                              '        self.add_equity("SPY", Resolution.HOUR)\n        self.add_crypto("BTCUSD", Resolution.MINUTE)\n')
    assert qc["resolution"] == "hour"
    assert any("runs on hourly bars" in r.get("message", "") for r in qc["report"])
    daily = qcalgo.static_header('class A(QCAlgorithm):\n    def initialize(self):\n        self.add_equity("SPY")\n')
    assert daily["resolution"] == "daily"
    code = 'UNIVERSE = ["SPY", "QQQ"]\nSTART = "2026-01-05"\nRESOLUTION = "hour"\ndef strategy(data):\n    return data.close * 0\n'
    assert sandbox.check(code)["resolution"] == "hour"
    with pytest.raises(sandbox.SandboxError, match="Hourly mode"):
        sandbox.check(code.replace('RESOLUTION = "hour"', 'RESOLUTION = "hour"\nTRADABLE_UNIVERSE = "US"'))
    with pytest.raises(sandbox.SandboxError, match="RESOLUTION"):
        sandbox.check(code.replace('"hour"', '"minute"'))


def test_hourly_loader_scope():
    with pytest.raises(ValueError, match="USD account"):
        codeserver.load_hourly(["SPY"], "2026-06-01", account="EUR")
    with pytest.raises(ValueError, match="two years"):
        codeserver.load_hourly(["ES=F", "EURUSD=X"], "2020-01-02")       # futures and FX are hourly now (§120)


def test_weekend_bars_do_not_accrue():
    # futures and FX trade on Sunday evenings: rates are per business day, so Sunday's bars accrue nothing
    idx = pd.DatetimeIndex(["2026-03-06 15:00", "2026-03-08 18:00", "2026-03-08 19:00", "2026-03-09 10:00"])  # Fri, Sun, Sun, Mon
    d = _data(idx)
    assert list(d.day_weight) == [1.0, 0.0, 0.0, 1.0]


def test_foreign_hourly_bars_convert_at_the_rate_in_force(monkeypatch):
    from api.quant import leanrun
    idx = pd.DatetimeIndex(["2026-03-02 04:00", "2026-03-02 05:00", "2026-03-02 06:00"])       # New York time
    bars = pd.DataFrame({"open": [1000.0, 1010.0, 1020.0], "high": 1030.0, "low": 990.0, "close": [1005.0, 1015.0, 1025.0],
                         "volume": 1e5}, index=idx)
    fx_utc = pd.DataFrame({"close": [0.80, 0.50]}, index=pd.DatetimeIndex(["2026-03-02 09:00", "2026-03-02 10:30"]))  # UTC
    monkeypatch.setattr(leanrun, "_yahoo_hourly", lambda t, start: fx_utc)
    out = codeserver._hourly_to_usd(bars, {"currency": "GBP", "unit_divisor": 100.0, "fx_ticker": "GBP=X"},
                                    pd.Timestamp("2026-03-01"))
    # 04:00 NY = 09:00 UTC → 0.80; 05:00 NY = 10:00 UTC → still 0.80 (the 10:30 rate is not known yet); 06:00 → 0.50
    assert list(out["close"].round(4)) == [round(10.05 / 0.80, 4), round(10.15 / 0.80, 4), round(10.25 / 0.50, 4)]
