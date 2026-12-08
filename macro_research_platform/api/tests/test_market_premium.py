"""Market-implied country premium (api/marketdata/market_premium.py): the US reproduces Damodaran's implied premium,
other markets add their own implied premium within [sovereign-based, sovereign-based + MAX_EXCESS]."""
import pytest

from api.marketdata import dcf
from api.marketdata import market_premium as mp


@pytest.fixture()
def markets(monkeypatch):
    pe = {"IVV": 23.2, "EWJ": 14.5, "INDA": 23.6, "EWY": 9.2}
    rf = {"USD": 0.0447, "JPY": 0.021, "INR": 0.0551, "KRW": 0.0379}
    monkeypatch.setattr(mp, "_trailing_pe", lambda fund: pe.get(fund))
    monkeypatch.setattr(dcf, "risk_free", lambda ccy: {"rate": rf.get((ccy or "USD").upper())})
    return pe, rf


def test_the_us_anchor_reproduces_the_implied_premium(markets):
    pe, rf = markets
    g = mp.us_real_growth(0.0379, pe["IVV"], rf["USD"])
    assert mp.implied_premium(1 / pe["IVV"], dcf.LT_INFLATION["USD"], g, rf["USD"]) == pytest.approx(0.0379)
    assert mp.for_country("United States", 0.0379) is None


def test_cheaper_markets_price_a_higher_premium(markets):
    jp = mp.for_country("Japan", 0.0379)
    assert jp["fund"] == "EWJ" and jp["real_growth"] == pytest.approx(0.025 - 0.015)       # Japan's long-run real growth
    assert jp["total"] == pytest.approx(1 / 14.5 + 0.015 + 0.01 - 0.021, abs=1e-4)
    assert jp["total"] > 0.0356 + 0.0091                                                  # above mature + sovereign


def test_calibrated_premium_is_bounded():
    assert mp.calibrate(0.0447, 0.0729) == 0.0729
    assert mp.calibrate(0.0641, 0.046) == 0.0641                                          # India: never below sovereign
    assert mp.calibrate(0.042, 0.108) == pytest.approx(0.042 + mp.MAX_EXCESS)             # Korea's boom earnings: capped
    assert mp.calibrate(0.05, None) == 0.05


def test_unavailable_inputs_fall_back(monkeypatch, markets):
    monkeypatch.setattr(mp, "_trailing_pe", lambda fund: None)
    assert mp.for_country("Japan", 0.0379) is None
    assert mp.for_country("Atlantis", 0.0379) is None and mp.for_country("Japan", None) is None


def test_dcf_uses_the_higher_premium(monkeypatch):
    monkeypatch.setattr(mp, "for_country", lambda country, us: {"total": 0.0729, "source": "test"})
    out = {"country": "Japan", "erp_implied": 0.0379, "erp_implied_mature": 0.0356}
    assert dcf._market_calibrated_crp(out, 0.0091) == pytest.approx(0.0729 - 0.0356)
    assert out["country_risk_premium"] == pytest.approx(0.0373) and "home-market implied" in out["country_risk_source"]
    monkeypatch.setattr(mp, "for_country", lambda country, us: {"total": 0.03, "source": "test"})
    out = {"country": "Taiwan", "erp_implied": 0.0379, "erp_implied_mature": 0.0356}
    assert dcf._market_calibrated_crp(out, 0.0078) == 0.0078 and "country_risk_premium" not in out
    assert dcf.COUNTRY_PREMIUM_BASIS == "market_calibrated"
