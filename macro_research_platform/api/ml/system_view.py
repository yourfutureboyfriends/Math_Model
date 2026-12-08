"""Whole-system view of one ML task for the visualizer: inputs → every model → combinations → served forecast.

Assembles published results only (never fits): each model's recalibrated walk-forward probability by month and the
best-five membership by year (`engine.history`), the current readings, the served model and the input sizes
(`engine.cached`), and each model's standing in the statistical tests (`forecast_diagnostics`, cached per backtest).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# Which inputs each model reads (engine docstring and MODEL_INFO). "derived" inputs are built from the panel.
INPUTS = [
    {"id": "core", "label": "Core inputs", "kind": "raw"},
    {"id": "panel", "label": "Data panel", "kind": "raw"},
    {"id": "text", "label": "Text & news", "kind": "raw"},
    {"id": "factors", "label": "Panel factors", "kind": "derived", "from": "panel"},
    {"id": "activity", "label": "Activity composite", "kind": "derived", "from": "panel"},
]
MODEL_INPUTS: Dict[str, List[str]] = {
    "champion": ["core"], "network": ["core"],
    "factor_logit": ["core", "factors"], "factor_network": ["core", "factors"],
    "forest": ["core", "panel", "text"], "boosting": ["core", "panel", "text"],
    "regime_switch": ["activity"],
    "deep_sequence": ["core", "panel", "text"], "sections": ["core", "panel", "text"],
    "autonomous_tft": ["core", "panel", "text"],
}
FAMILY = {"champion": "linear", "factor_logit": "linear", "network": "neural", "factor_network": "neural",
          "deep_sequence": "neural", "autonomous_tft": "neural", "forest": "trees", "boosting": "trees",
          "regime_switch": "regime", "sections": "experts"}
COMBOS = ("average", "top5")


def build(history: Dict[str, Any], result: Optional[Dict[str, Any]], diag: Optional[Dict[str, Any]],
          n_factors: int = 8) -> Dict[str, Any]:
    """Pure assembly from the three published payloads."""
    result = result or {}
    diag = diag or {}
    dm = diag.get("models") or {}
    names = history.get("names") or {}
    live = result.get("models") or {}
    models = {}
    for k, series in history["models"].items():
        if k in COMBOS:
            continue
        d = dm.get(k) or {}
        models[k] = {"name": names.get(k, k), "family": FAMILY.get(k, "other"), "inputs": MODEL_INPUTS.get(k, ["core"]),
                     "history": series, "now": (live.get(k) or {}).get("probability"),
                     "skill": d.get("skill"), "auc": d.get("auc"), "in_mcs": d.get("in_mcs"), "mcs_p": d.get("mcs_p"),
                     "value_peak": (d.get("value") or {}).get("peak")}
    combos = {c: {"name": names.get(c, c), "history": history["models"].get(c), "now": (live.get(c) or {}).get("probability"),
                  "skill": (dm.get(c) or {}).get("skill"), "in_mcs": (dm.get(c) or {}).get("in_mcs")}
              for c in COMBOS if c in history["models"]}
    panel = result.get("panel") or {}
    sizes = {"core": len(result.get("features") or []), "panel": panel.get("series"), "factors": n_factors,
             "activity": 4, "text": None}
    signal = result.get("signal") or {}
    return {"task": history["task"], "title": result.get("title"), "question": result.get("question"),
            "months": history["months"], "outcome": history["outcome"],
            "inputs": [{**i, "size": sizes.get(i["id"])} for i in INPUTS],
            "models": models, "combos": combos, "top5_members": history.get("top5_members") or {},
            "served": {"model": signal.get("model"), "probability": signal.get("probability"),
                       "month": result.get("month"), "as_of_inputs": result.get("as_of_inputs")},
            "base_rate": result.get("positive_share"),
            "mcs_members": ((diag.get("mcs") or {}).get("full") or {}).get("members"),
            "basis": "Recalibrated walk-forward probabilities of the published fit, by month; 'now' is the current "
                     "reading. Edges show which inputs each model reads and which models each combination averages."}


def system(name: str) -> Optional[Dict[str, Any]]:
    from api.ml import engine, forecast_diagnostics
    h = engine.history(name)
    if not h:
        return None
    try:
        diag = forecast_diagnostics.task_diagnostics(name)
    except Exception:                                                # noqa: BLE001 — the view works without tests
        diag = None
    return build(h, engine.cached(name), diag, engine.N_FACTORS)
