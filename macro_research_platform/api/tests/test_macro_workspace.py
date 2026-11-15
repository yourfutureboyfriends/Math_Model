"""Macro workspace: unit contract, snapshots / what changed, monitoring, scenarios, release ledger extensions.

Fixtures below are hand-computed (independent of the implementation's formulas)."""
from datetime import datetime, timedelta, timezone

import pytest

from api import macro_units as mu
from api import macro_workspace as mw
from api.tests.test_funds import env  # noqa: F401  (HTTP fixture)
from api.workflows import macro_releases, store


@pytest.fixture
def db(tmp_path, monkeypatch):
    import api.config as cfg
    url = f"sqlite:///{tmp_path}/app.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(cfg, "DATABASE_URL", url)
    return tmp_path


# ── Unit contract ────────────────────────────────────────────────────────────
def test_unit_conversions_match_hand_computed_fixtures():
    assert mu.pp_to_bp(0.25) == pytest.approx(25.0)
    assert mu.bp_to_pp(-37.5) == pytest.approx(-0.375)
    # 1% q/q compounds to 4.060401% annualised; 4.060401% saar de-annualises back to 1%.
    assert mu.annualise_qoq(1.0) == pytest.approx(4.060401, abs=1e-6)
    assert mu.deannualise_saar(4.060401) == pytest.approx(1.0, abs=1e-6)
    # 2.0 → 2.5 is +0.5 pp but +25% as a percent change.
    assert mu.pp_change(2.5, 2.0) == pytest.approx(0.5)
    assert mu.pct_change(2.5, 2.0) == pytest.approx(25.0)
    # Common-currency: +10% local, −5% currency → (1.10 × 0.95) − 1 = +4.5%.
    assert mu.common_currency_return(10.0, -5.0) == pytest.approx(4.5)
    # y/y by DATE: a missing month does not shift the base period.
    levels = {"2025-09": 100.0, "2025-11": 101.0, "2026-09": 103.0, "2026-11": 103.02}
    assert mu.yoy_by_date(levels, "2026-11") == pytest.approx(2.0)
    assert mu.yoy_by_date(levels, "2026-10") is None


def test_valid_zero_kept_and_non_finite_rejected():
    assert mu.finite(0) == 0.0 and mu.finite("0") == 0.0
    for bad in (None, float("nan"), float("inf"), "abc", True):
        assert mu.finite(bad) is None


def test_incompatible_comparisons_are_refused_with_reason():
    yoy = mu.descriptor("pct_change", "yoy", "nsa", "nominal")
    qoq_saar = mu.descriptor("pct_change", "qoq_saar", "sa", "real")
    ok, why = mu.compatible(yoy, qoq_saar)
    assert not ok and "transformation" in why
    level = mu.descriptor("pct", "level")
    assert not mu.compatible(level, mu.descriptor("pct_change", "yoy"))[0]
    qoq_sa, qoq_nsa = mu.descriptor("pct_change", "qoq", "sa"), mu.descriptor("pct_change", "qoq", "nsa")
    assert not mu.compatible(qoq_sa, qoq_nsa)[0]                 # period-on-period needs the same adjustment
    a = mu.descriptor("pct_change", "yoy", "nsa", "nominal", measure="HICP")
    b = mu.descriptor("pct_change", "yoy", "nsa", "nominal", measure="National CPI")
    ok, why = mu.compatible(a, b)
    assert ok and "measure" in why                               # comparable units, disclosed definition gap
    with pytest.raises(ValueError):
        mu.convert(2.0, yoy, mu.descriptor("pct_change", "qoq"))
    assert mu.convert(1.0, mu.descriptor("pct_change", "qoq"), mu.descriptor("pct_change", "qoq_saar")) == pytest.approx(4.060401)


