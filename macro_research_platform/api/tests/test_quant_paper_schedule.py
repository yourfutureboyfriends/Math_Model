"""Scheduled decision capture (api/quant/paper_schedule.py) with an injected clock, a stub strategy run and stub market
data. These are clock-driven fixtures for the mechanism, not prospective history."""
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

CODE = 'UNIVERSE = ["SPY", "TLT"]\n\n\ndef strategy(data):\n    return data.close * 0 + 0.5\n'
UTC = timezone.utc


@pytest.fixture()
def env(tmp_path, monkeypatch):
    from api.quant import paper_schedule as P, store
    db = tmp_path / "app.db"

    def conn():
        c = sqlite3.connect(db, timeout=10)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(store, "_conn", conn)
    monkeypatch.setattr(store, "_ready", False)
    d = store.deploy("quant", "TEST FIXTURE schedule", {"kind": "code", "name": "T", "code": CODE}, "2026-11-02", 100_000.0,
                     None, {"currency": "USD"}, "macro", engine_version="fixture")
    c = conn()
    c.execute("UPDATE quant_deployments SET created_at='2026-11-02T20:00:00+00:00' WHERE id=?", (d["id"],))
    c.commit()
    P.set_capture(d["id"], "quant", enabled=True)
    return P, store, store.get_deployment(d["id"])


def stub(last, weights=None, delay=0.0):
    def compute(dep):
        if delay:
            time.sleep(delay)
        return {"daily_dates": ["2026-11-02", last], "positions": [{"symbol": k, "target_weight": v} for k, v in
                                                                    (weights or {"SPY": 0.6, "TLT": 0.4}).items()],
                "currency": "USD", "engine_version": "fixture"}
    return compute


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=UTC)


def test_records_one_decision_per_window_with_context(env):
    P, store, dep = env
    now = at("2026-11-03T22:00:00")                        # US close 21:00 UTC (EST) + 45 min data delay has passed
    r = P.tick(now=now, compute=stub("2026-11-03"), clock=lambda: now, update_ledgers=False)
    assert r[0]["action"] == "decided" and r[0]["inputs_asof"] == "2026-11-03"
    dec = store.decisions(dep["id"])["2026-11-03"]
    ctx = dec["context"]
    assert dec["recorded_at"].startswith("2026-11-03T22:00") and ctx["calendar_group"] == "US"
    assert ctx["execution"]["convention"] == "next_open" and ctx["execution"]["session_estimate"] == "2026-11-04"
    assert ctx["execution"]["cutoff"].startswith("2026-11-04T14:25") and ctx["data_last"] == "2026-11-03"
    assert ctx["spec_hash"] == dep["spec_hash"] and ctx["account_currency"] == "USD" and "cost_bps" in ctx["costs"]
    again = P.tick(now=now + timedelta(minutes=5), compute=stub("2026-11-03", {"SPY": 1.0}), update_ledgers=False)
    assert again[0]["action"] == "already decided" and store.decisions(dep["id"])["2026-11-03"]["weights"] == {"SPY": 0.6, "TLT": 0.4}


