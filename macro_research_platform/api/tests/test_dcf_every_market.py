"""DCF outside the US (2026-11-29): a non-US listing's own beta is measured against its home index, not the S&P 500;
statements filed in another currency than Yahoo's summary are put on one basis; every currency has a long-run growth
ceiling."""
import pytest

from api.marketdata import core, dcf, security


def test_home_index_beta_for_local_listings(monkeypatch):
    seen = {}

    def fake_beta(symbol, benchmark=None, period="2y", freq="W"):
        seen.update(symbol=symbol, benchmark=benchmark, period=period, freq=freq)
        return {"beta": 0.9, "observations": 60}

    monkeypatch.setattr(security, "beta", fake_beta)
    b = dcf.home_regression_beta("SHEL.L")
    assert seen == {"symbol": "SHEL.L", "benchmark": "^FTSE", "period": "5y", "freq": "M"}
    assert b["adjusted"] == pytest.approx(0.67 * 0.9 + 0.33) and "FTSE 100" in b["source"]
    assert dcf.home_regression_beta("2222.SR")["index"] == "^TASI.SR"
    assert dcf.home_regression_beta("TSM") is None                    # an ADR: industry beta alone
    assert dcf.home_regression_beta("AAPL") is None
    monkeypatch.setattr(security, "beta", lambda *a, **k: {"beta": 0.9, "observations": 20})
    assert dcf.home_regression_beta("SHEL.L") is None                 # too short a history
    monkeypatch.setattr(security, "beta", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no data")))
    assert dcf.home_regression_beta("SHEL.L") is None


def test_summary_amounts_follow_the_statement_currency(monkeypatch):
    monkeypatch.setattr(core, "to_usd", lambda amount, ccy: amount * {"BRL": 0.2, "USD": 1.0}[ccy])
    out = {"currency": "BRL", "cash": 100.0, "debt": 500.0, "operating_cash_flow": 50.0}
    dcf._rebase_summary_currency(out, "USD")
    assert out["currency"] == "USD" and out["cash"] == pytest.approx(20) and out["debt"] == pytest.approx(100)
    assert out["operating_cash_flow"] == pytest.approx(10) and out["summary_fx"] == pytest.approx(0.2)
    assert "BRL" in out["currency_note"]
    for ccy in ("BRL", None, "mixed:BRL/USD"):                        # same, unknown or mixed: untouched
        same = {"currency": "BRL", "cash": 100.0}
        dcf._rebase_summary_currency(same, ccy)
        assert same == {"currency": "BRL", "cash": 100.0}
    with pytest.raises(dcf.NotFound):                                 # a mixed basis is still rejected
        dcf._validate_statement_currency({"currency": "BRL"}, {"currency": "mixed:BRL/USD"})


def test_every_currency_has_a_growth_ceiling():
    assert dcf.lr_nominal_growth("EUR") == dcf.LR_NOMINAL_GROWTH["EUR"]
    assert dcf.lr_nominal_growth("SAR") == dcf.LR_NOMINAL_GROWTH["USD"]             # pegged to the dollar
    assert dcf.lr_nominal_growth("IDR") == pytest.approx(1.03 * 1.02 - 1, abs=1e-4)  # inflation + 2% real
    assert dcf.lr_nominal_growth("XXX") is None
    for ccy in set(dcf.LT_INFLATION) | dcf.PEGGED_USD:
        assert dcf.lr_nominal_growth(ccy) is not None
    assert dcf.default_terminal_growth({"currency": "SAR", "risk_free": 0.047}) == dcf.LR_NOMINAL_GROWTH["USD"]


def test_estimates_in_the_trading_currency_are_converted(monkeypatch):
    monkeypatch.setattr(core, "to_usd", lambda amount, ccy: amount * {"INR": 0.0113, "USD": 1.0, "BRL": 0.187}[ccy])
    infy = {"currency": "USD", "price_currency": "INR"}
    f, ccy = dcf.estimate_fx(infy, 1.95e12 / 20.16e9)                  # rupee estimates, dollar accounts
    assert ccy == "INR" and 0.55 < 1.95e12 * f / 20.16e9 < 1.8
    petr = {"currency": "USD", "price_currency": "BRL", "summary_currency": "BRL"}
    assert dcf.estimate_fx(petr, 672e9 / 89.2e9)[1] == "BRL"
    assert dcf.estimate_fx({"currency": "KRW", "price_currency": "KRW"}, 2.17) is None   # same currency: no excuse


def test_stale_sec_filings_are_not_used():
    from datetime import date
    today = date(2026, 11, 29)
    assert dcf.edgar_stale("2011-09-30", today)                       # Petrobras: US-GAAP tags stopped in 2011
    assert not dcf.edgar_stale("2026-09-30", today)
    assert not dcf.edgar_stale(None, today) and not dcf.edgar_stale("n/a", today)


def test_holding_companies_go_to_review():
    base = {"currency": "USD", "cash": 1.0, "debt": 10.0, "ebit": 5.0, "net_capex_to_revenue": 0.1, "market_cap": 100.0}
    s = dcf.model_suitability({**base, "investments": 63.0}, "fcff")                       # Prosus: 63% in Tencent
    assert s["status"] == "review_required" and any("holding company" in r for r in s["reasons"])
    s = dcf.model_suitability({**base, "investments": 1.0, "ebit": -5.0, "debt": 200.0}, "fcff")   # SoftBank
    assert any("net asset value" in r for r in s["reasons"])
    assert dcf.model_suitability({**base, "investments": 41.0}, "fcff")["status"] == "standard_model"   # Toyota


def test_two_stage_growth_decays_and_big_multiples_are_flagged():
    from api.tests.test_dcf_refinements import base
    v = dcf.value(base(growth=0.40, growth_y1=0.34))
    g = [r["growth"] for r in v["projection"]]
    hg = dcf.HIGH_GROWTH_YEARS
    gT, n = v["assumptions"]["terminal_growth"], v["assumptions"]["years"] - hg
    assert g[hg] == pytest.approx(gT + (0.40 - gT) * dcf.decay_weight(1, n, dcf.GROWTH_HALF_LIFE, land=True))
    assert g[-1] == pytest.approx(gT) and all(a >= b for a, b in zip(g[1:], g[2:]))         # lands on g∞, only falls
    assert dcf.decay_weight(1, 7, 2.0) == pytest.approx(0.5 ** 0.5)                         # three-stage: plain decay
    assert v["assumptions"]["growth_half_life"] == dcf.GROWTH_HALF_LIFE
    assert any("revenue growing" in c for c in v["checks"])
    assert not any("revenue growing" in c for c in dcf.value(base(growth=0.05, growth_y1=0.05))["checks"])


def test_a_real_step_change_in_revenue_is_kept():
    assert dcf.same_basis(333.6e12, 333.6e12) and dcf.same_basis(330e12, 333.6e12)      # Samsung: the analysts' year-ago = reported
    assert not dcf.same_basis(5.06e12, 10.6e12)                                         # a different basis
    assert not dcf.same_basis(None, 10.6e12) and not dcf.same_basis(1.0, 0)


def test_deep_cyclical_peak():
    samsung = {"cyclical": True, "margin": 0.4613, "margin_history": [0.1307, 0.1088, 0.0254, 0.1435]}
    nvidia = {"cyclical": True, "margin": 0.6521, "margin_history": [0.62, 0.6038, 0.54]}
    assert dcf.deep_cyclical_peak(samsung) and not dcf.deep_cyclical_peak(nvidia)
    assert not dcf.deep_cyclical_peak({**samsung, "cyclical": False}) and not dcf.deep_cyclical_peak({**samsung, "margin_history": []})
