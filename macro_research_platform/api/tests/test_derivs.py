"""Rates and FX options (api/marketdata/derivs.py), offline: the formulas against known values and parities, the curve
bootstrap, the ETF-vol sanity check, both pricers end to end on fixture data, the USD bill fallback, and the routes."""
from __future__ import annotations

import math

import pytest

from api.marketdata import derivs as dv
from api.marketdata.core import NotFound


def test_garman_kohlhagen_known_value_and_put_call_parity():
    # independent check, Black-76 on the forward: F = 1.6·e^(−0.01) = 1.58408, d1 = −0.08214, d2 = −0.16354,
    # put = e^(−0.08/3)·(1.6·N(0.16354) − F·N(0.08214)) = 0.05845
    p = dv.garman_kohlhagen(1.6, 1.6, 4 / 12, 0.08, 0.11, 0.141, call=False)
    F = 1.6 * math.exp(-0.01)
    d1 = (math.log(F / 1.6) + 0.5 * 0.141 ** 2 / 3) / (0.141 * math.sqrt(1 / 3))
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    assert p["price"] == pytest.approx(math.exp(-0.08 / 3) * (1.6 * N(-(d1 - 0.141 * math.sqrt(1 / 3))) - F * N(-d1)), abs=1e-12)
    assert p["price"] == pytest.approx(0.05845, abs=1e-4)
    c = dv.garman_kohlhagen(1.6, 1.6, 4 / 12, 0.08, 0.11, 0.141, call=True)
    parity = 1.6 * math.exp(-0.11 * 4 / 12) - 1.6 * math.exp(-0.08 * 4 / 12)
    assert c["price"] - p["price"] == pytest.approx(parity, abs=1e-12)
    assert c["delta"] - p["delta"] == pytest.approx(math.exp(-0.11 * 4 / 12), abs=1e-12)
    # vega by finite difference
    up = dv.garman_kohlhagen(1.6, 1.6, 4 / 12, 0.08, 0.11, 0.151, call=True)["price"]          # +1 vol point
    assert c["vega"] == pytest.approx(up - c["price"], rel=0.01)


def test_delta_strikes_round_trip():
    F, T, vol = 1.10, 0.25, 0.08
    K = dv.strike_for_delta(F, T, vol, 0.25, call=True)
    d1 = (math.log(F / K) + 0.5 * vol * vol * T) / (vol * math.sqrt(T))
    assert 0.5 * (1 + math.erf(d1 / math.sqrt(2))) == pytest.approx(0.25, abs=1e-9) and K > F


def test_bachelier_atm_and_parity():
    A, F, T, v = 7.5, 0.045, 1.0, 0.01
    pay = dv.bachelier(F, F, T, v, A, True)
    assert pay["price"] == pytest.approx(A * v * math.sqrt(T) / math.sqrt(2 * math.pi), rel=1e-12)
    K = 0.05
    p, r = dv.bachelier(F, K, T, v, A, True), dv.bachelier(F, K, T, v, A, False)
    assert p["price"] - r["price"] == pytest.approx(A * (F - K), abs=1e-12)                # payer − receiver = forward swap
    with pytest.raises(NotFound):
        dv.bachelier(F, K, 0, v, A, True)


def test_bootstrap_reprices_par_swaps_and_forward_swap():
    par = {1.0: 0.045, 2.0: 0.044, 5.0: 0.042, 10.0: 0.043, 30.0: 0.046}
    df = dv.bootstrap(par)
    for n, s in ((1, 0.045), (2, 0.044), (5, 0.042), (10, 0.043), (30, 0.046)):
        assert sum(df(i) for i in range(1, n + 1)) * s + df(n) == pytest.approx(1.0, abs=1e-12)  # a par swap is worth par
    f, a = dv.forward_swap(df, 0.0, 10)
    assert f == pytest.approx(0.043, abs=1e-12)                                    # spot-starting forward = par rate
    f1, a1 = dv.forward_swap(df, 1.0, 10)
    assert a1 < a and 0.035 < f1 < 0.05
    f31, _ = dv.forward_swap(df, 1.0, 30)                                          # 31y: flat zero rate past 30y
    assert dv.extrapolated(df, 1.0, 30) and not dv.extrapolated(df, 0.0, 30) and 0.035 < f31 < 0.055
    with pytest.raises(NotFound):
        dv.forward_swap(df, 10.5, 30)                                                # more than 10y past the curve


def test_etf_vol_is_used_only_when_sane():
    surf = lambda sym, max_expiries: {"term": [{"expiry": "2027-03-19", "dte": 115, "atm": 0.24}, {"expiry": "2027-01-15", "dte": 52, "atm": 0.08}]}
    ok = dv._etf_vol("JPY", 60, 0.077, surface=surf)
    assert ok["usable"] and ok["symbol"] == "FXY" and ok["atm"] == 0.08
    bad = dv._etf_vol("EUR", 110, 0.045, surface=surf)
    assert not bad["usable"] and "too thin" in bad["reason"]
    assert not dv._etf_vol("SEK", 60, 0.08)["usable"]


