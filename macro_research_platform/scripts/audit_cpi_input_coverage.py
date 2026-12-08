"""Check prospective decision-time coverage of candidate desk inputs on the CPI benchmark."""
import json
from datetime import datetime
from pathlib import Path

from api.ml.data_contracts import describe
from api.ml.inflation_pilot import NY, observations, replay
from api.ml.terminal_inputs import DATA, GROUPS, load


def audit(directory: Path, today):
    dataset = json.loads((directory/"event_dataset_events-1.json").read_text())
    cohort = replay(observations(dataset, today))[-24:]
    inputs = load(directory, today)
    summaries = {}
    for name, values in inputs.items():
        if GROUPS[name] == "release_surprises":
            continue
        # Count exact availability months only; no arbitrary forward fill.
        summaries[name] = dict(available_months=len(values), first=min(values, default=None),
                               last=max(values, default=None),
                               matched_origins=sum(r["inputs_through"][:7] in values for r in cohort),
                               recorded_usage=describe(name)["licence"])
    timestamps = sorted(json.loads(p.read_text())["as_of"]
                        for p in (directory/"ml_autonomous/graph/snapshots").glob("*.json"))
    # Compare absolute times against the next NY midnight after the last input date.
    from datetime import timedelta
    times = [datetime.fromisoformat(ts) for ts in timestamps]
    cutoffs = [datetime.fromisoformat(r["inputs_through"]).replace(tzinfo=NY) + timedelta(days=1) for r in cohort]
    return dict(dataset=dataset["hash"], origins=len(cohort), inputs=summaries,
                event_graph=dict(snapshots=len(times), first=min(timestamps, default=None),
                                 last=max(timestamps, default=None),
                                 matched_origins=sum(any(ts < cutoff for ts in times) for cutoff in cutoffs)))


if __name__ == "__main__":
    print(json.dumps(audit(DATA, datetime.now(NY).date()), indent=2))
