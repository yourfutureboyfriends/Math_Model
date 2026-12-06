"""More LEAN framework models (§135): optimisers, mean-variance / Black-Litterman / sector / accumulative /
mean-reversion portfolio construction, the sector-exposure risk model and pairs-trading alphas."""
import numpy as np
import pandas as pd
import pytest

from api.quant import codelab, qcalgo
from api.tests.test_qcalgo import _data, _run

SECTORS = {"AAA": {"sector": "Technology"}, "BBB": {"sector": "Technology"}, "CCC": {"sector": "Energy"}}


def _sector_data(**k):
    d = _data(tickers=("AAA", "BBB", "CCC"), **k)
    d.instruments = SECTORS
    return d


def _algo(pcm: str, alpha: str = "ConstantAlphaModel(InsightType.PRICE, InsightDirection.UP, timedelta(days=5))",
          risk: str = "NullRiskManagementModel()", tickers=("AAA", "BBB", "CCC"), extra: str = "") -> str:
    adds = "".join(f'        self.add_equity("{t}")\n' for t in tickers)
    return (f"{extra}\nclass F(QCAlgorithm):\n    def initialize(self):\n        self.set_start_date(2019, 6, 3)\n"
            f"        self.set_cash(100000)\n{adds}        self.set_alpha({alpha})\n"
            f"        self.set_portfolio_construction({pcm})\n        self.add_risk_management({risk})\n")


def _weights(algo, tickers=("AAA", "BBB", "CCC")):
    tpv = algo.portfolio.total_portfolio_value
    return {t: algo.portfolio[t].holdings_value / tpv for t in tickers}


def test_optimisers_minimum_variance_and_maximum_sharpe():
    rng = np.random.default_rng(0)
    r = pd.DataFrame({"LOW": rng.normal(0.0005, 0.005, 400), "HIGH": rng.normal(0.0005, 0.03, 400)})
    w = qcalgo.MinimumVariancePortfolioOptimizer(0, 1, target_return=None).optimize(r)
    assert w.sum() == pytest.approx(1) and w[0] > 0.9                    # the calm asset dominates
    # an unreachable target return falls back to minimum variance instead of failing
    w2 = qcalgo.MinimumVariancePortfolioOptimizer(0, 1, target_return=0.5).optimize(r)
    assert w2.sum() == pytest.approx(1) and w2[0] > 0.9
    ms = qcalgo.MaximumSharpeRatioPortfolioOptimizer(0, 1).optimize(r, np.array([0.001, 0.003]), r.cov().to_numpy())
    assert ms.sum() == pytest.approx(1) and np.all(ms >= -1e-9)
    assert qcalgo._simplex(np.array([0.7, 0.6, -0.2])) == pytest.approx([0.55, 0.45, 0.0])


def test_black_litterman_posterior_moves_towards_the_view():
    rng = np.random.default_rng(1)
    r = pd.DataFrame(rng.normal(0, 0.01, (250, 3)), columns=["AAA", "BBB", "CCC"])
    m = qcalgo.BlackLittermanOptimizationPortfolioConstructionModel()
    prior, _ = m.posterior(r, [])
    view = qcalgo.Insight.price("BBB", 5, qcalgo.InsightDirection.UP, magnitude=0.02)
    post, cov = m.posterior(r, [view])
    assert post[1] > prior[1] + 0.005 and cov.shape == (3, 3)
    down = qcalgo.Insight.price("BBB", 5, qcalgo.InsightDirection.DOWN, magnitude=0.02)
    assert m.posterior(r, [down])[0][1] < prior[1]


@pytest.mark.parametrize("pcm", ["MeanVarianceOptimizationPortfolioConstructionModel(portfolio_bias=PortfolioBias.LONG)",
                                 "BlackLittermanOptimizationPortfolioConstructionModel(portfolio_bias=PortfolioBias.LONG)"])
def test_optimised_models_run_end_to_end(pcm):
    res, algo = _run(_algo(pcm), _data(tickers=("AAA", "BBB", "CCC")))
    w = _weights(algo)
    assert all(v >= -1e-9 for v in w.values()) and 0.9 < sum(w.values()) < 1.01


