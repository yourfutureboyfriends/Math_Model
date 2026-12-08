"""Paired walk-forward release-domain experiments. Run python -m scripts.benchmark_cpi_domains."""
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

import numpy as np

from api.ml.inflation_pilot import NY, observations, replay

from api.ml.cpi_challenger import SEEDS, examples, released_core, release_edges, trainer


def main():
    import torch
    torch.set_num_threads(1)
    path = Path(__file__).resolve().parents[1]/"data/processed/event_dataset_events-1.json"
    data = json.loads(path.read_text())
    rows = observations(data, datetime.now(NY).date())
    panels = examples(data, rows)
    evaluation = {r["period"]: r for r in replay(rows)[-24:]}
    errors = defaultdict(list)
    origins = []
    continual = {}
    start = perf_counter()
    for period, _, actual, asof, panel in panels:
        if period not in evaluation:
            continue
        history = [row for row in panels if row[1] <= asof and row[0] < period]
        if len(history) < 36:
            continue
        x = np.asarray([r[4] for r in history])
        y = np.asarray([r[2] for r in history])
        test = np.array([panel])
        origins.append(period)
        errors["ridge"].append(evaluation[period]["estimate"]-actual)
        for name, domains, graph, k in [("headline_only", 1, False, 1), ("four_self_edges", 4, False, 2),
                                        ("four_graph", 4, True, 2), ("four_dense_routing", 4, True, 4)]:
            for seed in SEEDS:
                train = x[:, :, :domains]
                update, estimate = trainer(train, seed, graph, k)
                update(train, y, 12)
                value = estimate(test[:, :, :domains])
                errors[f"{name}_{seed}"].append(value-actual)
        core = released_core(data["events"], asof)
        paired_labels = np.column_stack([y, [core.get(r[0], np.nan) for r in history]])
        edges = release_edges(data["events"], asof)
        for name, tasks, topology in [("four_graph_aux", 2, None), ("four_release_graph", 1, edges),
                                      ("four_release_graph_aux", 2, edges)]:
            for seed in SEEDS:
                update, estimate = trainer(x, seed, True, 2, tasks=tasks, event_edges=topology)
                update(x, paired_labels if tasks == 2 else y, 12)
                errors[f"{name}_{seed}"].append(estimate(test)-actual)
        # Challenger keeps its initial scaler and graph. Refit only on newly matured
        # labels plus a bounded trailing replay window; never use this origin's result.
        for seed in SEEDS:
            if seed not in continual:
                update, estimate = trainer(x, seed, True, 2)
                update(x, y, 12)
            else:
                update, estimate, previous_count = continual[seed]
                if len(history) > previous_count:
                    update(x[max(0, previous_count-12):], y[max(0, previous_count-12):], 2)
            continual[seed] = update, estimate, len(history)
            errors[f"four_continual_{seed}"].append(estimate(test)-actual)
    if not origins:
        raise ValueError("No eligible matched releases")
    print(json.dumps(dict(dataset=data["hash"], origins=origins, seconds=perf_counter()-start,
                          mae_pp={name: float(np.mean(np.abs(values))) for name, values in errors.items()}), indent=2))


if __name__ == "__main__":
    main()