def test_global_macro_cells_carry_units_and_measure():
    from datetime import date
    from api.global_macro import _cell, _desc, _cpi_index, ECONOMIES
    c = _cell(0.0, "2026-09", "cpi", date(2026, 11, 15), "OECD", desc=_desc("cpi", "HICP"))
    assert c["value"] == 0.0 and c["unit"]["label"] == "% y/y" and c["unit"]["measure"] == "HICP"
    assert _cell(float("nan"), "2026-09", "cpi", date(2026, 11, 15), "OECD")["value"] is None
    area = next(e["oecd"] for e in ECONOMIES if e["code"] == "DE")
    rows = [{"REF_AREA": area, "TIME_PERIOD": "2026-09", "OBS_VALUE": "2.1", "EXPENDITURE": "_T", "METHODOLOGY": "HICP"}]
    measures = {}
    out = _cpi_index(rows, [], measures)
    assert out[area] == ("2026-09", 2.1) and measures[area] == "HICP"


# ── Snapshots and what changed ───────────────────────────────────────────────
def dash(**o):
    base = {"regime": {"current": "recovery", "confidenceScore": 0.55, "duration": 0},
            "recession": {"probability": 0.06}, "ensemble": {"score": 0.63, "conviction": "Medium"},
            "nowcast": {"gdpNowcast": 3.5, "quarter": "2026Q4",
                        "models": [{"model": "Atlanta Fed GDPNow", "value": 3.5, "quarter": "2026Q4"},
                                   {"model": "NY Fed Staff Nowcast", "value": 2.0, "quarter": "2026Q4"}]},
            "keyMetrics": {"tenYearYield": 4.1, "vix": 19.0}, "metadata": {"dataStatus": "current"},
            "dataToWatch": [{"indicator": "CPI", "nextRelease": "2026-11-20", "dateBasis": "scheduled", "seriesId": "CPIAUCSL"}]}
    for k, v in o.items():
        base[k] = {**base.get(k, {}), **v} if isinstance(v, dict) else v
    return base


def fresh(*series):
    return {"available": True, "checked_at": "2026-11-15T00:00:00", "series": [
        {"series_id": sid, "name": sid, "unit": "%", "frequency": "M", "last_observation_date": d, "latest_value": v,
         "state": st, "status": "FRESH"} for sid, d, v, st in series]}


def test_first_snapshot_has_no_history_and_says_when_history_starts(db):
    assert mw.overview()["available"] is False
    mw.capture(dash(), fresh(("UNRATE", "2026-10-01", 4.3, "CURRENT")), now="2026-11-14T10:00:00+00:00", version="v1")
    v = mw.overview()
    assert v["available"] and not v["comparison_available"] and v["history_starts"] == "2026-11-14T10:00:00+00:00"
    assert v["current"]["outputs"]["regime_confidence"] == 0.55        # valid values kept
    # identical content does not create a second snapshot
    assert not mw.capture(dash(), fresh(("UNRATE", "2026-10-01", 4.3, "CURRENT")), now="2026-11-14T11:00:00+00:00", version="v1")["created"]
    assert mw.snapshot_list()["count"] == 1


def test_new_release_revision_and_attribution(db):
    mw.capture(dash(), fresh(("UNRATE", "2026-09-01", 4.3, "CURRENT"), ("CPIAUCSL", "2026-09-01", 2.9, "CURRENT")),
               now="2026-11-01T10:00:00+00:00", version="v1")
    mw.capture(dash(recession={"probability": 0.12}),
               fresh(("UNRATE", "2026-10-01", 4.4, "CURRENT"), ("CPIAUCSL", "2026-09-01", 3.0, "LATE")),
               now="2026-11-08T10:00:00+00:00", version="v1")
    v = mw.overview("previous")
    kinds = {(i["type"], i.get("series_id") or i.get("output")) for i in v["items"]}
    assert ("new_release", "UNRATE") in kinds and ("revision", "CPIAUCSL") in kinds
    assert ("model_output", "recession_probability") in kinds
    attribution = next(i for i in v["items"] if i["type"] == "attribution")
    assert attribution["basis"] == "new_data"
    rel = next(i for i in v["items"] if i["type"] == "new_release")
    assert rel["first_seen_by_server"] == "2026-11-08T10:00:00+00:00" and "not the agency" in rel["availability_note"]
    assert all("link" in i and "evidence" in i for i in v["items"])
    assert any(g["series_id"] == "CPIAUCSL" for g in v["gaps"])
    # a model/configuration change alone is attributed to the model
    mw.capture(dash(recession={"probability": 0.20}),
               fresh(("UNRATE", "2026-10-01", 4.4, "CURRENT"), ("CPIAUCSL", "2026-09-01", 3.0, "LATE")),
               now="2026-11-09T10:00:00+00:00", version="v2")
    a = next(i for i in mw.overview()["items"] if i["type"] == "attribution")
    assert a["basis"] == "model_or_configuration"
    # comparison to a timestamp before history starts is refused, not reconstructed
    old = mw.overview("2026-10-01T00:00:00+00:00")
    assert not old["comparison_available"] and "No stored snapshot" in old["reason"]
    # explicit snapshot comparison
    first = mw.snapshot_list()["snapshots"][-1]["id"]
    assert mw.overview(f"snapshot:{first}")["base"]["id"] == first


