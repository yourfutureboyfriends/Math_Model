"""Earnings previews (api/earnings_preview.py): the bar from the consensus tables, the track record and reactions, the
options-vs-history ratio, the fund's call frozen at the save and locked from the report date, scoring against the
frozen consensus, the record by author, and the routes over HTTP."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from api import earnings_preview as ep
from api.tests.test_oms_http import env  # noqa: F401 — signed-in clients for pm, risk and analyst

TODAY = date.today()
NEXT = (TODAY + timedelta(days=20)).isoformat()


def _iso(days: int) -> str:
    return (TODAY + timedelta(days=days)).isoformat()


ESTIMATES = {
    "eps": [{"period": "0q", "avg": 2.0, "low": 1.9, "high": 2.2, "yearAgoEps": 1.6, "numberOfAnalysts": 20.0, "growth": 0.25,
             "currency": "USD"}],
    "revenue": [{"period": "0q", "avg": 1e10, "low": 9.6e9, "high": 1.04e10, "numberOfAnalysts": 22.0, "growth": 0.1}],
    "eps_trend": [{"period": "0q", "current": 2.0, "7daysAgo": 1.99, "30daysAgo": 1.95, "60daysAgo": 1.94, "90daysAgo": 1.9}],
    "eps_revisions": [{"period": "0q", "upLast30days": 12.0, "downLast30days": 2.0}],
}
# eight quarters, each beaten; report dates 91 days apart going back
HISTORY = [{"date": _iso(-70 - 91 * i), "eps_estimate": 1.5, "eps_reported": 1.6, "surprise_pct": 6.0} for i in range(8)]


def _prices():
    """Daily closes: flat at 100, except each report date is followed by a 5% fall (it 'sold the news')."""
    rows, px = [], 100.0
    for k in range(-800, 1):
        d = _iso(k)
        if any(_iso(-70 - 91 * i + 1) == d for i in range(8)):
            px *= 0.95
        rows.append({"date": d, "close": px})
    return rows


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    ep._ready.clear()
    yield path
    ep._ready.clear()


def test_the_bar_track_record_and_options():
    c = ep.consensus(ESTIMATES)
    assert c["eps"] == 2.0 and c["eps_analysts"] == 20 and c["eps_dispersion"] == 0.15
    assert c["drift_30d"] == round(2.0 / 1.95 - 1, 4) and c["revisions_up_30d"] == 12
    t = ep.track_record(HISTORY, ep._closes(_prices()))
    assert t["beat_rate"] == 1.0 and t["beat_streak"] == 8 and t["avg_surprise_pct"] == 6.0
    assert t["quarters"][0]["reaction"] == -0.05 and t["avg_abs_reaction"] == 0.05
    assert t["fell_on_beat"] == 8
    b = ep.bar_level(c, t)
    assert b["level"] == "high" and any("raised" in w for w in b["why"]) and any("fell after 8" in w for w in b["why"])
    o = ep.options_vs_history({"move": 0.075, "basis": "event only", "expiries": [_iso(10), _iso(17)]}, t)
    assert o["ratio"] == 1.5 and o["expiry_gap_days"] == 7 and o["rough"] is None
    assert "35 days apart" in ep.options_vs_history({"move": 0.1, "expiries": [_iso(10), _iso(45)]}, t)["rough"]
    low = ep.bar_level(ep.consensus({"eps_trend": [{"period": "0q", "current": 1.8, "30daysAgo": 2.0}]}),
                       {"beat_rate": 0.25, "sample": 8, "beat_streak": 0})
    assert low["level"] == "low"


def test_build_joins_the_fund():
    earn = {"upcoming": [{"date": NEXT, "eps_estimate": 2.0}], "history": HISTORY, "estimates": ESTIMATES, "source": "Yahoo"}
    pitch = {"id": 3, "status": "approved", "title": "Long", "current": {"thesis": "Cloud share gains", "catalysts": [{"event": "Q4"}]}}
    out = ep.build("ACME", earn, _prices(), {"move": 0.06, "basis": "event only"}, {"quantity": 100, "market_value": 50_000.0},
                   pitch, restricted=True)
    assert out["report_date"] == NEXT and out["days_to_report"] == 20
    assert out["position"]["at_stake"] == pytest.approx(3000.0) and out["pitch"]["thesis"] == "Cloud share gains"
    assert out["restricted"] is True and out["options"]["ratio"] == 1.2
    assert ep.build("ACME", {"history": [], "estimates": {}}, [], {})["report_date"] is None


def test_call_frozen_locked_and_scored(fund_db):
    cons = ep.consensus(ESTIMATES)
    with pytest.raises(ValueError, match="EPS number"):
        ep.save("ACME", NEXT, "ana", "above", "hold", cons)
    p = ep.save("acme", NEXT, "ana", "above", "hold", cons, our_eps=2.15, watch=["cloud growth", " "], plan_note="add on a dip")
    assert p["symbol"] == "ACME" and p["watch"] == ["cloud growth"] and p["consensus"]["eps"] == 2.0 and not p["locked"]
    p2 = ep.save("ACME", NEXT, "pm1", "inline", "trim", {**cons, "eps": 2.05})
    assert p2["id"] == p["id"] and p2["author"] == "pm1" and p2["consensus"]["eps"] == 2.05     # one call per report
    with pytest.raises(PermissionError):
        ep.save("ACME", TODAY.isoformat(), "ana", "inline", "hold", cons)
    # the report day comes: the call is locked and can be scored against the consensus frozen at the save
    report = _iso(-1)
    old = ep.save("ACME", report, "ana", "above", "add", cons, our_eps=2.1, today=TODAY - timedelta(days=10))
    assert ep.get(old["id"])["locked"]
    with pytest.raises(PermissionError):
        ep.save("ACME", report, "ana", "below", "exit", cons, our_eps=1.8)
    with pytest.raises(LookupError, match="no reported EPS"):
        ep.score(old["id"], HISTORY, [])
    hist = [{"date": _iso(-1), "eps_estimate": 2.0, "eps_reported": 2.2, "surprise_pct": 10.0}] + HISTORY
    prices = [{"date": _iso(-3), "close": 100.0}, {"date": _iso(-2), "close": 100.0}, {"date": _iso(0), "close": 108.0}]
    s = ep.score(old["id"], hist, prices, "beat on cloud")
    assert s["outcome"] == "above" and s["surprise_pct"] == 10.0 and s["call_right"] is True and s["reaction"] == 0.08
    assert ep.listing(due_only=True) == []
    r = ep.record()
    assert r == {"calls": 1, "right": 1, "hit_rate": 1.0, "by_author": [{"author": "ana", "calls": 1, "right": 1, "hit_rate": 1.0}]}
    assert ep.outcome_of(2.03, 2.0)["outcome"] == "inline" and ep.outcome_of(-0.5, -0.4)["outcome"] == "below"


def test_routes(env, monkeypatch):                                          # noqa: F811
    from api import pitches
    from api.marketdata import security
    from api import holdings_calendar
    ep._ready.clear()
    c, _ = env
    earn = {"symbol": "ACME", "upcoming": [{"date": NEXT, "eps_estimate": 2.0}], "history": HISTORY, "estimates": ESTIMATES,
            "source": "Yahoo", "retrieved_at": "2026-11-27T00:00:00+00:00"}
    monkeypatch.setattr(security, "earnings", lambda s: earn)
    monkeypatch.setattr(security, "history", lambda s, p, i: {"rows": _prices()})
    monkeypatch.setattr(holdings_calendar, "earnings_move", lambda s, d: {"move": 0.06, "basis": "event only"})
    monkeypatch.setattr(pitches, "latest_for", lambda s: None)
    assert c["analyst"].get("/api/v1/earnings-preview/ACM E").status_code == 400
    out = c["analyst"].get("/api/v1/earnings-preview/acme").json()
    assert out["symbol"] == "ACME" and out["bar"]["level"] == "high" and out["position"] is None and out["previews"] == []
    r = c["analyst"].post("/api/v1/earnings-preview", json={"symbol": "ACME", "report_date": NEXT, "view": "above",
                                                           "plan": "no_position", "our_eps": 2.1, "watch": ["margins"]})
    assert r.status_code == 200, r.text
    assert r.json()["consensus"]["eps"] == 2.0 and r.json()["consensus"]["as_of"] == earn["retrieved_at"]
    assert c["analyst"].get("/api/v1/earnings-preview/ACME").json()["previews"][0]["view"] == "above"
    bad = c["analyst"].post("/api/v1/earnings-preview", json={"symbol": "ACME", "report_date": TODAY.isoformat(),
                                                             "view": "inline", "plan": "hold"})
    assert bad.status_code == 409
    assert c["analyst"].post(f"/api/v1/earnings-preview/{r.json()['id']}/score", json={}).status_code == 409   # not reported yet
    calls = c["pm"].get("/api/v1/earnings-preview/calls").json()
    assert len(calls["previews"]) == 1 and calls["record"]["calls"] == 0
    from fastapi.testclient import TestClient
    from api.main import app
    assert TestClient(app).get("/api/v1/earnings-preview/calls").status_code == 401
