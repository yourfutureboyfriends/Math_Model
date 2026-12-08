"""The input screen's walk-forward must find a real signal, ignore noise and never train on an unknown answer."""
import numpy as np

from api.ml import input_screen as S


def _months(a=1960, z=2026):
    return [f"{y}-{m:02d}" for y in range(a, z + 1) for m in range(1, 13)]


def _data(seed=0):
    rng = np.random.default_rng(seed)
    ms = _months()
    x = rng.normal(size=len(ms))
    noise = rng.normal(size=len(ms))
    y = {m: int(v + 0.7 * e > 0) for m, v, e in zip(ms, x, rng.normal(size=len(ms)))}
    return {"signal": dict(zip(ms, x)), "noise": dict(zip(ms, noise))}, y


def test_a_real_signal_is_found_in_every_era_and_noise_is_not():
    X, y = _data()
    good = S.walk_forward(X, y, ["signal"], horizon=6)
    bad = S.walk_forward(X, y, ["noise"], horizon=6)
    assert good["all"]["auroc"] > 0.8 and good["every_era_positive"]
    assert abs(bad["all"]["auroc"] - 0.5) < 0.06 and bad["all"]["brier_skill"] < 0.01


def test_training_months_only_include_answers_known_before_the_year():
    ms = np.array(["2009-05", "2009-06", "2009-07", "2010-01"])
    # a 6-month answer for May 2009 is known in Nov 2009 and published by Dec 2009; June's not until Jan 2010
    assert list(S.known_by(2010, ms, 6)) == [True, False, False, False]
    assert list(S.known_by(2010, np.array(["2008-01"]), 24)) == [False]      # Jan 2010 + publication: too late


def test_raw_auroc_shows_direction():
    X, y = _data(1)
    r = S.raw_auroc(X, y, ["signal"])
    assert all(v > 0.8 for v in r["signal"].values() if v is not None)
    flipped = {"neg": {m: -v for m, v in X["signal"].items()}}
    assert all(v < 0.2 for v in S.raw_auroc(flipped, y, ["neg"])["neg"].values() if v is not None)
