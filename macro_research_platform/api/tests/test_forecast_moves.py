"""What moved each forecast (api/ml/forecast_moves.py): exact logit pieces, HAC band, month helpers."""
import numpy as np

from api.ml import forecast_moves as M


def _fit_logit(n=600, seed=0):
    from api.ml.engine import Logit
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, 3)) * [1.0, 2.0, 0.5] + [0, 1, -1]
    z = 0.8 * X[:, 0] - 0.4 * X[:, 1] + 1.5 * X[:, 2]
    y = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(float)
    m = Logit().fit(X, y)
    return m, X, y


def test_pieces_are_exact_in_the_logit_and_sum_to_the_change():
    m, X, _ = _fit_logit()
    beta, b0 = m.m.coef_[0], m.m.intercept_[0]
    ch = {"beta": beta, "b0": b0, "mu": m.mu, "sd": m.sd, "platt": [0.3, 0.9]}
    x0, x1 = X[10], X[20]
    p0, p1 = M._prob(ch, x0), M._prob(ch, x1)
    parts = M.contributions(beta, m.sd, x0, x1, 0.9, p0, p1)
    lg = lambda p: np.log(p / (1 - p))
    assert abs(parts["logit"].sum() - (lg(p1) - lg(p0))) < 1e-9          # exact through the Platt map
    assert abs(parts["pp"].sum() - (p1 - p0)) < 1e-12
    raw = m.predict(np.vstack([x0, x1]))
    assert abs(M._prob({**ch, "platt": None}, x1) - raw[1]) < 1e-9          # rebuilt logit = the engine's Logit
    zero = M.contributions(beta, m.sd, x0, x0, 0.9, p0, p0)
    assert not zero["pp"].any()


def test_hac_covariance_is_symmetric_and_grows_with_overlap():
    m, X, y = _fit_logit()
    Z = np.column_stack([np.ones(len(y)), (X - m.mu) / m.sd])
    p = 1 / (1 + np.exp(-(Z @ np.r_[m.m.intercept_[0], m.m.coef_[0]])))
    pen = np.r_[0.0, np.ones(3)]
    c0, c6 = M.hac_cov(Z, y, p, pen, 0), M.hac_cov(Z, y, p, pen, 6)
    assert np.allclose(c0, c0.T) and np.all(np.linalg.eigvalsh(c0) > 0)
    # serially correlated scores (overlapping outcomes) widen the band: duplicate every row so neighbours agree
    Zd, yd, pd = np.repeat(Z, 3, 0), np.repeat(y, 3), np.repeat(p, 3)
    assert np.trace(M.hac_cov(Zd, yd, pd, pen, 6)) > np.trace(M.hac_cov(Zd, yd, pd, pen, 0))
    assert c6.shape == c0.shape


def test_band_contains_the_forecast_and_is_ordered_even_with_a_reversing_map():
    m, X, _ = _fit_logit()
    base = {"beta": m.m.coef_[0], "b0": m.m.intercept_[0], "mu": m.mu, "sd": m.sd, "cov": np.eye(4) * 0.01}
    for platt in ([0.0, 1.0], [0.1, -0.4]):
        ch = {**base, "platt": platt}
        lo, hi = M._band(ch, X[5])
        assert lo <= M._prob(ch, X[5]) <= hi and lo < hi


def test_month_helpers():
    assert M._shift("2026-01", -1) == "2025-12" and M._shift("2025-12", 13) == "2027-01"
    assert M._months_between("2026-10", "2026-12") == 2 and M._months_between("2025-11", "2026-02") == 3
