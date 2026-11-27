"""Post-mortems (api/post_mortems.py): only for closed pitches, facts frozen on the first save, the verdict held to the
measured result, error and lesson required, the template from the pitch, four-eyes sign-off and sending back, locked
once submitted, the due list and the lessons library, and the routes over HTTP."""
from __future__ import annotations

from datetime import date

import pytest

from api import post_mortems as pm
from api.tests.test_oms_http import env  # noqa: F401 — signed-in clients for pm, risk and analyst

BODY = {"thesis": "Margins recover as input costs fall back.", "horizon_years": 1,
        "scenarios": {"bear": {"value": 80, "probability": 0.2}, "base": {"value": 120, "probability": 0.5},
                      "bull": {"value": 150, "probability": 0.3}},
        "catalysts": [{"event": "Q3 results", "expected_date": "2026-10-20", "date_confidence": "scheduled"}],
        "kill_criteria": [{"type": "price_below", "level": 70, "description": "below 70"}]}
WIN = {"measurable": True, "direction": "long", "return": 0.3, "benchmark_return": 0.05, "excess": 0.238, "signed_excess": 0.238,
       "hit": True, "days": 200, "outcome": "base", "brier": 0.38}
GOOD = {"verdict": "right_right", "thesis": "held", "errors": [], "lessons": ["Input-cost cycles turn faster than consensus models"],
        "catalysts": [{"event": "Q3 results", "status": "happened"}], "kills": [{"description": "below 70", "triggered": False}]}


@pytest.fixture()
def closed(tmp_path, monkeypatch):
    from api import funds, pitches
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    pm._ready.clear()
    p = pitches.create("XYZ", "XYZ long", "ana", BODY)
    pitches.transition(p["id"], "ana", "submitted")
    pitches.transition(p["id"], "boss", "approved", "", 100.0, None)
    yield pitches.transition(p["id"], "boss", "closed", "", 131.5)
    pm._ready.clear()


def test_template_and_facts(closed):
    t = pm.template(closed)
    assert t["catalysts"][0]["event"] == "Q3 results" and t["kills"][0]["description"] == "below 70"
    calls = [{"report_date": closed["decided_at"][:10], "view": "above", "outcome": "above", "call_right": True},
             {"report_date": "2020-01-01", "view": "below"}]
    f = pm.facts_from(WIN, closed, calls)
    assert f["signed_excess"] == 0.238 and f["closed_price"] == 131.5 and len(f["earnings_calls"]) == 1


def test_verdict_must_match_the_result():
    pm.check_verdict("wrong_right", {"hit": None})
    with pytest.raises(ValueError, match="can't be 'wrong'"):
        pm.check_verdict("wrong_right", WIN)
    with pytest.raises(ValueError, match="can't be 'right'"):
        pm.check_verdict("right_wrong", {**WIN, "hit": False, "signed_excess": -0.1})
    with pytest.raises(ValueError, match="verdict"):
        pm.check_verdict("meh", WIN)


def test_write_submit_send_back_sign_off(closed):
    from api import pitches
    facts = pm.facts_from(WIN, closed)
    with pytest.raises(PermissionError):
        pm.save(closed, "someone", "analyst", GOOD, facts)                    # not the pitch's analyst
    with pytest.raises(ValueError, match="lesson"):
        pm.save(closed, "ana", "analyst", {**GOOD, "lessons": [" "]}, facts)
    with pytest.raises(ValueError, match="kind of error"):
        pm.save(closed, "ana", "analyst", {**GOOD, "verdict": "right_wrong"}, facts)
    m = pm.save(closed, "ana", "analyst", GOOD, facts)
    assert m["status"] == "draft" and m["facts"]["signed_excess"] == 0.238 and m["catalysts"][0]["status"] == "happened"
    m = pm.save(closed, "ana", "analyst", {**GOOD, "verdict": "right_wrong", "errors": ["catalyst"]}, {"hit": False})
    assert m["facts"]["hit"] is True and m["errors"] == ["catalyst"]          # facts stay as first frozen
    assert pm.due([closed])[0]["post_mortem"]["status"] == "draft"
    pm.submit(m["id"], "ana", "analyst")
    with pytest.raises(PermissionError):
        pm.save(closed, "ana", "analyst", GOOD)                                # locked once submitted
    with pytest.raises(PermissionError):
        pm.review(m["id"], "ana", True)                                        # four-eyes
    with pytest.raises(ValueError, match="what to change"):
        pm.review(m["id"], "boss", False)
    back = pm.review(m["id"], "boss", False, "The catalyst slipped a quarter: say what that cost")
    assert back["status"] == "draft" and back["review_note"].startswith("The catalyst")
    pm.submit(m["id"], "ana", "analyst")
    done = pm.review(m["id"], "boss", True, "Good")
    assert done["status"] == "signed_off" and done["reviewer"] == "boss"
    assert pm.due([closed]) == []
    lib = pm.library()
    assert lib["post_mortems"] == 1 and lib["verdicts"]["right_wrong"] == 1 and lib["errors"] == {"catalyst": 1}
    assert lib["luck_share"] == 1.0 and lib["lessons"][0]["symbol"] == "XYZ"
    p2 = pitches.create("ABC", "ABC long", "ana", BODY)
    with pytest.raises(ValueError, match="closed"):
        pm.save(pitches.get(p2["id"]), "ana", "analyst", GOOD, facts)
    assert pm.due([{**closed, "id": 999, "closed_at": date.today().isoformat()}])[0]["days_since_close"] == 0


def test_routes(env, monkeypatch):                                          # noqa: F811
    from api import pitch_scorecard, pitches
    pm._ready.clear()
    c, _ = env
    monkeypatch.setattr(pitch_scorecard, "score_one", lambda p, today=None: dict(WIN))
    p = pitches.create("XYZ", "XYZ long", "analyst", BODY)
    pitches.transition(p["id"], "analyst", "submitted")
    pitches.transition(p["id"], "pm", "approved", "", 100.0, None)
    assert c["analyst"].get(f"/api/v1/post-mortems/pitch/{p['id']}").status_code == 409            # not closed yet
    pitches.transition(p["id"], "pm", "closed", "", 131.5)
    g = c["analyst"].get(f"/api/v1/post-mortems/pitch/{p['id']}").json()
    assert g["post_mortem"] is None and g["facts"]["hit"] is True and g["template"]["catalysts"][0]["event"] == "Q3 results"
    assert c["analyst"].get("/api/v1/post-mortems").json()["due"][0]["pitch_id"] == p["id"]
    bad = c["analyst"].post(f"/api/v1/post-mortems/pitch/{p['id']}", json={**GOOD, "verdict": "wrong_wrong", "errors": ["thesis"]})
    assert bad.status_code == 400 and "can't be 'wrong'" in bad.text
    r = c["analyst"].post(f"/api/v1/post-mortems/pitch/{p['id']}", json=GOOD)
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    assert c["analyst"].post(f"/api/v1/post-mortems/{mid}/submit").status_code == 200
    assert c["analyst"].post(f"/api/v1/post-mortems/{mid}/review", json={"approve": True}).status_code == 403   # PM's job
    assert c["pm"].post(f"/api/v1/post-mortems/{mid}/review", json={"approve": True, "note": "ok"}).json()["status"] == "signed_off"
    o = c["risk"].get("/api/v1/post-mortems").json()
    assert o["due"] == [] and o["library"]["lessons"][0]["lesson"].startswith("Input-cost")
    from fastapi.testclient import TestClient
    from api.main import app
    assert TestClient(app).get("/api/v1/post-mortems").status_code == 401
