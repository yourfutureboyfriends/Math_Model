"""Compare frozen two-seed MacroTFT architectures on matched historical CPI releases."""
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import torch

from api.ml.cpi_challenger import SEEDS, examples, release_edges, trainer
from api.ml.inflation_pilot import NY, observations, replay


def main():
    torch.set_num_threads(1)
    path = Path(__file__).resolve().parents[1] / "data/processed/event_dataset_events-1.json"
    dataset = json.loads(path.read_text())
    rows = observations(dataset, datetime.now(NY).date())
    panels = examples(dataset, rows)
    comparison = {row["period"]: row for row in replay(rows)[-24:]}
    errors = {"ridge": [], "v1": [], "v2": []}
    periods = []
    for period, _, actual, cutoff, panel in panels:
        history = [row for row in panels if row[0] < period and row[1] <= cutoff]
        if period not in comparison or len(history) < 36:
            continue
        periods.append(period)
        errors["ridge"].append(abs(comparison[period]["estimate"] - actual))
        x = np.asarray([row[4] for row in history])
        y = np.asarray([row[2] for row in history])
        edges = release_edges(dataset["events"], cutoff)
        for version in (1, 2):
            members = []
            for seed in SEEDS:
                update, estimate = trainer(x, seed, False, 2, event_edges=edges, architecture_version=version)
                update(x, y, 12)
                members.append(estimate(np.asarray([panel])))
            errors[f"v{version}"].append(abs(np.mean(members) - actual))
    if not periods:
        raise ValueError("No matched historical origins")
    print(json.dumps(dict(dataset=dataset["hash"], periods=periods,
                          mae_pp={k: float(np.mean(v)) for k, v in errors.items()})))


if __name__ == "__main__":
    main()
