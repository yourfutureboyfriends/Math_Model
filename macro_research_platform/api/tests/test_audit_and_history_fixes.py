"""Regressions from the Nov 2026 audit: failed accuracy checks keep their names, price history never ends on a
placeholder bar."""
import json
import subprocess

import pandas as pd


def test_audit_failures_are_named_with_both_values(tmp_path, monkeypatch):
    from api import ops_monitor
    monkeypatch.setattr(ops_monitor, "DIR", tmp_path / "monitor")
    monkeypatch.setattr(ops_monitor, "ROOT", tmp_path)
    out = tmp_path / "data" / "processed" / "audit"

    def fake_run(*a, **k):                     # the audit script writes its report; results name checks in "item"
        out.mkdir(parents=True, exist_ok=True)
        (out / "accuracy_x.json").write_text(json.dumps({"counts": {"PASS": 1, "FAIL": 1}, "results": [
            {"area": "Markets", "item": "S&P 500 close on 2026-11-04", "status": "PASS"},
            {"area": "Markets", "item": "NVDA close on 2026-11-04 vs Massive", "ours": 181.6, "ref": 200.13,
             "diff": -0.0926, "status": "FAIL", "note": "same-date comparison"}]}))
        return subprocess.CompletedProcess(a, 0)
    monkeypatch.setattr(ops_monitor.subprocess, "run", fake_run)
    ev = ops_monitor.run_audit()
    assert ev["severity"] == "critical"
    [f] = ev["failures"]
    assert f["check"] == "NVDA close on 2026-11-04 vs Massive"
    assert (f["ours"], f["ref"], f["status"]) == (181.6, 200.13, "FAIL")


def test_price_history_drops_placeholder_bars(monkeypatch):
    from api.marketdata import core, security
    idx = pd.to_datetime(["2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10"])
    df = pd.DataFrame({"Open": [1, 1, 1, None], "High": [1, 1, 1, None], "Low": [1, 1, 1, None],
                       "Close": [100.0, 110.0, 99.0, None], "Volume": [1, 1, 1, None]}, index=idx)
    monkeypatch.setattr(core, "yahoo_call", lambda f: df)
    monkeypatch.setattr(security, "_info", lambda s: {"currency": "JPY"})
    monkeypatch.setattr(security, "_cached", lambda key, ttl, fetch: fetch())
    rows = security.history("^N225")["rows"]
    assert [r["date"] for r in rows] == ["2026-11-09", "2026-11-06", "2026-11-05"]      # newest first, no null close
    assert abs(rows[0]["change_pct"] - (99 / 110 - 1)) < 1e-12


def test_regime_run_survives_a_pending_switch():
    from api.calculations.regime import confirmed_run_start
    # newest first: 4 days of raw "recovery" (pending, not yet confirmed) over a reflation run since 08-12
    days = [(f"d{i}", "recovery") for i in range(4)] + [(f"r{i}", "reflation") for i in range(60)] + [("x0", "goldilocks")] * 5
    assert confirmed_run_start(days, "reflation") == ("r59", True)
    # a 3-day blip inside the run doesn't end it; history running out makes it a lower bound
    blip = [("a", "reflation"), ("b", "recovery"), ("c", "recovery"), ("d", "recovery"), ("e", "reflation"), ("f", None)]
    assert confirmed_run_start(blip, "reflation") == ("e", False)
    # the old rule (stop at the first off day) returned no run at all here
    assert confirmed_run_start([("t", "recovery")] * 4, "reflation") == (None, False)


def test_recession_task_carries_the_cached_headline_without_fitting(monkeypatch):
    from api.ml import engine
    from api.models_ml import recession_ensemble as R
    monkeypatch.setattr(R, "compute", lambda: (_ for _ in ()).throw(AssertionError("listing tasks must not fit")))
    monkeypatch.setitem(R._mem, "data", {"available": True, "probability": 0.0495})
    ref = engine.headline_reference("recession_12m")
    assert ref["probability"] == 0.0495 and ref["label"] == "Dashboard headline"
    assert engine.headline_reference("oil_up_3m") is None
    monkeypatch.setitem(R._mem, "data", None)                       # nothing cached yet: no reference, no fit
    assert engine.headline_reference("recession_12m") is None