def test_disagreement_is_model_disagreement_not_interval(db):
    mw.capture(dash(), fresh(), now="2026-11-14T10:00:00+00:00", version="v1")
    d = mw.overview()["disagreements"]
    assert any("not a statistical interval" in x["statement"] for x in d)


def test_nowcast_evidence_preserves_record_times_and_excludes_late_records(db):
    mw.capture(dash(), fresh(), now="2026-11-01T10:00:00+00:00", version="v1")
    mw.capture(dash(nowcast={"gdpNowcast": 3.1, "models": [{"model": "Atlanta Fed GDPNow", "value": 3.1, "quarter": "2026Q4"}]}),
               fresh(), now="2026-11-10T10:00:00+00:00", version="v1")
    ev = mw.nowcast_evidence({})
    row = next(r for r in ev["rows"] if r["model"] == "Atlanta Fed GDPNow")
    assert row["first"]["value"] == 3.5 and row["first"]["recorded_at"] == "2026-11-01T10:00:00+00:00"
    assert row["last"]["value"] == 3.1 and row["status"] == "pending" and row["error_pp"] is None
    matured = mw.nowcast_evidence({"2026Q4": {"value": 2.8, "vintage_date": "2027-01-29"}})
    r = next(r for r in matured["rows"] if r["model"] == "Atlanta Fed GDPNow")
    assert r["status"] == "matured" and r["error_pp"] == pytest.approx(0.3)


# ── Monitoring ───────────────────────────────────────────────────────────────
def test_alert_dedupe_cooldown_categories_and_fund_isolation(db):
    mw.capture(dash(), fresh(("UNRATE", "2026-09-01", 4.3, "CURRENT")), now="2026-11-01T10:00:00+00:00", version="v1")
    mw.capture(dash(), fresh(("UNRATE", "2026-10-01", 4.4, "LATE")), now="2026-11-08T10:00:00+00:00", version="v1")
    rel = mw.rule_save("A", "alice", {"kind": "release", "params": {"series_id": "UNRATE"}, "cooldown_minutes": 60})
    gap = mw.rule_save("A", "alice", {"kind": "source_overdue", "params": {}})
    assert rel["category"] == "economic_signal" and gap["category"] == "data_quality"
    t0 = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)
    first = mw.evaluate("A", "alice", now=t0)
    assert {f["category"] for f in first["fired"]} == {"economic_signal", "data_quality"}
    again = mw.evaluate("A", "alice", now=t0 + timedelta(minutes=5))
    assert again["fired"] == [] and {s["reason"] for s in again["suppressed"]} == {"duplicate"}
    events = [e for e in store.events("A", "alice") if e["payload"].get("kind") == "macro_monitor"]
    assert len(events) == 2
    assert store.events("B", "alice") == [] and mw.rules("A", "bob") == []
    with pytest.raises(ValueError):
        mw.rule_delete("A", "bob", rel["id"])
    with pytest.raises(ValueError):
        mw.rule_save("A", "alice", {"kind": "threshold", "params": {"output": "vix", "op": ">", "value": 30}})


