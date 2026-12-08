"""Four-release CPI research model shared by the benchmark and scheduled worker."""
from datetime import datetime
from math import isfinite

import numpy as np

from api.ml.inflation_pilot import next_month

DOMAINS = ("us_cpi", "us_core_cpi", "us_unemployment", "us_payrolls")
SEEDS = (7, 23)


def feature_panel(events, history):
    """At each of three CPI dates take the latest available first print per series."""
    tokens = []
    for _, cutoff, _ in history[-3:]:
        token = []
        for domain in DOMAINS:
            eligible = [r for r in events if r["event"] == domain and r["date"] <= cutoff
                        and r["actual"] is not None and isfinite(r["actual"])]
            if not eligible:
                return None
            row = max(eligible, key=lambda r: (r["date"], r["period"]))
            if (datetime.fromisoformat(cutoff)-datetime.fromisoformat(row["date"])).days > 62:
                return None
            token.append(row["actual"])
        tokens.append(token)
    return tokens


def examples(dataset, rows):
    result = []
    for i in range(3, len(rows)):
        window = rows[i-3:i+1]
        if not all(next_month(a[0]) == b[0] and a[1] < b[1] for a,b in zip(window, window[1:])):
            continue
        panel = feature_panel(dataset["events"], window[:-1])
        if panel is not None:
            period, release, actual = window[-1]
            result.append((period, release, actual, window[-2][1], panel))
    return result


def released_core(events, cutoff):
    """Keep the earliest finite core print published by the training cutoff."""
    result = {}
    for row in sorted(events, key=lambda r: r["date"]):
        if (row["event"] == "us_core_cpi" and row["date"] <= cutoff
                and row["actual"] is not None and isfinite(row["actual"])):
            result.setdefault(row["period"], row["actual"])
    return result


def release_edges(events, cutoff):
    """Connect releases sharing a publication date on at least three occasions."""
    dates = {domain: set() for domain in DOMAINS}
    for row in events:
        if row["event"] in dates and row["date"] <= cutoff and row["actual"] is not None:
            dates[row["event"]].add(row["date"])
    pairs = [(i, j) for i, a in enumerate(DOMAINS) for j, b in enumerate(DOMAINS)
             if i == j or len(dates[a] & dates[b]) >= 3]
    return np.array(pairs).T


def trainer(x, seed, graph, top_k, *, tasks=1, event_edges=None, architecture_version=2):
    import torch
    from api.ml.institutional.model import MacroTFT, ModelConfig
    torch.manual_seed(seed)
    domains = x.shape[2]
    net = MacroTFT(ModelConfig(domains=domains, domain_inputs=1, graph_inputs=1, known_future_inputs=1,
                               architecture_version=architecture_version, tasks=tasks, heads=1, top_k=top_k, hidden=8, horizons=(1,), dropout=0))
    optimizer = torch.optim.Adam(net.parameters(), lr=.005)
    # Freeze one topology per training fold. Connect pairs with above-median absolute correlation.
    edges = torch.arange(domains).repeat(2, 1)
    if event_edges is not None:
        edges = torch.tensor(event_edges, dtype=torch.long)
    elif graph and domains > 1:
        corr = np.nan_to_num(np.abs(np.corrcoef(x[:, -1, :].T)))
        cutoff = np.median(corr[np.triu_indices(domains, 1)])
        edges = torch.tensor(np.array(np.where(corr >= cutoff)), dtype=torch.long)
    center = x.mean(axis=(0, 1))
    scale = x.std(axis=(0, 1))
    def inputs(values):
        return torch.tensor((values-center)/np.where(scale > 0, scale, 1), dtype=torch.float32)
    def predict(panel):
        return net(panel.unsqueeze(-1), panel[:, -1, :, None], edges,
                   torch.zeros(len(panel), 1, 1))["predictions"][:, 0, :]
    def update(values, outcomes, steps):
        net.train()
        train = inputs(values)
        labels = torch.tensor(outcomes, dtype=torch.float32).reshape(len(values), tasks)
        known = torch.isfinite(labels)
        for _ in range(steps):
            optimizer.zero_grad()
            prediction = predict(train)
            torch.nn.functional.mse_loss(prediction[known], labels[known]).backward()
            optimizer.step()

    def estimate(values):
        net.eval()
        with torch.no_grad():
            return predict(inputs(values))[0, 0].item()
    return update, estimate



VERSION = "cpi-release-graph-ensemble-v2"


def estimate_pair(payload):
    import torch
    torch.set_num_threads(1)
    rows = payload["rows"]
    events = payload["events"]
    cutoff = rows[-1][1]
    panel = feature_panel(events, rows)
    if panel is None:
        return {"status": "Missing or stale release input"}
    history = examples({"events": events}, rows)
    if len(history) < 36:
        return {"status": "Insufficient matched training history"}
    train = np.asarray([r[4] for r in history])
    outcomes = np.asarray([r[2] for r in history])
    edges = release_edges(events, cutoff)
    values = []
    for seed in SEEDS:
        update, predict = trainer(train, seed, False, 2, event_edges=edges)
        update(train, outcomes, 12)
        values.append(predict(np.array([panel])))
    if not all(isfinite(v) for v in values):
        return {"status": "Non-finite neural output"}
    return {"status": "Issued", "estimate": float(np.mean(values)), "members": values}


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(estimate_pair(json.load(sys.stdin)), allow_nan=False))
