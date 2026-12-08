from datetime import date, datetime, timedelta, timezone

from api.ml import inflation_pilot as pilot


def fixture():
    rows = []
    period = "2018-01"
    for i in range(84):
        release = pilot.next_month(period) + "-10"
        rows.append(dict(event="us_cpi", period=period, date=release, actual=(i % 7) / 10))
        period = pilot.next_month(period)
    return {"events": rows}


def test_future_outcome_does_not_change_prediction():
    dataset = fixture()
    rows = pilot.observations(dataset, date(2026, 1, 1))
    original = pilot.replay(rows)
    dataset["events"][-1]["actual"] = 100
    changed = pilot.replay(pilot.observations(dataset, date(2026, 1, 1)))
    assert changed[:-1] == original[:-1]
    assert changed[-1]["estimate"] == original[-1]["estimate"]
    assert changed[-1]["actual"] == 100
    assert pilot.forecast(rows[:-2] + rows[-1:]) is None


def test_issue_retry_score_and_revisions(tmp_path, monkeypatch):
    dataset = fixture()
    last = dataset["events"][-1]
    from api.ml.cpi_challenger import DOMAINS
    dataset["events"].extend([dict(row, event=domain) for row in dataset["events"] for domain in DOMAINS[1:]])
    day = datetime.fromisoformat(last["date"]).replace(hour=15, tzinfo=timezone.utc) + timedelta(days=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return day.astimezone(tz)

    monkeypatch.setattr(pilot, "datetime", Clock)
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)
    assert pilot.record(dataset) == "Issued"
    assert pilot.record(dataset) == "Already issued"
    issue, = pilot.ledger.events("cpi_first_print")
    evidence = pilot.issue_evidence(issue["period"])
    assert pilot.forecast(evidence["observations"]) == issue["estimate"]
    import pytest
    (tmp_path / "snapshots" / (evidence["digest"] + ".json")).write_text("[]")
    with pytest.raises(ValueError, match="integrity"):
        pilot.issue_evidence(issue["period"])
    # Set a future release date relative to the actual immutable ledger timestamp.
    release = datetime.fromisoformat(issue["recorded_at"]) + timedelta(days=31)
    dataset["events"].append(dict(event="us_cpi", period=issue["period"], date=release.date().isoformat(), actual=.2))
    day = release + timedelta(days=6)
    pilot.record(dataset)
    dataset["events"][-1]["actual"] = .9
    pilot.record(dataset)
    score, = pilot.ledger.events("cpi_first_print_score")
    if issue["challenger"]["status"] == "Issued":
        assert score["challenger_error"] == issue["challenger"]["estimate"] - .2
    assert score["actual"] == .2
    assert score["error"] == issue["estimate"] - .2


def test_summary_endpoint_replays_cached_dataset(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routers import events

    data = dict(fixture(), assets={}, event_types={"us_cpi": "US CPI"}, hash="fixture", version="test")

    async def cached():
        return data

    monkeypatch.setattr(events, "_ds", cached)
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)
    app = FastAPI()
    app.include_router(events.router)
    with TestClient(app) as client:
        response = client.get("/api/v1/research/events/summary?event=us_cpi")
        assert response.status_code == 200
        result = response.json()
        assert result["inflation_pilot"]["assessed"] == 24
        assert result["inflation_pilot"]["issued"] is None
        assert result["opinion"]["status"]
        assert client.post("/api/v1/research/events/inflation-decision", json={
            "period": "2026-11", "view": .25, "action": "hold"}).status_code == 401


def test_continuous_policy_uses_only_first_confirmatory_cohort():
    scores = [dict(period=row["period"], error=.1, baseline_error=.2) for row in fixture()["events"]]
    assert pilot.promotion_review(scores[:35])["status"] == "Collecting prospective evidence"
    assert pilot.promotion_review(scores)["status"] == "Eligible for human review"
    assert pilot.promotion_review(scores[1:20] + scores[22:])["status"].startswith("Incomplete")


def test_desk_decisions_are_scoped_immutable_and_unavailable_before_issue(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)
    period = datetime.now(pilot.NY).strftime("%Y-%m")
    with pytest.raises(ValueError, match="scheduled"):
        pilot.save_decision("main", "analyst", period, .2, "hold")
    pilot.ledger.append("cpi_first_print", "fixture", {"period": period})
    first = pilot.save_decision("main", "analyst", period, .2, "hold")
    assert first == pilot.save_decision("main", "analyst", period, .2, "hold")
    assert first != pilot.save_decision("other", "analyst", period, .2, "hold")
    with pytest.raises(ValueError, match="conflict"):
        pilot.save_decision("main", "analyst", period, .4, "review exposure")


