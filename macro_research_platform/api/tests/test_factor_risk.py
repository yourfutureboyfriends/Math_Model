"""Factor risk model: EWMA covariance, position fits, the factor / specific decomposition adding up, Euler risk
contributions summing to one, stress tests, the forecast bias check, and the assembly on synthetic prices (a stock
built from known loadings is recovered, a short history is listed as not modelled)."""
import math

import numpy as np
import pandas as pd
import pytest

from api import factor_risk_model as frm
from api.calculations import factor_risk as fr


def test_ewma_weights_and_covariance():
    w = fr.ewma_weights(200, 63)
    assert w.sum() == pytest.approx(1) and w[-1] > w[0] and w[-1] / w[-64] == pytest.approx(2, rel=1e-6)
    rng = np.random.default_rng(0)
    R = rng.multivariate_normal([0, 0], [[4e-4, 1e-4], [1e-4, 1e-4]], size=4000)
    C = fr.ewma_cov(R, halflife=2000)
    assert C[0, 0] == pytest.approx(4e-4, rel=0.1) and C[0, 1] == pytest.approx(1e-4, rel=0.2)


def test_fit_recovers_betas_and_specific_variance():
    rng = np.random.default_rng(1)
    X = rng.normal(0, 0.01, (600, 2))
    y = 1.3 * X[:, 0] - 0.4 * X[:, 1] + rng.normal(0, 0.02, 600)
    f = fr.fit_position(y, X, halflife=10_000)
    assert f["beta"][0] == pytest.approx(1.3, abs=0.15) and f["beta"][1] == pytest.approx(-0.4, abs=0.15)
    assert f["specific_var"] == pytest.approx(4e-4, rel=0.15)


def test_decomposition_adds_up_and_stress():
    B = np.array([[1.2, 0.0], [0.8, 0.5], [0.0, 1.0]])
    F = np.array([[1e-4, 2e-5], [2e-5, 4e-5]])
    s = np.array([1e-4, 2e-4, 5e-5])
    x = np.array([1e6, -5e5, 2e5])
    d = fr.decompose(x, B, F, s)
    Sigma = B @ F @ B.T + np.diag(s)
    assert d["total_var"] == pytest.approx(x @ Sigma @ x)
    assert d["factor_var"] + d["specific_var"] == pytest.approx(d["total_var"])
    assert d["factor_contrib"].sum() + d["specific_contrib"] == pytest.approx(1)
    assert d["position_contrib"].sum() == pytest.approx(1)
    st = fr.stress(d["exposures"], F, 0)
    assert st["alone"] == pytest.approx(d["exposures"][0] * 2 * 0.01)
    assert st["correlated"] == pytest.approx((d["exposures"] @ F[:, 0]) / 0.01 * 2)
    assert fr.var_95(1000) == pytest.approx(1644.9)
    assert fr.correlation(F)[0, 1] == pytest.approx(2e-5 / math.sqrt(1e-4 * 4e-5))


def test_bias_stat():
    rng = np.random.default_rng(2)
    assert fr.bias_stat(rng.normal(0, 100, 500), 100) == pytest.approx(1, abs=0.1)
    assert fr.bias_stat(rng.normal(0, 200, 500), 100) == pytest.approx(2, abs=0.2)
    assert fr.bias_stat([1, 2, 3], 1) is None


def _rets(n=400, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-11-01", periods=n)
    cols = {t: rng.normal(0, 0.01, n) for t in ("SPY", "IWM", "IWD", "IWF", "MTUM", "TLT", "HYG", "IEF", "DBC", "UUP", "^VIX", "XLK")}
    cols["IWM"] = cols["SPY"] + rng.normal(0, 0.005, n)
    cols["XLK"] = cols["SPY"] + rng.normal(0, 0.006, n)
    df = pd.DataFrame(cols, index=idx)
    df["AAA"] = 1.1 * df["SPY"] + 0.9 * (df["XLK"] - df["SPY"]) + rng.normal(0, 0.012, n)
    df["BBB"] = 0.2 * df["SPY"] + rng.normal(0, 0.02, n)
    df["NEW"] = np.where(np.arange(n) > n - 60, rng.normal(0, 0.01, n), np.nan)
    return df


def test_model_on_synthetic_prices():
    rets = _rets()
    pos = [{"symbol": "AAA", "market_value": 600_000, "book": "Equity"}, {"symbol": "BBB", "market_value": 400_000, "book": "Macro"},
           {"symbol": "NEW", "market_value": 50_000, "book": "Macro"}]
    o = frm.model(pos, rets, {"AAA": "XLK", "BBB": None, "NEW": None}, nav=2_000_000)
    assert o["available"] and [s["symbol"] for s in o["not_modelled"]] == ["NEW"]
    aaa = next(p for p in o["positions"] if p["symbol"] == "AAA")
    assert aaa["loadings"]["equity"] == pytest.approx(1.1, abs=0.15) and aaa["loadings"]["sector:XLK"] == pytest.approx(0.9, abs=0.2)
    bbb = next(p for p in o["positions"] if p["symbol"] == "BBB")
    assert "sector:XLK" not in bbb["loadings"]                                          # only its own sector, and it has none
    assert sum(p["contribution"] for p in o["positions"]) == pytest.approx(1)
    assert sum(f["contribution"] for f in o["factors"]) + o["forecast"]["specific_share"] == pytest.approx(1)
    assert o["forecast"]["annual_vol_pct_nav"] == pytest.approx(o["forecast"]["annual_vol"] / 2_000_000)
    assert 0.6 < o["bias"]["stat"] < 1.5 and o["bias"]["days"] == 60
    assert o["factors"][0]["factor"] == "equity"
    assert frm.model([], rets, {}, None)["available"] is False
