"""Whole-system visualizer payload (api/ml/system_view.py)."""
from api.ml import system_view as S


def _history():
    return {"task": "recession_12m", "months": ["2020-01", "2020-02"], "outcome": [0, None],
            "models": {"champion": [0.1, 0.2], "forest": [0.3, 0.4], "regime_switch": [0.05, 0.5],
                       "average": [0.15, 0.37], "top5": [0.2, 0.3]},
            "names": {"champion": "Logistic", "forest": "Forest", "average": "Average", "top5": "Best five"},
            "top5_members": {"2020": ["champion", "forest"]}}


def test_build_wires_inputs_models_combinations_and_served():
    result = {"title": "Recession", "month": "2026-12", "signal": {"model": "champion", "probability": 0.08},
              "models": {"champion": {"probability": 0.08}, "top5": {"probability": 0.12}},
              "features": [{"key": "a"}, {"key": "b"}], "panel": {"series": 70}, "positive_share": 0.17}
    diag = {"models": {"forest": {"skill": 0.03, "in_mcs": True, "mcs_p": 0.6, "value": {"peak": 0.4}}},
            "mcs": {"full": {"members": ["forest"]}}}
    out = S.build(_history(), result, diag)
    assert set(out["models"]) == {"champion", "forest", "regime_switch"} and set(out["combos"]) == {"average", "top5"}
    assert out["models"]["regime_switch"]["inputs"] == ["activity"] and out["models"]["forest"]["family"] == "trees"
    assert out["models"]["forest"]["in_mcs"] is True and out["models"]["forest"]["value_peak"] == 0.4
    assert out["models"]["champion"]["now"] == 0.08 and out["combos"]["top5"]["now"] == 0.12
    assert out["served"] == {"model": "champion", "probability": 0.08, "month": "2026-12", "as_of_inputs": None}
    sizes = {i["id"]: i["size"] for i in out["inputs"]}
    assert sizes["core"] == 2 and sizes["panel"] == 70 and sizes["factors"] == 8
    assert out["top5_members"]["2020"] == ["champion", "forest"] and out["outcome"] == [0, None]


def test_build_tolerates_missing_result_and_diagnostics():
    out = S.build(_history(), None, None)
    assert out["served"]["model"] is None and out["models"]["forest"]["in_mcs"] is None