def test_cooldown_suppresses_a_new_key_until_elapsed(db):
    mw.capture(dash(), fresh(), now="2026-11-01T10:00:00+00:00", version="v1")
    r = mw.rule_save("A", "alice", {"kind": "threshold", "params": {"output": "vix", "op": ">=", "value": 15}, "cooldown_minutes": 120})
    t0 = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    assert len(mw.evaluate("A", "alice", now=t0)["fired"]) == 1
    mw.rule_save("A", "alice", {"id": r["id"], "kind": "threshold", "params": {"output": "vix", "op": ">=", "value": 16}, "cooldown_minutes": 120})
    assert mw.evaluate("A", "alice", now=t0 + timedelta(minutes=30))["suppressed"][0]["reason"] == "cooldown"
    assert len(mw.evaluate("A", "alice", now=t0 + timedelta(minutes=121))["fired"]) == 1


# ── Scenarios ────────────────────────────────────────────────────────────────
def scenario(**kw):
    return {"name": "Hawkish surprise", "horizon": "instantaneous", "baseline_date": "2026-11-14",
            "transmission_assumptions": "Policy surprise passes partly to the long end; USD strengthens.",
            "shocks": [{"kind": "policy_rate", "magnitude": 50}, {"kind": "usd", "magnitude": 3},
                       {"kind": "inflation_surprise", "magnitude": 0.3}], **kw}


def test_scenario_assumptions_units_and_unsupported_exposures(db):
    with pytest.raises(ValueError):
        mw.scenario_validate({**scenario(), "transmission_assumptions": ""})
    with pytest.raises(ValueError):
        mw.scenario_validate(scenario(shocks=[{"kind": "usd", "magnitude": 3, "units": "bp"}]))
    with pytest.raises(ValueError):
        mw.scenario_validate(scenario(shocks=[{"kind": "usd", "magnitude": float("nan")}]))
    s = mw.scenario_save("A", "alice", scenario())
    assert s["label"] == "HYPOTHETICAL" and mw.scenarios("B", "alice") == [] and mw.scenarios("A", "bob") == []
    plan = mw.scenario_plan(s)
    assert plan["sliders"] == {"usd_pct": pytest.approx(0.03)}         # 3% → engine fraction 0.03
    assert {u["shock"] for u in plan["unsupported"]} == {"policy_rate", "inflation_surprise"}
    with_assumption = mw.scenario_validate(scenario(shocks=[{"kind": "policy_rate", "magnitude": 50, "assumed_10y_passthrough_bp": 15}]))
    p2 = mw.scenario_plan(with_assumption)
    assert p2["sliders"] == {"rates_bp": 15} and "User assumption" in p2["user_assumptions"][0]["statement"]
    with pytest.raises(store.Conflict):
        mw.scenario_save("A", "alice", {**scenario(), "id": s["id"]}, expected_version=0)


def test_scenario_outside_engine_range_is_refused_not_clamped():
    import asyncio
    with pytest.raises(ValueError):
        asyncio.run(mw.scenario_run(mw.scenario_validate(scenario(shocks=[{"kind": "usd", "magnitude": 40}]))))


def test_unsupported_only_scenario_runs_without_inventing_impact():
    import asyncio
    out = asyncio.run(mw.scenario_run(mw.scenario_validate(scenario(shocks=[{"kind": "growth_surprise", "magnitude": -1}]))))
    assert out["model_estimate"] is None and out["unsupported_shocks"][0]["shock"] == "growth_surprise"
    assert "not causal" in out["method"] or "not causal effects" in out["method"]


def test_handoff_carries_snapshot_and_creates_no_order(db):
    mw.capture(dash(), fresh(), now="2026-11-01T10:00:00+00:00", version="v1")
    rec = mw.handoff("A", "alice", {"source": "overview", "title": "Macro view for IC"})
    p = rec["payload"]
    assert p["kind"] == "macro_handoff" and p["attached"]["snapshot"]["model_version"] == "v1"
    assert "no order" in p["execution"]
    assert all(r["payload"].get("kind") != "macro_handoff" for r in store.records("B", "alice"))


