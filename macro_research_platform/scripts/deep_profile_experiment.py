"""A/B walk-forward experiment for deep-model profiles (docs/neural_network_upgrade_2026-12.md, Stage A).

    nice -n 10 .venv/bin/python macro_research_platform/scripts/deep_profile_experiment.py expanded compact

Each profile runs `api.ml.deep.walk_forward` on the same frame (same origins, refit schedule, seeds and label purge);
fold predictions are cached per profile fingerprint, so re-running a profile is cheap. Scores are computed on the
months every profile forecast, per task:

  Brier, Brier skill against the base rate known at each refit (the share of positive labels known by its origin),
  AUC, and the same by era (1985–1999, 2000–2012, 2013–now) — for the raw probabilities and after the engine's own
  walk-forward Platt recalibration (`engine._platt_series`, fitted only on earlier months whose labels were known),
  which is how every model is scored and served. Each variant also gets the year-block bootstrap probability that it is
  no better than the first profile's same variant (`engine._block_p`, as the engine's own gate uses).

Writes data/processed/ml_experiments/deep_profiles_<date>.json and prints a table. Research evidence only: nothing is
promoted or served from here.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ERAS = [("1985–1999", "1985", "1999-12"), ("2000–2012", "2000", "2012-12"), ("2013–now", "2013", "9999")]


def auc(p, y):
    p, y = np.asarray(p, float), np.asarray(y, int)
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return None
    order = np.argsort(np.concatenate([pos, neg]))
    ranks = np.empty(len(order))
    ranks[order] = np.arange(1, len(order) + 1)
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def base_rates(fr, task_index, months):
    """For each month, the positive share of labels known at its refit origin (refits every two Januaries)."""
    from api.ml import deep
    out, cache = {}, {}
    for m in months:
        y = int(m[:4])
        origin = f"{1985 + 2 * ((y - 1985) // 2)}-01"
        if origin not in cache:
            known = deep._labels_known(fr, origin)[:, task_index]
            idx = [i for i, mm in enumerate(fr["months"]) if mm < origin]
            vals = known[idx]
            vals = vals[np.isfinite(vals)]
            cache[origin] = float(vals.mean()) if len(vals) else np.nan
        out[m] = cache[origin]
    return out


def score(fr, preds_by_profile):
    tasks = fr["tasks"]
    truth = {t: {m: fr["Y"][i, j] for i, m in enumerate(fr["months"]) if np.isfinite(fr["Y"][i, j])}
             for j, t in enumerate(tasks)}
    result = {}
    for j, t in enumerate(tasks):
        common = sorted(set.intersection(*[set(p.get(t, {})) for p in preds_by_profile.values()]) & set(truth[t]))
        if len(common) < 24:
            continue
        base = base_rates(fr, j, common)
        y = np.array([truth[t][m] for m in common])
        b = np.array([base[m] for m in common])
        ok = np.isfinite(b)
        row = {"months": int(ok.sum()), "first": common[0], "last": common[-1]}
        from api.ml.engine import _platt_series
        variants = {}
        for name, preds in preds_by_profile.items():
            raw = [preds[t][m] for m in common]
            variants[name] = np.array(raw)
            variants[name + "_calibrated"] = _platt_series(raw, [int(v) for v in y], common, fr["known_after"][j])
        from api.ml.engine import _block_p
        first = list(preds_by_profile)[0]
        for name, p in variants.items():
            ref = variants[first + ("_calibrated" if name.endswith("_calibrated") else "")]
            d = (ref[ok] - y[ok]) ** 2 - (p[ok] - y[ok]) ** 2
            p_vs_first = None if name in (first, first + "_calibrated") else round(_block_p(d, [m for m, k in zip(common, ok) if k]), 3)
            brier, brier_base = float(np.mean((p[ok] - y[ok]) ** 2)), float(np.mean((b[ok] - y[ok]) ** 2))
            eras = {}
            for label, a, z in ERAS:
                sel = np.array([a <= m <= z for m in common]) & ok
                if sel.sum() >= 12:
                    bb = float(np.mean((b[sel] - y[sel]) ** 2))
                    eras[label] = {"skill": round(1 - float(np.mean((p[sel] - y[sel]) ** 2)) / bb, 3) if bb else None,
                                   "auc": round(auc(p[sel], y[sel]), 3) if auc(p[sel], y[sel]) is not None else None}
            row[name] = {"brier": round(brier, 4), "skill": round(1 - brier / brier_base, 3) if brier_base else None,
                         "p_no_gain_vs_first": p_vs_first,
                         "auc": round(auc(p[ok], y[ok]), 3) if auc(p[ok], y[ok]) is not None else None, "by_era": eras}
        result[t] = row
    return result


def main(profiles):
    from api.ml import deep
    from api.ml.deep_config import PROFILES, fingerprint
    fr = deep.load_frame()
    preds, timing = {}, {}
    for name in profiles:
        os.environ["ML_DEEP_PROFILE"] = name
        began = time.monotonic()
        preds[name] = deep.walk_forward(fr)
        timing[name] = round(time.monotonic() - began, 1)
        print(f"[{name}] walk-forward done in {timing[name]} s (fingerprint {fingerprint(PROFILES[name])})", flush=True)
    scores = score(fr, preds)
    out = {"date": date.today().isoformat(), "profiles": {n: {"fingerprint": fingerprint(PROFILES[n]), "seconds": timing[n]} for n in profiles},
           "frame": {"months": [fr["months"][0], fr["months"][-1]], "tasks": fr["tasks"]}, "scores": scores}
    path = ROOT / "data" / "processed" / "ml_experiments" / f"deep_profiles_{date.today().isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    cols = [v for n in profiles for v in (n, n + "_calibrated")]
    print(f"{'task':22}" + "".join(f"{c[:20] + ' skill':>26}" for c in cols))
    for t, row in scores.items():
        print(f"{t:22}" + "".join(f"{str(row[c]['skill']) + ' / ' + str(row[c]['auc']):>26}" for c in cols))
    print("written", path)


if __name__ == "__main__":
    main(sys.argv[1:] or ["expanded", "compact"])
