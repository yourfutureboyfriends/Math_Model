"""Decision-based paper accounting and exchange-calendar eligibility. Expected numbers are computed by hand in each
test (plain arithmetic), not by the module under test. All decisions here are synthetic fixtures."""
import sqlite3
from datetime import date, datetime, timezone

import pytest

from api.quant import calendars as cal, paper_ledger as L

DEP = {"id": 1, "capital": 100_000.0, "deployed_at": "2026-11-02", "created_at": "2026-11-02T20:00:00+00:00", "spec_hash": "S1"}
INST = {"AAA": {"currency": "USD", "unit_divisor": 1.0}, "BBB": {"currency": "EUR", "unit_divisor": 1.0}}
SESSIONS = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]


def ctx(asof, conv="next_open", bps=10.0):
    return {"calendar_group": "US", "execution": {"convention": conv}, "data_last": asof, "costs": {"cost_bps": bps},
            "instruments": INST, "account_currency": "USD"}


def dec(i, asof, at, w, **k):
    return {"id": i, "inputs_asof": asof, "recorded_at": at, "spec_hash": k.get("spec", "S1"), "weights": w,
            "weights_hash": f"h{i}", "context": ctx(asof, k.get("conv", "next_open"), k.get("bps", 10.0))}


PRICES = {"AAA": {"2026-11-02": (99, 100), "2026-11-03": (100, 102), "2026-11-04": (101, 101), "2026-11-05": (100, 103),
                  "2026-11-06": (104, 105)},
          "BBB": {"2026-11-02": (50, 50), "2026-11-03": (50, 51), "2026-11-04": (51, 51), "2026-11-05": (52, 52),
                  "2026-11-06": (52, 53)}}
FXR = {"EUR": {"2026-11-03": 1.10, "2026-11-04": 1.12, "2026-11-05": 1.12, "2026-11-06": 1.12}}


def run(decisions, prices=PRICES, fx=FXR, final="2026-11-06"):
    return L.compute(DEP, decisions, prices, fx, INST, "USD", SESSIONS, final)


def test_calendar_instants_follow_daylight_saving_and_time_zones():
    assert cal.close_utc("US", date(2026, 10, 30)).hour == 20          # EDT
    assert cal.close_utc("US", date(2026, 11, 2)).hour == 21           # EST after 1 Nov 2026
    assert cal.open_utc("LSE", date(2026, 10, 23)).hour == 7           # BST
    assert cal.open_utc("LSE", date(2026, 10, 26)).hour == 8           # GMT after 25 Oct 2026
    assert cal.open_utc("TSE", date(2026, 11, 2)) == datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
    assert cal.close_utc("CRYPTO", date(2026, 11, 2)) == datetime(2026, 11, 3, tzinfo=timezone.utc)
    assert cal.group_for(["SPY", "TLT"]) == "US"
    with pytest.raises(cal.CalendarError):
        cal.group_for(["SPY", "VOD.L"])                                # mixed calendars fail explicitly
    with pytest.raises(cal.CalendarError):
        cal.group_of("EURUSD=X")


def test_accounting_rebalance_costs_fx_and_unchanged_positions():
    d1 = dec(1, "2026-11-02", "2026-11-02T22:00:00+00:00", {"AAA": 0.5, "BBB": 0.5})
    d2 = dec(2, "2026-11-04", "2026-11-04T22:00:00+00:00", {"AAA": 1.0, "BBB": 0.0})
    out = run([d1, d2])
    r = {x["session"]: x for x in out["rows"]}
    # 11-03: execute d1 at the open; BBB = 50 EUR × 1.10
    a_u, b_u = 50_000 / 100, 50_000 / 55
    cost1 = 100_000 * 10 / 1e4
    cash = 100_000 - 100_000 - cost1
    nav3 = cash + a_u * 102 + b_u * 51 * 1.10
    assert r["2026-11-03"]["execution"]["cost_total"] == pytest.approx(cost1)
    assert r["2026-11-03"]["nav"] == pytest.approx(nav3) and r["2026-11-03"]["ret"] == pytest.approx(nav3 / 100_000 - 1)
    assert r["2026-11-03"]["execution"]["simulated"] is True
    # 11-04: no decision → holdings unchanged, FX moves the EUR position
    nav4 = cash + a_u * 101 + b_u * 51 * 1.12
    assert r["2026-11-04"]["execution"] is None and r["2026-11-04"]["holdings"] == pytest.approx({"AAA": a_u, "BBB": b_u})
    assert r["2026-11-04"]["ret"] == pytest.approx(nav4 / nav3 - 1)
    # 11-05: d2 sells BBB, buys AAA at the open
    nav_ex = cash + a_u * 100 + b_u * 52 * 1.12
    a2 = nav_ex / 100
    traded = abs(a2 - a_u) * 100 + b_u * 52 * 1.12
    cash5 = cash - ((a2 - a_u) * 100 - b_u * 52 * 1.12) - traded * 10 / 1e4
    nav5 = cash5 + a2 * 103
    assert r["2026-11-05"]["nav"] == pytest.approx(nav5) and "BBB" not in r["2026-11-05"]["holdings"]
    assert r["2026-11-06"]["ret"] == pytest.approx((cash5 + a2 * 105) / nav5 - 1)


