"""Limit history (api/limit_monitor.py): transitions only, N/A never shown as OK, one acknowledgement."""
from __future__ import annotations

import pytest


@pytest.fixture()
def mon(tmp_path, monkeypatch):
    from api import funds, limit_monitor
    path = str(tmp_path / "d.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    limit_monitor._ready.clear()
    return limit_monitor


def _ev(**vals):
    from api.calculations.limits import evaluate_limits, merge_limits
    return evaluate_limits(vals, merge_limits(None))


def test_records_transitions_only(mon):
    full = dict(gross_exposure=1.0, net_exposure_abs=0.5, single_name=0.05, top5=0.2, var95_1d=0.01, drawdown=0.01,
                liquidity_days=1.0, equity_beta_abs=0.3, rates_beta_abs=0.1, asset_class_max=0.5)
    assert mon.observe(_ev(**full), 1e6, "t") == []                    # first sight, all OK: nothing to record
    e = mon.observe(_ev(**{**full, "single_name": 0.12}), 1e6, "t")
    assert [(x["metric"], x["from_status"], x["to_status"]) for x in e] == [("single_name", None, "WARN")]
    assert mon.observe(_ev(**{**full, "single_name": 0.12}), 1e6, "t") == []      # unchanged
    e = mon.observe(_ev(**{**full, "single_name": 0.20}), 1e6, "t")
    assert e[0]["from_status"] == "WARN" and e[0]["to_status"] == "BREACH"
    e = mon.observe(_ev(**{**full, "single_name": 0.05}), 1e6, "t")
    assert e[0]["to_status"] == "OK"
    assert [h["to_status"] for h in mon.history(metric="single_name")] == ["OK", "BREACH", "WARN"]


def test_missing_metric_is_na_and_recorded(mon):
    ev = _ev(gross_exposure=1.0)
    by = {r["metric"]: r for r in ev["limits"]}
    assert by["drawdown"]["status"] == "N/A" and ev["overall"] == "OK"
    rows = mon.observe(ev, None, "t")
    assert {r["to_status"] for r in rows} == {"N/A"}


def test_acknowledge_once(mon):
    rows = mon.observe(_ev(var95_1d=0.03), 1e6, "t")
    eid = next(r["id"] for r in rows if r["metric"] == "var95_1d")
    assert mon.acknowledge(eid, "risk", "hedged")["ack_by"] == "risk"
    with pytest.raises(ValueError):
        mon.acknowledge(eid, "risk", "again")
    assert mon.acknowledge(99999, "risk", None) is None