# ── Release ledger extensions ────────────────────────────────────────────────
def release(**kw):
    return {"country": "US", "indicator": "CPI", "reference_period": "2026-01", "units": "percent", "transformation": "month-on-month",
            "seasonal_adjustment": "SA", "entry_type": "forecast", "forecast_basis": "analyst", "value": .3,
            "scheduled_at": "2026-02-10T13:30:00Z", "published_at": None, "source": "Test analyst",
            "source_url": "https://example.com/source", "supersedes": None, "linked_symbols": [], **kw}


def test_dst_local_time_and_unknown_time_deadline():
    # 13:30Z on 10 Feb is 08:30 EST (−05:00); 12:30Z on 10 Jul is 08:30 EDT (−04:00).
    w = macro_releases.local_time("2026-02-10T13:30:00+00:00", "America/New_York", True)
    s = macro_releases.local_time("2026-07-10T12:30:00+00:00", "America/New_York", True)
    assert w["local"].startswith("2026-02-10T08:30") and w["utc_offset"] == "-0500"
    assert s["local"].startswith("2026-07-10T08:30") and s["utc_offset"] == "-0400"
    # Unknown time: a forecast must precede the start of the local day.
    d = macro_releases.release_deadline("2026-07-10T12:30:00+00:00", "America/New_York", False)
    assert d.isoformat().startswith("2026-07-10T00:00:00-04:00")
    with pytest.raises(ValueError):
        macro_releases._schedule_fields({"timezone": "Mars/Olympus"})


