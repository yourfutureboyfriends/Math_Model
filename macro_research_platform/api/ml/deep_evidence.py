"""How much to trust the deep network, per task — shown beside its live visualization.

From the engine's published walk-forward records (`engine.cached(task)["models"]`): the deep sequence network's Brier
skill against the base rate and its AUC, the best other model on the same task, and the deep model's rank among all
models with a record. Read-only (published results only; never fits), memoised for ten minutes.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

_MEMO: Dict[str, Any] = {"at": 0.0, "value": None}
TTL_S = 600


def summarize(records: Dict[str, Dict[str, Any]], names: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    """{deep, best, rank, of} from {model: {"record": {...}, "name": ...}} of one task. Pure."""
    names = names or {}
    scored = {k: v.get("record") or {} for k, v in records.items() if isinstance(v, dict)}
    scored = {k: r for k, r in scored.items() if r.get("skill_vs_base_rate") is not None}
    if "deep_sequence" not in scored:
        return None
    order = sorted(scored, key=lambda k: -scored[k]["skill_vs_base_rate"])
    others = [k for k in order if k != "deep_sequence"]
    deep = scored["deep_sequence"]
    best = others[0] if others else None
    return {"deep": {"skill": deep.get("skill_vs_base_rate"), "auc": deep.get("auroc"), "brier": deep.get("brier")},
            "best": ({"model": best, "name": names.get(best, best), "skill": scored[best].get("skill_vs_base_rate"),
                      "auc": scored[best].get("auroc")} if best else None),
            "rank": order.index("deep_sequence") + 1, "of": len(order)}


def summary() -> Dict[str, Any]:
    if _MEMO["value"] is not None and time.time() - _MEMO["at"] < TTL_S:
        return _MEMO["value"]
    from api.ml import engine
    from api.ml.tasks import TASKS
    tasks = {}
    for name in TASKS:
        try:
            d = engine.cached(name)
        except Exception:                                          # noqa: BLE001 — a task without a result is skipped
            d = None
        models = (d or {}).get("models") or {}
        s = summarize(models, {k: (v or {}).get("name", k) for k, v in models.items() if isinstance(v, dict)})
        if s:
            tasks[name] = s
    value = {"tasks": tasks, "basis": "Walk-forward record of the published fit: Brier skill against the training-window base "
             "rate (0 = no better than the base rate) and AUC. The deep model is ranked among every model with a record."}
    _MEMO.update(at=time.time(), value=value)
    return value
