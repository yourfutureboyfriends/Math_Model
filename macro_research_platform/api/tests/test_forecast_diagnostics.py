"""Forecast diagnostics: MCS, Diebold–Mariano, Murphy decomposition, fluctuation test (api/ml/forecast_diagnostics.py)."""
import numpy as np

from api.ml import forecast_diagnostics as F


def _months(n, start=1985):
    return [f"{start + i // 12}-{i % 12 + 1:02d}" for i in range(n)]


def _world(n=480, seed=0):
    rng = np.random.default_rng(seed)
    signal = rng.normal(size=n)
    p_true = 1 / (1 + np.exp(-(signal * 1.5 - 0.5)))
    y = (rng.random(n) < p_true).astype(float)
    return rng, signal, p_true, y


def test_hac_variance_lag_zero_is_sample_variance():
    d = np.random.default_rng(1).normal(size=300)
    assert abs(F.hac_variance(d, 0) - np.var(d)) < 1e-12
    assert F.hac_variance(d, 5) > 0


def test_diebold_mariano_finds_the_better_model_only():
    rng, _, p_true, y = _world()
    good = np.clip(p_true + rng.normal(0, 0.02, len(y)), 0.01, 0.99)
    bad = np.full(len(y), y.mean())
    lg, lb = (good - y) ** 2, (bad - y) ** 2
    better = F.diebold_mariano(lb, lg, horizon=3)
    worse = F.diebold_mariano(lg, lb, horizon=3)
    assert better["p"] < 0.01 and better["mean_gain"] > 0
    assert worse["p"] > 0.99
    assert F.diebold_mariano(lg, lg, 3)["stat"] is None          # identical losses: no test


def test_murphy_decomposition_adds_up_and_flags_miscalibration():
    rng, _, p_true, y = _world(4000)
    calibrated = F.murphy(p_true, y)
    total = calibrated["reliability"] - calibrated["resolution"] + calibrated["uncertainty"] + calibrated["within_bin"]
    assert abs(total - calibrated["brier"]) < 1e-4
    shifted = F.murphy(np.clip(p_true + 0.25, 0, 1), y)
    assert shifted["reliability"] > 5 * calibrated["reliability"]
    assert sum(b["count"] for b in calibrated["curve"]) == len(y)


def test_block_indices_are_circular_blocks():
    idx = F.block_indices(50, 12, 30, seed=3)
    assert idx.shape == (30, 50)
    row = idx[0]
    assert all((row[i + 1] - row[i]) % 50 == 1 for i in range(11))  # first block is consecutive (mod n)


def test_mcs_drops_a_clearly_worse_model_and_keeps_equals():
    rng, _, p_true, y = _world()
    a = np.clip(p_true + rng.normal(0, 0.03, len(y)), 0.01, 0.99)
    b = np.clip(p_true + rng.normal(0, 0.03, len(y)), 0.01, 0.99)
    junk = np.clip(1 - p_true, 0.01, 0.99)
    L = np.column_stack([(a - y) ** 2, (b - y) ** 2, (junk - y) ** 2])
    res = F.model_confidence_set(L, ["a", "b", "junk"], draws=500)
    assert "junk" not in res["members"] and {"a", "b"} <= set(res["members"])
    assert res["eliminated_in_order"][0] == "junk"
    assert max(res["p_values"].values()) == 1.0
    assert res["p_values"]["junk"] < 0.10


