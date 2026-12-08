"""Run from the platform root with python -m scripts.benchmark_inflation_pilot."""
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

import numpy as np
import torch
from sklearn.ensemble import GradientBoostingRegressor

from api.ml.inflation_pilot import NY, observations, replay, samples
from api.ml.institutional.model import MacroTFT, ModelConfig


def neural(x, y, test, seed):
    torch.manual_seed(seed)
    cfg = ModelConfig(domains=1, domain_inputs=1, graph_inputs=1, known_future_inputs=1,
                      tasks=1, heads=1, top_k=1, hidden=8, horizons=(1,), dropout=0)
    net = MacroTFT(cfg)
    optimizer = torch.optim.Adam(net.parameters(), lr=0.005)
    def predict(values):
        values = torch.tensor(values, dtype=torch.float32)
        # All three lags enter the encoder. One origin-known node carries the last print.
        return net(values[:, :, None, None], values[:, -1:, None], torch.zeros((2, 1), dtype=torch.long),
                   torch.zeros(len(values), 1, 1))["predictions"].flatten()
    labels = torch.tensor(y, dtype=torch.float32)
    for _ in range(12):
        optimizer.zero_grad()
        loss = torch.nn.functional.mse_loss(predict(x), labels)
        loss.backward()
        optimizer.step()
    net.eval()
    with torch.no_grad():
        return predict(test).item()


def main():
    torch.set_num_threads(1)
    path = Path(__file__).resolve().parents[1] / "data/processed/event_dataset_events-1.json"
    dataset = json.loads(path.read_text())
    rows = observations(dataset, datetime.now(NY).date())
    cohort = replay(rows)[-24:]
    if len(cohort) != 24:
        raise ValueError("Insufficient matched releases for the benchmark")
    errors = defaultdict(list)
    fit_ms = defaultdict(list)
    started = perf_counter()
    for row in cohort:
        history = [r for r in rows if r[1] <= row["inputs_through"] and r[0] < row["period"]]
        x, y = map(np.asarray, zip(*samples(history)))
        test = np.array([[r[2] for r in history[-3:]]])
        tick = perf_counter()
        tree = GradientBoostingRegressor(n_estimators=32, max_depth=2, random_state=0).fit(x, y)
        forecasts = {"last_print": row["baseline"], "ridge": row["estimate"], "tree": tree.predict(test)[0]}
        fit_ms["tree"].append(1000*(perf_counter()-tick))
        for seed in (7, 23):
            tick = perf_counter()
            forecasts[f"MacroTFT_seed_{seed}"] = neural(x, y, test, seed)
            fit_ms[f"MacroTFT_seed_{seed}"].append(1000*(perf_counter()-tick))
        for name, estimate in forecasts.items():
            errors[name].append(estimate-row["actual"])
    print(json.dumps(dict(dataset=dataset["hash"], first=cohort[0]["period"], last=cohort[-1]["period"],
                          origins=len(cohort), elapsed_seconds=perf_counter()-started,
                          median_refit_and_predict_ms={k: float(np.median(v)) for k,v in fit_ms.items()},
                          results={k: dict(mae=float(np.mean(np.abs(v))), bias=float(np.mean(v)))
                                   for k, v in errors.items()}), indent=2))


if __name__ == "__main__":
    main()
