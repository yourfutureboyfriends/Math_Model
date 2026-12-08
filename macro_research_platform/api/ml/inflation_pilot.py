"""US headline CPI first-print shadow pilot. ALFRED replay and operational issuance."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from functools import lru_cache
import hashlib
import json
from math import isfinite
from zoneinfo import ZoneInfo

import numpy as np

from api.ml import research_ledger as ledger

VERSION = "cpi-ridge-ar3-v1"
NY = ZoneInfo("America/New_York")
WARMUP = 36


def next_month(period):
    start = date.fromisoformat(period + "-01")
    return (start.replace(day=28) + timedelta(days=4)).strftime("%Y-%m")


def observations(dataset, day):
    rows = []
    for row in dataset["events"]:
        if row["event"] != "us_cpi" or row["date"] >= day.isoformat():
            continue
        if row["actual"] is None or not isfinite(row["actual"]):
            continue
        rows.append((row["period"], row["date"], row["actual"]))
    return sorted(rows)


def samples(rows):
    for i in range(3, len(rows)):
        window = rows[i-3:i+1]
        if all(next_month(a[0]) == b[0] and a[1] < b[1] for a, b in zip(window, window[1:])):
            yield [r[2] for r in window[:-1]], window[-1][2]


def forecast(rows):
    pairs = list(samples(rows))
    if len(pairs) < WARMUP:
        return None
    last = rows[-3:]
    if any(next_month(a[0]) != b[0] or a[1] >= b[1] for a, b in zip(last, last[1:])):
        return None
    x, y = map(np.asarray, zip(*pairs))
    center = x.mean(axis=0)
    centered = x - center
    weights = np.linalg.solve(centered.T @ centered + np.eye(3), centered.T @ (y-y.mean()))
    return float(y.mean() + (np.array([r[2] for r in last])-center) @ weights)


ADAPTIVE_VERSION = "cpi-discounted-blend-v1"


def adaptive_forecast(predictions, cutoff, ridge, baseline):
    """Discount paired absolute-loss differences by calendar age, with equal prior odds."""
    eligible = [r for r in predictions if r["release"] <= cutoff]
    day = date.fromisoformat(cutoff)
    log_odds = 0.0
    for row in eligible:
        age = (day - date.fromisoformat(row["release"])).days
        advantage = abs(row["baseline"] - row["actual"]) - abs(row["estimate"] - row["actual"])
        log_odds += (0.5 ** (age / 183)) * advantage
    weight = float(1 / (1 + np.exp(-np.clip(log_odds, -3, 3))))
    return dict(version=ADAPTIVE_VERSION, ridge_weight=weight, origins=len(eligible),
                estimate=weight * ridge + (1 - weight) * baseline)


def replay(rows):
    predictions = []
    for i in range(WARMUP + 3, len(rows)):
        period, release, actual = rows[i]
        previous = rows[i-1]
        if next_month(previous[0]) != period or previous[1] >= release:
            continue
        history = [r for r in rows[:i] if r[1] <= previous[1]]
        estimate = forecast(history)
        if estimate is not None:
            adaptive = adaptive_forecast(predictions, previous[1], estimate, previous[2])
            predictions.append(dict(adaptive=adaptive, period=period, inputs_through=previous[1], release=release,
                                    actual=actual, estimate=estimate, baseline=previous[2]))
    return predictions


@lru_cache(maxsize=4)
def historical_metrics(rows):
    """Only vintage-dependent results are cached. Ledger evidence stays current."""
    predictions = replay(rows)
    cohort = predictions[-24:]
    def mae(key):
        return float(np.mean([abs(r[key]-r["actual"]) for r in cohort])) if cohort else None
    intervals = []
    for i in range(max(24, len(predictions)-24), len(predictions)):
        previous = predictions[i-24:i]
        radius = np.quantile([abs(r["estimate"]-r["actual"]) for r in previous], .9, method="higher")
        current = predictions[i]
        intervals.append((abs(current["estimate"]-current["actual"]) <= radius, 2*radius))
    return dict(origins=len(predictions), assessed=len(cohort), model_mae=mae("estimate"),
                baseline_mae=mae("baseline"), replay_history=cohort,
                adaptive_mae=float(np.mean([abs(r["adaptive"]["estimate"]-r["actual"]) for r in cohort])) if cohort else None,
                interval_coverage=float(np.mean([r[0] for r in intervals])) if intervals else None,
                interval_width=float(np.mean([r[1] for r in intervals])) if intervals else None,
                latest_replay=next(iter(reversed(cohort)), None))


def paired_performance(issues, scores):
    from api.ml.cpi_challenger import VERSION as neural_version

    eligible = {issue["identity"] for issue in issues
                if issue["identity"].startswith(VERSION + "/")
                and (issue.get("challenger") or {}).get("version") == neural_version}
    matured = [score for score in scores if score["identity"] in eligible]
    paired = [score for score in matured if score.get("challenger_version") == neural_version
              and score.get("challenger_error") is not None]
    # Freeze the first 36 settled opportunities, including abstentions.
    review = dict(policy="cpi-neural-vs-ridge-mae-v1", required=36,
                  status="Collecting prospective evidence")
    cohort = sorted(matured, key=lambda score: score["period"])[:review["required"]]
    if len(cohort) == review["required"]:
        if any(score not in paired for score in cohort):
            review["status"] = "Retain shadow due to incomplete paired coverage"
        else:
            result = promotion_review([dict(period=score["period"], error=score["challenger_error"],
                                            baseline_error=score["error"]) for score in cohort])
            review.update(status=result["status"])
            if "lower_gain_pp" in result:
                review["lower_gain_pp"] = result["lower_gain_pp"]

    def mean_absolute(key):
        return sum(abs(score[key]) for score in paired) / len(paired) if paired else None

    return dict(version=neural_version, review=review, matured=len(matured), paired=len(paired),
                awaiting_print=len(eligible) - len(matured), ridge_mae=mean_absolute("error"),
                neural_mae=mean_absolute("challenger_error"))


def report(dataset, fund=None, analyst=None):
    metrics = historical_metrics(tuple(observations(dataset, datetime.now(NY).date())))
    issued = ledger.events("cpi_first_print", 10000)
    outcomes = ledger.events("cpi_first_print_score", 10000)
    evidence = promotion_review([r for r in outcomes
                                 if r["identity"].startswith(VERSION + "/")])
    desk_review = None
    if analyst and fund:
        # Retrieve this analyst's decision by the same scoped identity used on write.
        with ledger.connect() as connection:
            for score in sorted(outcomes, key=lambda row: row["period"], reverse=True):
                identity = ledger.digest([fund, analyst, score["identity"]])
                entry = connection.execute(
                    "SELECT payload, recorded_at FROM events WHERE kind=? AND identity=?",
                    ("cpi_analyst_decision", identity),
                ).fetchone()
                if entry:
                    decision = json.loads(entry["payload"])
                    desk_review = dict(period=score["period"], action=decision["action"],
                                       recorded_at=entry["recorded_at"], actual=score["actual"],
                                       house_view=decision["house_view"], model_error=score["error"],
                                       house_error=decision["house_view"]-score["actual"])
                    if decision.get("paper_idea_id") is not None:
                        from api.ml.cpi_paper import paper_result
                        desk_review["paper"] = paper_result(fund, decision["paper_idea_id"], entry["recorded_at"])
                    break
    decision_open = bool(issued and issued[0]["period"] == datetime.now(NY).strftime("%Y-%m"))
    return dict(version=VERSION, paper_link_supported=True, latest_cycle=next(iter(ledger.events("cpi_cycle", 1)), None),
                paired_performance=paired_performance(issued, outcomes),
                decision_open=decision_open, desk_review=desk_review, promotion=evidence, **metrics,
                issued=next(iter(issued), None), scored=next(iter(outcomes), None))


def register_job(scheduler, misfire_grace_time):
    from apscheduler.triggers.cron import CronTrigger
    return scheduler.add_job(func=cycle, trigger=CronTrigger(hour=6, minute=40, timezone=scheduler.timezone),
                             id="us_cpi_first_print", replace_existing=True, max_instances=1,
                             coalesce=True, misfire_grace_time=misfire_grace_time)


def cycle():
    from api.event_dataset import dataset
    started = datetime.now(timezone.utc).isoformat()
    try:
        result = record(dataset())
    except Exception as exc:
        ledger.append("cpi_cycle", started, {"status": "Failed", "error_type": type(exc).__name__})
        raise
    ledger.append("cpi_cycle", started, {"status": result})
    return result


def shadow_challenger(dataset, rows):
    import subprocess
    import sys
    from api.ml.cpi_challenger import DOMAINS, VERSION as challenger_version
    metadata = {"version": challenger_version}
    if any(key in dataset.get("errors", {}) for key in DOMAINS):
        return dict(metadata, status="Release provider unavailable")
    cutoff = rows[-1][1]
    events = [{key: r[key] for key in ("event", "period", "date", "actual")}
              for r in dataset["events"] if r["event"] in DOMAINS and r["date"] <= cutoff]
    payload = {"events": events, "rows": rows}
    try:
        metadata["snapshot"] = ledger.snapshot(payload)
        run = subprocess.run([sys.executable, "-m", "api.ml.cpi_challenger"],
                             cwd=Path(__file__).resolve().parents[2], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=45, check=True)
        return {**metadata, **json.loads(run.stdout)}
    except subprocess.TimeoutExpired:
        return dict(metadata, status="Neural worker timed out")
    except (OSError, ValueError, subprocess.CalledProcessError):
        return dict(metadata, status="Neural worker unavailable")


def record(dataset):
    now = datetime.now(timezone.utc)
    day = now.astimezone(NY).date()
    rows = observations(dataset, day)
    if not rows or "us_cpi" in dataset.get("errors", {}):
        return "CPI unavailable"
    by_period = {period: (release, actual) for period, release, actual in rows}
    scored_ids = {r["identity"] for r in ledger.events("cpi_first_print_score", 10000)}
    issues = ledger.events("cpi_first_print", 10000)
    for item in issues:
        if item["identity"] in scored_ids:
            continue
        observed = by_period.get(item["period"])
        if observed and item["recorded_at"][:10] < observed[0]:
            release, actual = observed
            challenger = item.get("challenger") or {}
            comparison = {}
            if item.get("adaptive"):
                comparison["adaptive_error"] = item["adaptive"]["estimate"] - actual
            if challenger.get("estimate") is not None:
                comparison.update(challenger_error=challenger["estimate"]-actual, challenger_version=challenger["version"])
            ledger.append("cpi_first_print_score", item["identity"], dict(period=item["period"], release=release,
                          actual=actual, error=item["estimate"]-actual, baseline_error=item["baseline"]-actual, **comparison))
    period, release, baseline = rows[-1]
    # Constrain issuance to the beginning of the forecast horizon.
    if not 1 <= (day-date.fromisoformat(release)).days <= 3:
        return "Outside issuance window"
    target = next_month(period)
    if target != day.strftime("%Y-%m"):
        return "Unexpected release lag"
    estimate = forecast(rows)
    if estimate is None:
        return "Insufficient contiguous history"
    identity = f"{VERSION}/{target}"
    if any(r["identity"] == identity for r in issues):
        return "Already issued"
    snapshot = ledger.snapshot(rows)
    predictions = replay(rows)
    adaptive = adaptive_forecast(predictions, release, estimate, baseline)
    residuals = [abs(r["estimate"]-r["actual"]) for r in predictions[-24:]]
    radius = float(np.quantile(residuals, 0.9, method="higher")) if len(residuals) == 24 else None
    challenger = shadow_challenger(dataset, rows)
    added = ledger.append("cpi_first_print", identity, dict(period=target, inputs_through=release,
                          adaptive=adaptive, snapshot=snapshot, version=VERSION, estimate=estimate, baseline=baseline, challenger=challenger,
                          empirical_radius=radius, model_code=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
    return "Issued" if added else "Already issued"


def issue_evidence(period):
    identity = f"{VERSION}/{period}"
    with ledger.connect() as connection:
        record = connection.execute("SELECT recorded_at, payload FROM events WHERE kind=? AND identity=?",
                                    ("cpi_first_print", identity)).fetchone()
    if record is None:
        raise KeyError(period)
    issue = json.loads(record["payload"])
    digest = issue["snapshot"]
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Invalid snapshot identifier")
    path = ledger.ROOT / "snapshots" / (digest + ".json")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("Snapshot integrity check failed")
    rows = json.loads(content)
    return dict(issue=identity, recorded_at=record["recorded_at"], version=issue["version"],
                adaptive=issue.get("adaptive"), digest=digest, forecast=issue["estimate"], columns=["period", "release_date", "first_print_pct"],
                observations=rows)


def save_decision(fund, username, period, view, action, paper_idea_id=None):
    # Close before the reference month ends. The first print is published later.
    if datetime.now(NY).strftime("%Y-%m") != period:
        raise ValueError("Pre-release decision window closed")
    issue = next((r for r in ledger.events("cpi_first_print", 2) if r["period"] == period), None)
    if issue is None:
        raise ValueError("A scheduled shadow forecast is required")
    payload = dict(issue=issue["identity"], fund=fund, analyst=username, house_view=view, action=action)
    identity = ledger.digest([fund, username, issue["identity"]])
    if paper_idea_id is not None:
        from api.ml.cpi_paper import validate_idea
        payload["paper_idea_id"] = paper_idea_id
        with ledger.connect() as db:
            existing = db.execute("SELECT payload FROM events WHERE kind=? AND identity=?",
                                  ("cpi_analyst_decision", identity)).fetchone()
        if existing is None:
            validate_idea(fund, paper_idea_id)
    ledger.append("cpi_analyst_decision", identity, payload)
    return {"decision_id": identity, "paper_idea_id": paper_idea_id}

def promotion_review(scores):
    """One confirmatory review at 36 scored months. Estimates remain shadow-only."""
    scores = sorted(scores, key=lambda r: r["period"])
    required = 36
    policy = "cpi-mae-v1"
    if len(scores) < required:
        return dict(policy=policy, status="Collecting prospective evidence", observed=len(scores), required=required)
    cohort = scores[:required]
    if any(next_month(a["period"]) != b["period"] for a, b in zip(cohort, cohort[1:])):
        return dict(policy=policy, status="Incomplete monthly cohort; review coverage", observed=len(scores), required=required)
    gain = np.array([abs(r["baseline_error"])-abs(r["error"]) for r in cohort])
    # Circular moving-block bootstrap, three monthly observations per block.
    starts = np.random.default_rng(41).integers(required, size=(5000, required//3))
    indices = (starts[:, :, None] + np.arange(3)) % required
    lower = float(np.quantile(gain[indices].mean(axis=(1, 2)), .05))
    return dict(policy=policy, status="Eligible for human review" if lower > .02 else "Retain shadow",
                observed=len(scores), required=required, lower_gain_pp=lower)