def test_fluctuation_dates_an_edge_that_appears_later():
    rng, _, p_true, y = _world(480)
    n = len(y)
    base = np.full(n, y.mean())
    model = base.copy()
    model[n // 2:] = np.clip(p_true[n // 2:], 0.01, 0.99)           # skilful only in the second half
    months = _months(n)
    f = F.fluctuation((base - y) ** 2, (model - y) ** 2, months, horizon=1)
    assert f["significantly_better_windows"] > 0
    assert f["first_better_end"] > months[n // 2]
    assert 2.2 < f["critical"] < 3.4 and len(f["series"]) <= 241


def test_analyse_end_to_end():
    rng, _, p_true, y = _world(360)
    months = _months(len(y))
    models = {"champion": np.full(len(y), 0.4),
              "smart": np.clip(p_true + rng.normal(0, 0.03, len(y)), 0.01, 0.99),
              "broken": [float("nan")] * len(y)}                      # non-finite forecasts are left out
    out = F.analyse(models, y, months, horizon=3, known_after=4, names={"smart": "Smart"}, draws=300)
    assert out["ranked"][0] == "smart" and "broken" not in out["models"]
    assert out["models"]["smart"]["name"] == "Smart"
    assert out["models"]["smart"]["dm_vs_champion"]["p"] < 0.05
    assert "smart" in out["significant_vs_base"]
    assert out["mcs"]["full"]["members"] == ["smart"]
    assert out["models"]["smart"]["skill"] > 0.2


def test_horizon_from_task_name():
    assert F.horizon_of("recession_12m", 24) == 12
    assert F.horizon_of("odd_task", 5) == 5


def test_decision_value_bounds():
    rng, _, p_true, y = _world(2000)
    obar = float(y.mean())
    perfect = F.decision_value(y * 0.98 + 0.01, y, obar)
    assert all(abs(c["value"] - 1) < 1e-9 for c in perfect["curve"])
    flat = F.decision_value(np.full(len(y), obar), y, obar)
    assert max(c["value"] for c in flat["curve"]) <= 1e-9          # the base rate itself adds no value
    skilful = F.decision_value(p_true, y, obar)
    assert 0 < skilful["peak"] < 1 and skilful["useful_share"] > 0.3
    assert skilful["useful_from"] < skilful["peak_alpha"] < skilful["useful_to"]
    # peak value sits near the base rate for a calibrated forecast (Richardson 2000)
    assert abs(skilful["peak_alpha"] - obar) < 0.15


def test_analyse_reports_decision_value():
    rng, _, p_true, y = _world(240)
    out = F.analyse({"champion": np.full(len(y), 0.4), "smart": np.clip(p_true, 0.01, 0.99)}, y, _months(len(y)),
                    horizon=3, known_after=4, draws=200)
    assert out["models"]["smart"]["value"]["peak"] > out["models"]["champion"]["value"]["peak"]


def test_conditional_ability_detects_an_edge_only_in_risky_states():
    rng = np.random.default_rng(5)
    n = 480
    state = rng.random(n)                                             # how risky the outlook looked
    noise = rng.normal(0, 0.02, n)
    gain = np.where(state > 2 / 3, 0.05, 0.0) + noise                 # the model helps only in high-risk months
    base_loss = np.full(n, 0.2)
    res = F.conditional_ability(base_loss, base_loss - gain, state, horizon=1)
    assert res["p"] < 0.01 and res["edge_grows_with_risk"] and res["reading"].startswith("better when risk is")
    assert "high" in res["helps_in"]
    worse = F.conditional_ability(base_loss, base_loss + 0.03 + 0.05 * state + noise, state, horizon=1)
    assert worse["reading"] == "worse in every state" and worse["helps_in"] == []
    high = next(b for b in res["by_risk"] if b["risk"] == "high")
    low = next(b for b in res["by_risk"] if b["risk"] == "low")
    assert high["mean_gain"] > 0.04 and abs(low["mean_gain"]) < 0.01
    flat = F.conditional_ability(base_loss, base_loss - noise, state, horizon=1)
    assert flat["p"] > 0.01
    assert F.conditional_ability(base_loss, base_loss, state, 1) is None


def test_consistency_bands_flag_a_real_calibration_miss():
    rng, _, p_true, y = _world(4000)
    good = F.murphy(p_true, y)
    bad = F.murphy(np.clip(p_true + 0.2, 0, 1), y)
    assert good["bins_outside_band"] <= 2
    assert bad["bins_outside_band"] >= 4
    c = good["curve"][0]
    assert c["band"][0] <= c["band"][1]


def test_episodes_count_catches_delays_and_false_alarms():
    months = _months(12)
    y = np.array([0, 0, 1, 1, 1, 0, 0, 0, 1, 1, 0, 0], float)
    p = np.array([.1, .1, .2, .7, .8, .1, .6, .6, .1, .1, .1, .1])
    e = F.episodes(p, y, months, 0.5)
    assert e["episodes"] == 2 and e["caught"] == 1
    assert e["runs"][0]["delay"] == 1 and e["runs"][0]["first_warning"] == months[3]
    assert e["false_alarm_runs"] == 1
    assert e["hit_rate"] == 0.4 and e["precision"] == 0.5
    assert e["false_positive_rate"] == round(2 / 7, 3)
