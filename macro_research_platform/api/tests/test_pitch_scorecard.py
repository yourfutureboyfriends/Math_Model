"""Analyst and committee scorecard (api/pitch_scorecard.py): direction from the pitch's own expected value, returns
against the benchmark signed so positive means the call worked, fair-value targets on traded prices, calibration once
the horizon has passed, per-analyst and committee summaries — and closing a pitch now records its price."""
from datetime import date

import pandas as pd
import pytest

from api import pitch_scorecard as sc


def S(vals, start="2026-01-02"):
    return pd.Series(vals, index=pd.bdate_range(start, periods=len(vals)), dtype=float)


def pitch(pid, analyst="ana", status="approved", bear=80, base=120, bull=150, probs=(0.2, 0.5, 0.3), price=100.0, horizon=1,
          decided="2026-01-02", closed=None):
    return {"id": pid, "symbol": "X", "title": f"P{pid}", "analyst": analyst, "status": status, "decided_at": f"{decided}T10:00:00+00:00",
            "decided_by": "pm", "approved_price": price, "closed_at": closed,
            "current": {"horizon_years": horizon, "scenarios": {"bear": {"value": bear, "probability": probs[0]},
                                                                "base": {"value": base, "probability": probs[1]},
                                                                "bull": {"value": bull, "probability": probs[2]}}}}


def test_a_long_that_beat_the_benchmark_and_reached_base():
    px = S([100, 110, 125, 121])
    bench = S([1.0, 1.01, 1.02, 1.05])
    r = sc.score_pitch(pitch(1), px, px, bench, date(2026, 1, 7))
    assert r["direction"] == "long" and r["return"] == pytest.approx(0.21)
    assert r["benchmark_return"] == pytest.approx(0.05) and r["excess"] == pytest.approx(1.21 / 1.05 - 1)
    assert r["signed_excess"] == r["excess"] and r["hit"] is True
    assert r["reached_base"] == "2026-01-06" and r["reached_best"] is None and r["broke_worst"] is None
    assert r["matured"] is False and r["brier"] is None and r["days"] == 5        # Fri 2 Jan → Wed 7 Jan


def test_a_short_is_signed_and_its_targets_flip():
    p = pitch(2, bear=60, base=80, bull=110)                   # expected value 0.2·60 + 0.5·80 + 0.3·110 = 85 < 100: short
    px = S([100, 95, 78, 70])
    bench = S([1.0, 1.0, 1.0, 1.0])
    r = sc.score_pitch(p, px, px, bench, date(2026, 1, 7))
    assert r["direction"] == "short" and r["return"] == pytest.approx(-0.30)
    assert r["signed_excess"] == pytest.approx(1 / 0.70 - 1) and r["hit"] is True
    assert r["reached_base"] == "2026-01-06" and r["reached_best"] is None and r["broke_worst"] is None
    up = sc.score_pitch(p, S([100, 115, 104, 104]), S([100, 115, 104, 104]), bench, date(2026, 1, 7))
    assert up["broke_worst"] == "2026-01-05" and up["hit"] is False


def test_calibration_once_closed_and_the_close_day_bounds_the_return():
    p = pitch(3, status="closed", closed="2026-01-06T15:00:00+00:00")
    px = S([100, 110, 145, 60])                                 # closed Tue 6 Jan, before the collapse
    r = sc.score_pitch(p, px, px, S([1, 1, 1, 1]), date(2026, 1, 7))
    assert r["end"] == "2026-01-06" and r["return"] == pytest.approx(0.45) and r["matured"]
    assert r["outcome"] == "bull" and r["brier"] == pytest.approx(0.2 ** 2 + 0.5 ** 2 + 0.7 ** 2)
    assert sc.score_pitch(pitch(4), S([]), S([]), None, date(2026, 1, 7))["measurable"] is False
    same_day = sc.score_pitch(pitch(5, decided="2026-01-07"), px, px, S([1, 1, 1, 1]), date(2026, 1, 7))
    assert same_day["measurable"] is False and "nothing to measure yet" in same_day["reason"]


def test_analyst_and_committee_tables():
    rows = [{"id": 1, "analyst": "ana", "status": "approved", "measurable": True, "signed_excess": 0.10, "hit": True, "reached_base": "d", "broke_worst": None, "brier": None},
            {"id": 2, "analyst": "ana", "status": "closed", "measurable": True, "signed_excess": -0.04, "hit": False, "reached_base": None, "broke_worst": "d", "brier": 0.3},
            {"id": 3, "analyst": "ben", "status": "rejected", "measurable": True, "signed_excess": 0.20, "hit": True, "reached_base": None, "broke_worst": None, "brier": None}]
    allp = [{"analyst": "ana", "status": "approved"}, {"analyst": "ana", "status": "closed"}, {"analyst": "ana", "status": "draft"},
            {"analyst": "ben", "status": "rejected"}]
    a = sc.aggregate(rows, allp)
    ana = next(x for x in a["analysts"] if x["analyst"] == "ana")
    assert (ana["pitches"], ana["approved"], ana["open"], ana["measured"]) == (3, 2, 1, 2)
    assert ana["approval_rate"] == 1.0 and ana["hit_rate"] == 0.5 and ana["avg_signed_excess"] == pytest.approx(0.03)
    assert ana["median_signed_excess"] == pytest.approx(0.03) and ana["best"] == 1 and ana["worst"] == 2
    assert ana["broke_worst_rate"] == 0.5 and ana["brier"] == 0.3 and ana["small_sample"]
    ben = next(x for x in a["analysts"] if x["analyst"] == "ben")
    assert ben["approval_rate"] == 0.0 and ben["measured"] == 0                 # rejected pitches aren't the analyst's record
    assert a["committee"]["rejected"]["avg_signed_excess"] == pytest.approx(0.20)
    assert a["committee"]["approved"]["measured"] == 2


def test_closing_a_pitch_records_its_price(tmp_path, monkeypatch):
    from api import funds, pitches
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    body = {"thesis": "Margins recover as input costs fall back.", "horizon_years": 1,
            "scenarios": {"bear": {"value": 80, "probability": 0.2}, "base": {"value": 120, "probability": 0.5}, "bull": {"value": 150, "probability": 0.3}},
            "kill_criteria": [{"type": "price_below", "level": 70}]}
    p = pitches.create("XYZ", "XYZ long", "ana", body)
    pitches.transition(p["id"], "ana", "submitted")
    pitches.transition(p["id"], "pm", "approved", "", 100.0, None)
    c = pitches.transition(p["id"], "pm", "closed", "", 131.5)
    assert c["status"] == "closed" and c["closed_price"] == 131.5 and c["closed_by"] == "pm" and c["closed_at"]