@pytest.fixture()
def fx_fixture(monkeypatch):
    from api.marketdata import analytics
    monkeypatch.setattr(analytics, "fx_forwards", lambda b, q: {"spot": 1.10, "pip": 0.0001,
                        "rates": {"EUR": {"rate": 0.027, "date": "2026-11-23", "series": "ECB"}, "USD": {"rate": 0.043, "date": "2026-11-23", "series": "bill"}}})
    monkeypatch.setattr(dv, "_realised", lambda sym: {"1m": 0.055, "3m": 0.045, "1y": 0.055, "as_of": "2026-11-24", "symbol": sym})
    monkeypatch.setattr(dv, "_etf_vol", lambda ccy, days, rv, surface=None: {"symbol": "FXE", "atm": 0.06, "dte": 115, "expiry": "2027-03-19",
                                                                          "usable": True, "reason": "ok"})
    monkeypatch.setattr(dv, "_cached", lambda key, ttl, fn: fn())


def test_fx_option_end_to_end(fx_fixture):
    r = dv.fx_option("eur", "usd", 90)
    T = 90 / 365
    assert r["vol"] == 0.045 and "realised 3m" in r["vol_label"]
    assert r["forward"] == pytest.approx(1.10 * (1 + 0.043 * 90 / 360) / (1 + 0.027 * 90 / 360), rel=1e-12)   # matches FRD
    assert r["strike"] == r["forward"] and r["greeks"]["delta_spot"] == pytest.approx(0.5, abs=0.02)
    assert r["premium"]["pips"] == pytest.approx(0.4 * 0.045 * math.sqrt(T) * r["forward"] * math.exp(-0.043 * T) / 0.0001, rel=0.01)
    assert r["premium"]["quote_ccy"] == pytest.approx(r["premium"]["per_unit"] * 1_000_000)
    assert dv.fx_option("EUR", "USD", 90, vol_source="etf")["vol"] == 0.06
    assert dv.fx_option("EUR", "USD", 90, vol=0.1)["vol_label"] == "your input"
    assert dv.fx_option("EUR", "USD", 20)["vol"] == 0.055                                       # short expiry → 1m realised
    with pytest.raises(NotFound):
        dv.fx_option("EUR", "USD", 0)


def test_swaption_end_to_end(monkeypatch):
    monkeypatch.setattr(dv, "_cached", lambda key, ttl, fn: fn())
    monkeypatch.setattr(dv, "_par_curve", lambda ccy: ("2026-11-23", {1.0: 0.045, 2.0: 0.044, 5.0: 0.042, 10.0: 0.043, 30.0: 0.046}))
    monkeypatch.setattr(dv, "rates_vol_sources", lambda: {"move": {"bp": 100.0}})
    r = dv.swaption("USD", 1.0, 10)
    assert r["vol_bp"] == 100.0 and "MOVE" in r["vol_label"] and r["strike"] == r["forward"]
    assert r["premium"]["bp_upfront"] == pytest.approx(r["annuity"] * 0.01 / math.sqrt(2 * math.pi) * 10000, rel=1e-9)
    assert r["grid"][3]["expiry"] == "1y" and r["grid"][3]["30y"]["extrapolated"] and not r["grid"][3]["10y"]["extrapolated"]
    assert r["grid"][5]["30y"]["extrapolated"] and not r["extrapolated"]
    assert r["grid"][3]["10y"]["straddle_bp"] == pytest.approx(2 * r["premium"]["bp_upfront"], rel=1e-9)
    rec = dv.swaption("USD", 1.0, 10, strike=0.05, payer=False, vol_bp=80)
    assert rec["vol_label"] == "your input" and rec["moneyness_bp"] == pytest.approx((0.05 - r["forward"]) * 10000)
    monkeypatch.setattr(dv, "rates_vol_sources", lambda: {})
    with pytest.raises(NotFound):
        dv.swaption("EUR", 1.0, 10)                                                     # no default vol outside USD


def test_usd_short_rate_falls_back_to_the_treasury_bill(monkeypatch):
    from api.marketdata import analytics, fixed_income
    from api.marketdata.core import Upstream

    def no_fred(key, ttl, fn):
        if key == "srate:USD":
            raise Upstream("FRED DTB3 unavailable")
        return fn()
    monkeypatch.setattr(analytics, "_cached", no_fred)
    monkeypatch.setattr(fixed_income, "treasuries", lambda: {"price_date": "2026-11-23", "securities": [
        {"type": "Bill", "ytm": 0.0431, "years": 0.26, "maturity": "2027-02-23"}, {"type": "Bill", "ytm": 0.04, "years": 0.9, "maturity": "2027-10-21"},
        {"type": "Note", "ytm": 0.047, "years": 2.0, "maturity": "2028-11-30"}]})
    r = analytics._short_rate("USD")
    assert r["rate"] == 0.0431 and r["fallback"] and "FRED DTB3 unavailable" in r["series"]
    with pytest.raises(Upstream):
        analytics._short_rate("CAD")                                                      # no fallback elsewhere


def test_routes(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    monkeypatch.setattr(dv, "fx_option", lambda *a, **k: {"pair": "EUR/USD", "args": list(a)})
    monkeypatch.setattr(dv, "swaption", lambda *a, **k: {"ccy": "USD", "args": list(a)})
    c = TestClient(app)
    r = c.get("/api/v1/mkt/ovml?base=EUR&quote=USD&days=30&type=put")
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        assert r.json()["args"][:5] == ["EUR", "USD", 30, None, False]
    assert c.get("/api/v1/mkt/ovml?type=straddle").status_code in (401, 422)
    r = c.get("/api/v1/mkt/swpt?expiry=0.5&tenor=5&type=receiver&vol_bp=90")
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        assert r.json()["args"] == ["USD", 0.5, 5, None, False, 10_000_000, 90]
