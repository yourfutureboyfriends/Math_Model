"""Optional terminal research observations for the monthly sequence model."""
from api.core.app_db import connect as connect_db
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from api.event_dataset import RELEASES, VERSION
from api.ml.institutional_features import INSTITUTIONAL_FEATURE_GROUPS

DATA = Path(__file__).resolve().parents[2] / "data" / "processed"
EVENTS = (*RELEASES, "fomc")
GROUPS = {**{"release_" + e: "release_surprises" for e in EVENTS},
          "desk_buy_count": "stock_screen", "desk_value_breadth": "valuation_breadth", "airborne": "transport_activity", "spy_iv30": "options_market",
          **INSTITUTIONAL_FEATURE_GROUPS}


def load(directory=DATA, today=None):
    """Expose completed monthly averages from the following month. Unobserved inputs stay missing."""
    today = today or date.today()
    buckets = {k: defaultdict(list) for k in GROUPS}

    def add(key, day, value):
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            return
        try:
            observed = date.fromisoformat(day[:10])
        except (ValueError, TypeError):
            return
        month = date(observed.year + (observed.month == 12), observed.month % 12 + 1, 1)
        if month <= today:
            buckets[key][month.isoformat()[:7]].append(value)

    def read(name, default):
        try:
            return json.loads((directory / name).read_text())
        except (OSError, ValueError):
            return default

    for row in read(f"event_dataset_{VERSION}.json", {}).get("events", []):
        if row.get("event") in EVENTS:
            add("release_" + row["event"], row["date"], row.get("surprise_z"))
    for row in read("stock_ideas_log.json", []):
        if row.get("benchmark") == "ACWI" and isinstance(row.get("buy"), list):
            add("desk_buy_count", row["date"], len(row["buy"]))
    for row in read("fly_history.json", []):
        if isinstance(row.get("t"), (int, float)):
            stamp = datetime.fromtimestamp(row["t"], timezone.utc).date().isoformat()
            add("airborne", stamp, row.get("airborne"))
    for day, row in read("iv_history/SPY.json", {}).items():
        add("spy_iv30", day, row.get("iv30"))
    for day, row in read("institutional_macro_features.json", {}).items():
        if isinstance(row, dict):
            for fkey, fval in row.items():
                if fkey in INSTITUTIONAL_FEATURE_GROUPS:
                    add(fkey, day, fval)
    db = directory / "valuation_shadow.sqlite"
    if db.is_file():
        with closing(connect_db(db.as_uri() + "?mode=ro", uri=True)) as conn:
            for timestamp, signal in conn.execute("SELECT observed,signal FROM observations WHERE signal IS NOT NULL"):
                add("desk_value_breadth", timestamp, float(signal > 0))
    return {key: {month: sum(values) / len(values) for month, values in months.items()}
            for key, months in buckets.items()}
