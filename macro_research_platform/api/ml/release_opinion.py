"""Expanding-window second opinion on the next release's standardised surprise proxy."""
from datetime import date
from itertools import groupby

import numpy as np

from api.ml.terminal_inputs import EVENTS


def opinion(events, target, today=None):
    cutoff = (today or date.today()).isoformat()
    rows = sorted((r for r in events if r["event"] in EVENTS and r["date"] < cutoff
                   and r.get("surprise_z") is not None and np.isfinite(r["surprise_z"])),
                  key=lambda r: r["date"])
    latest, x, y, errors = {}, [], [], []

    def features(day):
        values = [latest.get(e) for e in EVENTS]
        observed = [v is not None and (day - v[0]).days <= 90 for v in values]
        return [np.clip(v[1], -5, 5) if ok else 0 for v, ok in zip(values, observed)] + list(observed)

    def predict(sample):
        matrix = np.asarray(x)
        center = matrix.mean(axis=0)
        centered = matrix - center
        beta = np.linalg.solve(centered.T @ centered + 10 * np.eye(len(center)), centered.T @ (y - np.mean(y)))
        return float(np.mean(y) + (sample - center) @ beta)

    for stamp, group in groupby(rows, lambda r: r["date"]):
        batch = list(group)
        day = date.fromisoformat(stamp)
        sample = features(day)
        outcomes = [r["surprise_z"] for r in batch if r["event"] == target]
        if outcomes and any(sample[len(EVENTS):]):
            value = float(np.mean(outcomes))
            if len(y) >= 36:
                errors.append((abs(predict(sample) - value), abs(np.mean(y) - value)))
            x.append(sample)
            y.append(value)
        for r in batch:
            latest[r["event"]] = (day, r["surprise_z"])

    stats = {"forecast": None, "evaluated": len(errors), "model_mae": None, "baseline_mae": None,
             "through": latest[target][0].isoformat() if target in latest else None,
             "status": "Insufficient recorded history"}
    if len(errors) < 12:
        return stats
    model, baseline = map(float, np.mean(errors, axis=0))
    stats.update(model_mae=model, baseline_mae=baseline)
    sample = features(date.fromisoformat(cutoff))
    if target not in latest or not sample[len(EVENTS) + EVENTS.index(target)]:
        stats["status"] = "Stale release history"
    elif model >= baseline:
        stats["status"] = "Historical mean had equal or lower error"
    else:
        stats.update(forecast=predict(sample), status="Research estimate")
    return stats