def test_overlapping_workers_record_once(env):
    P, store, dep = env
    now = at("2026-11-03T22:00:00")
    out = []
    ts = [threading.Thread(target=lambda w=w: out.append(P.tick(now=now, compute=stub("2026-11-03", delay=0.3), worker=w,
                                                                clock=lambda: now, update_ledgers=False)))
          for w in ("worker-A", "worker-B")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    actions = sorted(o[0]["action"] for o in out)
    assert actions in (["decided", "owned elsewhere or retries exhausted"], ["already decided", "decided"])
    c = store._conn()
    assert c.execute("SELECT COUNT(*) FROM paper_capture_runs").fetchone()[0] == 1
    assert len(store.decisions(dep["id"])) == 1


def test_data_not_ready_retries_then_misses_at_the_cutoff(env):
    P, store, dep = env
    t1 = at("2026-11-03T22:00:00")
    assert P.tick(now=t1, compute=stub("2026-11-02"), clock=lambda: t1, update_ledgers=False)[0]["action"] == "failed"
    st = P.status(dep["id"], t1)
    assert st["last_failure"]["error"].startswith("the data ends 2026-11-02")
    late = at("2026-11-04T14:26:00")                       # past the 14:25 cutoff before the 14:30 open
    assert P.tick(now=late, compute=stub("2026-11-03"), clock=lambda: late, update_ledgers=False)[0]["action"] == "missed"
    assert "2026-11-03" not in store.decisions(dep["id"]) and P.status(dep["id"], late)["missed"] == 1


def test_restart_catch_up_never_decides_past_windows(env):
    P, store, dep = env
    # the server was down from Tuesday to Friday evening: only Friday's window is decided
    now = at("2026-11-06T22:30:00")
    r = P.tick(now=now, compute=stub("2026-11-06"), clock=lambda: now, update_ledgers=False)
    assert r[0]["inputs_asof"] == "2026-11-06" and set(store.decisions(dep["id"])) == {"2026-11-06"}
    assert store.decisions(dep["id"])["2026-11-06"]["context"]["execution"]["session_estimate"] == "2026-11-09"   # Monday


def test_computation_past_the_cutoff_is_missed_not_recorded(env):
    P, store, dep = env
    start, finish = at("2026-11-04T14:20:00"), at("2026-11-04T14:27:00")
    window_now = at("2026-11-04T14:20:00")
    r = P.tick(now=window_now, compute=stub("2026-11-03"), clock=lambda: finish, update_ledgers=False)
    assert r[0]["action"] == "missed" and store.decisions(dep["id"]) == {}
    assert start < finish


def test_pause_and_unsupported_calendar(env):
    P, store, dep = env
    P.set_capture(dep["id"], "quant", paused=True)
    now = at("2026-11-03T22:00:00")
    assert P.tick(now=now, compute=stub("2026-11-03"), update_ledgers=False)[0]["action"] == "paused"
    P.set_capture(dep["id"], "quant", paused=False)
    mixed = store.deploy("quant", "mixed", {"kind": "code", "name": "M", "code": CODE.replace('"TLT"', '"VOD.L"')}, "2026-11-02",
                         1e5, None, {}, "macro")
    with pytest.raises(ValueError, match="mixed calendars"):
        P.set_capture(mixed["id"], "quant", enabled=True)


def test_ledger_built_from_scheduled_decisions(env):
    P, store, dep = env
    now = at("2026-11-03T22:00:00")
    P.tick(now=now, compute=stub("2026-11-03", {"SPY": 1.0}), clock=lambda: now, update_ledgers=False)
    sessions = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]
    prices = {"SPY": {"2026-11-02": (99, 100), "2026-11-03": (100, 101), "2026-11-04": (102, 104), "2026-11-05": (104, 103)}}
    market = lambda syms, start, ccy: (prices, {}, {"SPY": {"currency": "USD", "unit_divisor": 1.0}}, sessions)   # noqa: E731
    led = P.build_ledger(dep, market)
    r = {x["session"]: x for x in led["rows"]}
    assert r["2026-11-03"]["execution"] is None and r["2026-11-03"]["ret"] == pytest.approx(0.0)       # cash before the decision
    ex = r["2026-11-04"]
    bps = store.decisions(dep["id"])["2026-11-03"]["context"]["costs"]["cost_bps"]
    units = 100_000 / 102
    cash = -100_000 * bps / 1e4
    assert ex["decision"]["eligible"] and ex["execution"]["fills"][0]["units"] == pytest.approx(units)
    assert ex["nav"] == pytest.approx(cash + units * 104)
    assert P.ledger_update(dep, market) == {"stored": 2, "corrections": 0}                               # 11-05 provisional