def test_unknown_time_forecast_on_release_day_is_not_predeclared(db, monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-02-10T06:00:00+00:00")       # 01:00 ET on release day
    f = macro_releases.add("A", "alice", release(time_known=False, timezone="America/New_York"))
    assert not f["predeclared_before_scheduled_release"]


def test_cancelled_and_rescheduled_events_and_event_detail(db, monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-02-01T12:00:00+00:00")
    macro_releases.add("A", "alice", release())
    monkeypatch.setattr(store, "now", lambda: "2026-02-02T12:00:00+00:00")
    macro_releases.add("A", "alice", release(entry_type="schedule", value=None, event_status="rescheduled",
                                             scheduled_at="2026-02-12T13:30:00Z", schedule_status="verified"))
    with pytest.raises(ValueError):
        macro_releases.add("A", "alice", release(entry_type="schedule", value=1.0))
    ev = macro_releases.event_detail("A", "alice", macro_releases.ledger("A", "alice")["events"][0]["event_id"])
    assert ev["schedule"]["event_status"] == "rescheduled" and ev["schedule"]["schedule_status"] == "verified"
    assert ev["schedule"]["scheduled_at_utc"].startswith("2026-02-12") and len(ev["schedule_history"]) == 1
    assert ev["consensus"] == "unavailable" and ev["first_recorded_actual"] is None
    with pytest.raises(ValueError):
        macro_releases.event_detail("B", "alice", ev["event_id"])


def test_ledger_truncates_whole_events_never_partial(db, monkeypatch):
    clock = iter(f"2026-01-{d:02d}T{h:02d}:00:00+00:00" for d in range(1, 29) for h in range(0, 24))
    monkeypatch.setattr(store, "now", lambda: next(clock))
    for m in range(1, 7):
        period = f"2025-{m:02d}"
        for src in ("A", "B", "C"):
            macro_releases.add("F", "o", release(reference_period=period, source=f"src {src}", scheduled_at="2026-03-01T13:30:00Z"))
    out = macro_releases.ledger("F", "o", limit=4)
    assert out["truncated"] and out["events_returned"] == 4 and out["events_total"] == 6
    assert all(len(e["entries"]) == 3 for e in out["events"])


def test_standardised_surprise_needs_an_aligned_sample(db, monkeypatch):
    t = [datetime(2025, 1, 1, tzinfo=timezone.utc)]

    def now():
        t[0] += timedelta(hours=1)
        return t[0].isoformat()
    monkeypatch.setattr(store, "now", now)
    surprises = [0.1, -0.1, 0.2, -0.2, 0.1, -0.1, 0.2, -0.2, 0.4]
    for i, s in enumerate(surprises):
        period = f"2024-{i + 1:02d}"
        sched = (t[0] + timedelta(days=1)).isoformat()
        macro_releases.add("A", "alice", release(reference_period=period, scheduled_at=sched, value=0.0))
        t[0] += timedelta(days=2)
        macro_releases.add("A", "alice", release(reference_period=period, scheduled_at=sched, entry_type="actual",
                                                 value=s, published_at=(t[0] - timedelta(hours=2)).isoformat()))
    events = {e["identity"]["reference_period"]: e["event_id"] for e in macro_releases.ledger("A", "alice")["events"]}
    small = macro_releases.event_detail("A", "alice", events["2024-05"])["standardised"][0]
    assert small["standardised_surprise"] is None and small["sample_size"] == 4
    last = macro_releases.event_detail("A", "alice", events["2024-09"])["standardised"][0]
    import statistics
    assert last["sample_size"] == 8
    assert last["standardised_surprise"] == pytest.approx(0.4 / statistics.stdev(surprises[:8]), abs=1e-3)


def test_http_routes_scope_by_fund_and_owner(env):  # noqa: F811
    c = env("analyst")
    assert c.get("/api/v1/workflows/macro/workspace/overview").status_code == 200
    r = c.post("/api/v1/workflows/macro/workspace/rules", json={"kind": "release", "params": {"series_id": "UNRATE"}})
    assert r.status_code == 200, r.text
    assert env("pm").get("/api/v1/workflows/macro/workspace/rules").json()["rules"] == []
    s = c.post("/api/v1/workflows/macro/workspace/scenarios", json=scenario())
    assert s.status_code == 200, s.text
    assert env("pm").get("/api/v1/workflows/macro/workspace/scenarios").json()["scenarios"] == []
    assert env("pm").post(f"/api/v1/workflows/macro/workspace/scenarios/{s.json()['id']}/run").status_code == 422
    from fastapi.testclient import TestClient
    from api.main import app
    assert TestClient(app).get("/api/v1/workflows/macro/workspace/overview").status_code == 401


def test_global_macro_history_helpers_keep_frequencies_apart():
    from api.global_macro import area_history, month_end_history
    daily = [("2026-09-29", 4.5), ("2026-09-30", 4.25), ("2026-10-15", float("nan")), ("2026-10-31", 4.0)]
    assert month_end_history(daily) == [{"period": "2026-09", "value": 4.25}, {"period": "2026-10", "value": 4.0}]
    rows = [{"REF_AREA": "AUS", "TIME_PERIOD": "2026-Q2", "OBS_VALUE": "2.1"},
            {"REF_AREA": "DEU", "TIME_PERIOD": "2026-08", "OBS_VALUE": "2.0", "METHODOLOGY": "HICP"},
            {"REF_AREA": "DEU", "TIME_PERIOD": "2026-08", "OBS_VALUE": "1.8", "METHODOLOGY": "N"},
            {"REF_AREA": "DEU", "TIME_PERIOD": "2026-09", "OBS_VALUE": "0", "METHODOLOGY": "N"}]
    assert area_history(rows, "AUS") == []                                  # quarterly never enters a monthly history
    assert area_history(rows, "DEU", "N") == [{"period": "2026-08", "value": 1.8}, {"period": "2026-09", "value": 0.0}]
    assert area_history(rows, "DEU", "HICP") == [{"period": "2026-08", "value": 2.0}]


def test_history_like_keeps_the_latest_values_frequency():
    from api.global_macro import history_like
    rows = [{"REF_AREA": "AUS", "TIME_PERIOD": p, "OBS_VALUE": v} for p, v in
            [("2026-Q1", "4.1"), ("2026-Q2", "4.2"), ("2026-07", "4.3"), ("2026-08", "4.4")]]
    assert [x["period"] for x in history_like(rows, "AUS", "2026-Q2")] == ["2026-Q1", "2026-Q2"]
    assert [x["period"] for x in history_like(rows, "AUS", "2026-08")] == ["2026-07", "2026-08"]
    assert history_like(rows, "AUS", None) == []
