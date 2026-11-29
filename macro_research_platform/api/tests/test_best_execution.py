"""Best-execution review (api/best_execution.py): a finished quarter's executions grouped by venue and order type,
outliers explained, compliance (not the preparer) signs and the review is frozen."""
from datetime import date

import pytest

from api import best_execution as bx
from api.tests.test_oms_http import env  # noqa: F401


def lc(oid, ts, slip, fees=None, venue="ibkr", otype="limit", req=100, filled=100, source="broker", decision=None):
    return {"order_id": oid, "symbol": "ISF.L", "side": "BUY", "quantity": req,
            "fill": {"ts": ts, "quantity": filled, "source": source},
            "execution_review": {"adapter": venue, "execution_mode": source, "order_type": otype, "requested_qty": req,
                                 "filled_qty": filled, "slippage_vs_arrival_bps": slip, "slippage_vs_decision_bps": decision,
                                 "fees_broker_bps": fees, "fees_modelled_bps": None, "delay_seconds": 2.0}}


ROWS = [lc(1, "2026-10-02T10:00:00", 4.0, 3.0), lc(2, "2026-11-05T10:00:00", 8.0, 2.0, req=100, filled=50),
        lc(3, "2026-12-01T10:00:00", 75.0, 5.0, venue="local", otype="market", source="simulated"),
        lc(4, "2026-12-15T10:00:00", 1.0, 40.0, venue="local", otype="market", source="simulated"),
        lc(5, "2027-01-03T10:00:00", 500.0), {"order_id": 6, "symbol": "X", "side": "BUY", "quantity": 1, "fill": None}]


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    bx._ready.clear()
    yield p
    bx._ready.clear()


def test_periods():
    assert bx.period_bounds("2026-Q4") == (date(2026, 10, 1), date(2027, 1, 1))
    assert bx.period_bounds("2026-Q1") == (date(2026, 1, 1), date(2026, 4, 1))
    assert bx.period_of(date(2026, 11, 29)) == "2026-Q4"
    with pytest.raises(ValueError):
        bx.period_bounds("2026-Q5")


def test_quarter_summary_and_outliers():
    rows = bx.order_rows(ROWS, "2026-Q4")
    assert [r["order_id"] for r in rows] == [1, 2, 3, 4]                       # Q1 2027 and unfilled orders left out
    s = bx.summarise(rows)
    assert s["overall"]["orders"] == 4 and s["overall"]["median_slippage_arrival_bps"] == pytest.approx(6.0)
    ib = next(g for g in s["by_venue"] if g["venue"] == "ibkr")
    assert ib["orders"] == 2 and ib["mean_slippage_arrival_bps"] == 6.0 and ib["fill_rate"] == 0.75
    assert {o["order_id"] for o in s["outliers"]} == {3, 4}                    # 75 bps slippage; 40 bps fees
    assert "slippage 75 bps" in s["outliers"][0]["reasons"][0] and s["simulated_share"] == 0.5


def test_prepare_explain_sign(fund_db):
    with pytest.raises(ValueError, match="hasn't ended"):
        bx.prepare("2026-Q4", "pm1", today=date(2026, 12, 31), rows=ROWS)
    r = bx.prepare("2026-Q4", "pm1", today=date(2027, 1, 10), rows=ROWS)
    assert r["status"] == "draft" and r["unexplained"] == [3, 4]
    with pytest.raises(ValueError, match="explain every outlier"):
        bx.sign("2026-Q4", "cco", "fine")
    with pytest.raises(ValueError, match="isn't an outlier"):
        bx.explain("2026-Q4", 1, "x", "pm1")
    bx.explain("2026-Q4", 3, "Simulator fill on a gap open after results", "pm1")
    r = bx.prepare("2026-Q4", "pm1", today=date(2027, 1, 10), rows=ROWS)       # refresh keeps explanations
    assert r["unexplained"] == [4]
    bx.explain("2026-Q4", 4, "Minimum ticket charge on a small order", "pm1")
    with pytest.raises(PermissionError):
        bx.sign("2026-Q4", "pm1", "ok")
    with pytest.raises(ValueError, match="conclusion"):
        bx.sign("2026-Q4", "cco", " ")
    s = bx.sign("2026-Q4", "cco", "Execution consistent with the policy; paper fills only.")
    assert s["status"] == "signed" and s["signed_by"] == "cco"
    for fn in (lambda: bx.prepare("2026-Q4", "pm1", today=date(2027, 1, 10), rows=ROWS),
               lambda: bx.explain("2026-Q4", 3, "y", "pm1"), lambda: bx.sign("2026-Q4", "cco", "again")):
        with pytest.raises(ValueError, match="already signed"):
            fn()
    assert bx.overview(date(2027, 2, 1))["due"] is None
    assert bx.overview(date(2027, 4, 2))["due"] == "2027-Q1"


def test_routes(env, monkeypatch):                                              # noqa: F811
    c, _ = env
    bx._ready.clear()
    monkeypatch.setattr(bx, "_load_rows", lambda: ROWS)
    assert c["analyst"].post("/api/v1/best-execution/2026-Q3/prepare").status_code == 403
    r = c["pm"].post("/api/v1/best-execution/2026-Q3/prepare")
    assert r.status_code == 200 and r.json()["data"]["orders"] == 0
    assert c["pm"].post("/api/v1/best-execution/2026-Q3/sign", json={"conclusion": "x"}).status_code == 403
    assert c["risk"].post("/api/v1/best-execution/2026-Q3/sign", json={"conclusion": "No executions in the quarter."}).json()["status"] == "signed"
    assert c["analyst"].get("/api/v1/best-execution").json()["reviews"][0]["period"] == "2026-Q3"
    assert c["pm"].post("/api/v1/best-execution/2026-Q9/prepare").status_code == 422