def test_missing_prices_and_fx_make_the_session_pending_not_zero():
    d1 = dec(1, "2026-11-02", "2026-11-02T22:00:00+00:00", {"AAA": 0.5, "BBB": 0.5})
    p = {k: dict(v) for k, v in PRICES.items()}
    p["AAA"]["2026-11-04"] = (101, None)
    out = run([d1], prices=p)
    assert out["status"] == "pending" and "AAA close" in out["pending_reason"]
    assert [x["session"] for x in out["rows"]] == ["2026-11-03", "2026-11-04"]          # nothing after it is computed
    assert out["rows"][-1].get("ret") is None
    fx = {"EUR": {"2026-11-04": 1.12}}                                                    # no FX on the execution day
    out = run([d1], fx=fx)
    assert out["status"] == "pending" and "FX EUR" in out["pending_reason"] and out["rows"][0].get("execution") is None


@pytest.mark.parametrize("at,spec,why", [
    ("2026-11-02T20:30:00+00:00", "S1", "before the inputs session closed"),     # US close is 21:00 UTC in November
    ("2026-11-03T14:28:00+00:00", "S1", "before the assumed execution"),         # inside the 5-minute margin of 14:30
    ("2026-11-03T15:00:00+00:00", "S1", "before the assumed execution"),         # after the open
    ("2026-11-02T22:00:00+00:00", "S2", "different specification"),
    ("2026-11-02T19:00:00+00:00", "S1", "before the deployment was frozen"),
])
def test_ineligible_decisions_are_not_executed(at, spec, why):
    out = run([dec(1, "2026-11-02", at, {"AAA": 1.0}, spec=spec)])
    first = out["rows"][0]
    assert first["decision"]["eligible"] is False and why in first["decision"]["reason"]
    assert first["execution"] is None and first["holdings"] == {} and first["ret"] == pytest.approx(0.0)   # cash only


def test_next_close_convention_and_data_provenance():
    d = dec(1, "2026-11-02", "2026-11-03T15:00:00+00:00", {"AAA": 1.0}, conv="next_close")   # after the open, before the close
    out = run([d])
    r = out["rows"][0]
    assert r["decision"]["eligible"] and r["execution"]["fills"][0]["price_account"] == 102
    assert r["ret"] == pytest.approx(-(100_000 * 10 / 1e4) / 100_000)                       # bought at the close: only the cost
    stale = dec(1, "2026-11-02", "2026-11-02T22:00:00+00:00", {"AAA": 1.0})
    stale["context"]["data_last"] = "2026-10-30"                                             # the run's data stopped earlier
    assert run([stale])["rows"][0]["decision"]["eligible"] is False


def test_final_rows_are_stored_once_and_revisions_become_corrections(tmp_path, monkeypatch):
    from api.quant import store
    db = tmp_path / "a.db"

    def conn():
        c = sqlite3.connect(db)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(store, "_conn", conn)
    monkeypatch.setattr(store, "_ready", False)
    d1 = dec(1, "2026-11-02", "2026-11-02T22:00:00+00:00", {"AAA": 1.0})
    first = run([d1], final="2026-11-04")
    assert L.persist(1, first) == {"stored": 2, "corrections": 0}             # 11-03 and 11-04 final; later provisional
    p = {k: dict(v) for k, v in PRICES.items()}
    p["AAA"]["2026-11-03"] = (100, 110)                                         # a vendor revision of a stored close
    again = run([d1], prices=p, final="2026-11-04")
    assert L.persist(1, again)["corrections"] == 2                            # 11-03 and 11-04 (its base) both differ
    shown = L.view(1, again)
    assert shown["rows"][0]["stored"] and shown["rows"][0]["nav"] == pytest.approx(first["rows"][0]["nav"])
    assert shown["summary"]["corrections"] == 2 and "simulated fills" in shown["basis"]