def test_settled_house_view_visible_only_to_its_owner(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)
    period = datetime.now(pilot.NY).strftime("%Y-%m")
    identity = f"{pilot.VERSION}/{period}"
    pilot.ledger.append("cpi_first_print", identity, {"period": period})
    pilot.save_decision("main", "analyst", period, .3, "hold")
    pilot.ledger.append("cpi_first_print_score", identity, dict(period=period, actual=.2, error=.05, baseline_error=.2))
    assert pilot.report(fixture(), "main", "analyst")["desk_review"]["house_error"] == pytest.approx(.1)
    for fund, user in [("other", "analyst"), ("main", "someone_else"), (None, None)]:
        assert pilot.report(fixture(), fund, user)["desk_review"] is None


def test_cached_replay_changes_when_vintage_changes_and_reads_new_issues(tmp_path, monkeypatch):
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)
    data = fixture()
    first = pilot.report(data)
    pilot.ledger.append("cpi_first_print", "test-id", {"period": "2024-12"})
    second = pilot.report(data)
    assert first["issued"] is None
    assert second["issued"]["identity"] == "test-id"
    data["events"][-1]["actual"] += 1
    third = pilot.report(data)
    assert third["latest_replay"]["actual"] == second["latest_replay"]["actual"] + 1


def test_neural_worker_timeout_and_source_failure_keep_ridge_eligible(monkeypatch, tmp_path):
    import subprocess
    dataset = fixture()
    rows = pilot.observations(dataset, date(2026, 1, 1))
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(subprocess, "run", timeout)
    assert pilot.shadow_challenger(dataset, rows)["status"] == "Neural worker timed out"
    dataset["errors"] = {"us_core_cpi": "provider offline"}
    assert pilot.shadow_challenger(dataset, rows)["status"] == "Release provider unavailable"
    assert pilot.forecast(rows) is not None


def test_cycle_persists_provider_failure_and_abstention(monkeypatch, tmp_path):
    import pytest
    from api import event_dataset
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path)

    def offline():
        raise TimeoutError("provider timed out")

    monkeypatch.setattr(event_dataset, "dataset", offline)
    with pytest.raises(TimeoutError):
        pilot.cycle()
    latest, = pilot.ledger.events("cpi_cycle")
    assert (latest["status"], latest["error_type"]) == ("Failed", "TimeoutError")
    monkeypatch.setattr(event_dataset, "dataset", lambda: {"events": []})
    assert pilot.cycle() == "CPI unavailable"
    assert pilot.report(fixture())["latest_cycle"]["status"] == "CPI unavailable"
    assert not pilot.ledger.events("cpi_first_print")


def test_paired_metrics_exclude_legacy_abstentions_and_pending_from_errors():
    from api.ml.cpi_challenger import VERSION as neural
    issues = [dict(identity=f"{pilot.VERSION}/{i}", challenger={"version": neural}) for i in range(4)]
    issues[0].pop("challenger")
    scores = [dict(identity=row["identity"], period=f"2025-0{i+1}", error=4) for i, row in enumerate(issues[:3])]
    scores[1].update(error=-0.25, challenger_error=0, challenger_version=neural)
    assert pilot.paired_performance(issues, scores) == dict(
        version=neural, review=dict(policy="cpi-neural-vs-ridge-mae-v1", required=36,
                                    status="Collecting prospective evidence"), matured=2, paired=1, awaiting_print=1, ridge_mae=0.25, neural_mae=0)
    assert pilot.paired_performance(issues, [])["ridge_mae"] is None


def test_neural_review_freezes_first_cohort_even_after_later_scores():
    from api.ml.cpi_challenger import VERSION as neural
    issues, scores = [], []
    period = "2024-01"
    for _ in range(37):
        identity = f"{pilot.VERSION}/{period}"
        issues.append(dict(identity=identity, challenger={"version": neural}))
        scores.append(dict(identity=identity, period=period, error=.3,
                           challenger_error=.1, challenger_version=neural))
        period = pilot.next_month(period)
    scores[-1]["challenger_error"] = 10
    assert pilot.paired_performance(issues, scores)["review"]["status"] == "Eligible for human review"
    del scores[0]["challenger_error"]
    assert "incomplete paired coverage" in pilot.paired_performance(issues, scores)["review"]["status"]


def test_adaptive_weights_ignore_future_outcomes_and_discount_old_errors():
    row = dict(release="2025-01-01", actual=1., estimate=1., baseline=0.)
    future = dict(row, release="2026-01-01", actual=-20.)
    blend = lambda rows, day: pilot.adaptive_forecast(rows, day, 1., 0.)
    assert blend([], "2025-01-01")["estimate"] == .5
    early = blend([row], "2025-01-01")
    assert blend([row, future], "2025-01-01") == early
    assert .5 < blend([row], "2025-07-01")["estimate"] < early["estimate"]