def test_header_marks_the_new_models_approximated_not_unsupported():
    h = qcalgo.static_header(_algo("SectorWeightingPortfolioConstructionModel()",
                                   "PearsonCorrelationPairsTradingAlphaModel()",
                                   "MaximumSectorExposureRiskManagementModel(0.3)"))
    assert not [r for r in h["report"] if r["level"] == "unsupported"]
    assert {r["feature"] for r in h["report"] if r["level"] == "approximated"} >= {
        "SectorWeightingPortfolioConstructionModel", "PearsonCorrelationPairsTradingAlphaModel",
        "MaximumSectorExposureRiskManagementModel"}


def test_sector_weighting_splits_by_sector_then_within():
    _, algo = _run(_algo("SectorWeightingPortfolioConstructionModel()"), _sector_data())
    w = _weights(algo)
    assert w["CCC"] == pytest.approx(0.5, abs=0.04)                     # Energy alone gets half
    assert w["AAA"] == pytest.approx(0.25, abs=0.03) and w["BBB"] == pytest.approx(0.25, abs=0.03)


def test_sector_exposure_risk_caps_a_sector():
    _, algo = _run(_algo("EqualWeightingPortfolioConstructionModel()",
                         risk="MaximumSectorExposureRiskManagementModel(0.30)"), _sector_data())
    w = _weights(algo)
    assert w["AAA"] + w["BBB"] <= 0.31                                   # Technology held to 30%
    assert w["CCC"] == pytest.approx(1 / 3, abs=0.04)                    # Energy under the cap is untouched
    with pytest.raises(ValueError):
        qcalgo.MaximumSectorExposureRiskManagementModel(0)


def test_accumulative_insights_add_up():
    alpha = '''
class Daily(AlphaModel):
    def update(self, algorithm, data):
        return [Insight.price("AAA", timedelta(days=10), InsightDirection.UP)] if "AAA" in data else []
'''
    _, algo = _run(_algo("AccumulativeInsightPortfolioConstructionModel(percent=0.03)", "Daily()", tickers=("AAA",),
                         extra=alpha), _data(tickers=("AAA",)))
    assert _weights(algo, ("AAA",))["AAA"] == pytest.approx(0.30, abs=0.03)   # ten live insights × 3%


def test_mean_reversion_is_long_only_and_fully_invested():
    _, algo = _run(_algo("MeanReversionPortfolioConstructionModel()"), _data(tickers=("AAA", "BBB", "CCC")))
    w = _weights(algo)
    assert all(v >= -1e-9 for v in w.values()) and 0.9 < sum(w.values()) < 1.01


def test_pearson_pairs_picks_the_correlated_pair_and_trades_it():
    rng = np.random.default_rng(3)
    n = 400
    idx = pd.bdate_range("2019-01-01", periods=n)
    base = np.cumsum(rng.normal(0, 0.01, n))
    spread = np.sin(np.arange(n) / 9) * 0.04                            # a mean-reverting gap between the twins
    close = pd.DataFrame({"AAA": 100 * np.exp(base + spread), "BBB": 100 * np.exp(base + rng.normal(0, 0.001, n)),
                          "CCC": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))}, index=idx)
    data = codelab.Data(close, close.shift(1).fillna(close.iloc[0]), close * 1.004, close * 0.996,
                        pd.DataFrame(5e6, index=idx, columns=close.columns))
    res, algo = _run(_algo("EqualWeightingPortfolioConstructionModel()",
                           "PearsonCorrelationPairsTradingAlphaModel(lookback=60, threshold=1)"), data)
    alpha = algo._ql_framework.alphas[0]
    assert alpha.best_pair == ("AAA", "BBB") and list(alpha.pairs) == [("AAA", "BBB")]
    assert algo._ql_framework.count >= 4 and res["execution"]["algorithm"]["orders"] >= 4
    assert not algo.portfolio["CCC"].invested
