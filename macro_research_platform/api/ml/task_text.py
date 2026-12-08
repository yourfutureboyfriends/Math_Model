"""Descriptive text for the ML tasks that may change without a refit.

`native_results` treats a published fit as incompatible when api/ml/tasks.py changes at all (its whole source is
hashed), so editing a note there unserves every task until all eight are refitted (1 Dec 2026). Notes and "used for"
wording that explain a task rather than define it live here instead and are applied when results are served.
"""
from __future__ import annotations

from typing import Dict, List

NOTES: Dict[str, List[str]] = {
    "yields_up_3m": [
        "No stable predictor found (Dec 2026): after 1985 the inputs rank 3-month moves in the 10Y yield at about "
        "0.43–0.53 AUROC per era (yield momentum and CPI change fell to 0.35 in 2000–12 alone); the strong links are "
        "from 1977–84 and point the other way, so a fit on the full history learns them and scores below 0.5. "
        "Post-1985 training, a 15-year window and policy-pricing inputs (2Y − fed funds, near-term forward spread) were "
        "tested and none beat the base rate. Read the probability as a coin flip."],
    "oil_up_3m": [
        "No stable predictor found (Dec 2026): global activity (Kilian's index), US crude stocks against their 5-year "
        "seasonal norm, the real oil price against its 5-year average and recent oil momentum were tested; only the "
        "activity index's 6-month change ranked above 0.5 in all three decades, for about +1% skill, and that index is "
        "heavily revised. Read the probability as a coin flip."],
}

USED_FOR: Dict[str, str] = {
    "oil_up_3m": "The commodity call — quoted there only while it shows out-of-sample skill",
    "yields_up_3m": "The playbook's duration call (short duration if likely) — quoted there only while it shows "
                    "out-of-sample skill",
}


def notes(task) -> List[str]:
    return list(task.notes) + NOTES.get(task.name, [])


def used_for(task) -> str:
    return USED_FOR.get(task.name, task.used_for)
