"""
Quick, leak-free screening of candidate inputs for an ML task, before anything is added to `tasks.py`.

Adding an input to a task changes `tasks.py`/`features.py`, which are hashed into every published result's compatibility
key: every task refits. So a candidate is screened first with a cheap walk-forward logistic model (the same protocol as
docs §98–101): for each test year, fit on months whose answer was already known by the start of that year, standardise
on the training months only, predict the year; report AUROC and Brier skill against the training base rate, overall and
per era. `raw_auroc` shows each input's own ranking power per era (no fitting), which exposes relationships that flip
sign between eras — the usual reason a model scores below 0.5 out of sample.

Usage:  python -m api.ml.input_screen housing_down_6m mort_d6 "mort_d6,mort_gap,ts,sent_d6"
(each argument after the task is one comma-separated input set; the task's own inputs are always screened as "current").
"""
from __future__ import annotations

import json
import sys
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

Series = Dict[str, float]                  # {YYYY-MM: value}
ERAS: Tuple[Tuple[int, int], ...] = ((1985, 1999), (2000, 2012), (2013, 2100))


def _auroc(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    from sklearn.metrics import roc_auc_score
    return round(float(roc_auc_score(y, p)), 3) if 0 < y.sum() < len(y) else None


def known_by(year: int, months: np.ndarray, horizon: int) -> np.ndarray:
    """Months whose answer (`horizon` months ahead) was known before January of `year`: month m is known once m +
    horizon has passed, plus one month for publication."""
    idx = np.array([int(m[:4]) * 12 + int(m[5:]) - 1 for m in months])
    return idx + horizon + 1 <= year * 12 - 1


def walk_forward(inputs: Dict[str, Series], target: Dict[str, int], keys: Sequence[str], horizon: int,
                 start: int = 1985, min_train: int = 120, eras: Sequence[Tuple[int, int]] = ERAS) -> Dict[str, object]:
    from sklearn.linear_model import LogisticRegression
    months = np.array(sorted(m for m in target if all(m in inputs[k] for k in keys)))
    if not len(months):
        return {"keys": list(keys), "error": "no months with every input and a known answer"}
    A = np.array([[inputs[k][m] for k in keys] for m in months], float)
    Y = np.array([target[m] for m in months])
    yrs = np.array([int(m[:4]) for m in months])
    P: List[float] = []
    B: List[float] = []
    YY: List[int] = []
    YR: List[int] = []
    for yr in range(start, int(yrs.max()) + 1):
        te, tr = yrs == yr, known_by(yr, months, horizon)
        if not te.any() or tr.sum() < min_train or len(set(Y[tr])) < 2:
            continue
        mu, sd = A[tr].mean(0), A[tr].std(0) + 1e-9
        m = LogisticRegression(C=1.0, max_iter=2000).fit((A[tr] - mu) / sd, Y[tr])
        P += list(m.predict_proba((A[te] - mu) / sd)[:, 1])
        B += [float(Y[tr].mean())] * int(te.sum())
        YY += list(Y[te])
        YR += list(yrs[te])
    p, b, yy, yr_ = map(np.array, (P, B, YY, YR))

    def stats(mask: np.ndarray) -> Optional[Dict[str, object]]:
        if mask.sum() < 24:
            return None
        ref = np.mean((b[mask] - yy[mask]) ** 2)
        return {"auroc": _auroc(yy[mask], p[mask]), "n": int(mask.sum()),
                "brier_skill": round(1 - float(np.mean((p[mask] - yy[mask]) ** 2) / ref), 3) if ref > 0 else None}

    out: Dict[str, object] = {"keys": list(keys), "all": stats(yr_ > 0) if len(yr_) else None}
    for a, z in eras:
        out[f"{a}-{min(z, 2099)}" if z < 2100 else f"{a}-"] = stats((yr_ >= a) & (yr_ <= z)) if len(yr_) else None
    eras_ok = [v for k, v in out.items() if k not in ("keys", "all") and v]
    out["every_era_positive"] = bool(eras_ok) and all((v.get("brier_skill") or 0) > 0 for v in eras_ok)
    return out


def raw_auroc(inputs: Dict[str, Series], target: Dict[str, int], keys: Sequence[str],
              eras: Sequence[Tuple[int, int]] = ((1977, 1984),) + ERAS) -> Dict[str, Dict[str, Optional[float]]]:
    """Each input's own ranking power per era (score = the input's value; below 0.5 = higher values, fewer events)."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    for k in keys:
        row: Dict[str, Optional[float]] = {}
        for a, z in eras:
            ms = [m for m in target if m in inputs[k] and a <= int(m[:4]) <= z]
            row[f"{a}-" if z >= 2100 else f"{a}-{z}"] = (_auroc(np.array([target[m] for m in ms]), np.array([inputs[k][m] for m in ms]))
                                                         if len(ms) >= 24 else None)
        out[k] = row
    return out


def main(argv: Sequence[str]) -> int:
    from api.ml import features as F
    from api.ml.forecast_contract import HORIZON
    from api.ml.tasks import TASKS
    if not argv or argv[0] not in TASKS:
        print(__doc__)
        return 2
    task = TASKS[argv[0]]
    feats, y = F.load(), task.target()
    sets = {"current": list(task.features), **{s: s.split(",") for s in argv[1:]}}
    missing = sorted({k for ks in sets.values() for k in ks if not feats.get(k)})
    if missing:
        print(f"unknown or empty inputs: {', '.join(missing)}; available: {', '.join(sorted(k for k, v in feats.items() if v))}")
        return 2
    h = HORIZON.get(task.name, 6)
    for name, ks in sets.items():
        print(name, json.dumps(walk_forward(feats, y, ks, h)))
    print("raw", json.dumps(raw_auroc(feats, y, sorted({k for ks in sets.values() for k in ks}))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
