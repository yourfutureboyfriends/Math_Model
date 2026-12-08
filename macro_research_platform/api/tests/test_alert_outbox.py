"""Alert delivery outbox: atomic intent with the trigger, leases, bounded retries, restart recovery, scoping.
Uses a scratch database and a local stub sender; no real webhook or email is contacted."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "alerts.db")
    import api.core.app_db as app_db
    from api.marketdata import usertools
    monkeypatch.setattr(app_db, "app_db_path", lambda: path)
    monkeypatch.setattr(usertools, "_ready", False)
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "http://127.0.0.1:9/stub-never-called")
    monkeypatch.delenv("ALERT_SMTP_HOST", raising=False)
    monkeypatch.setenv("ALERT_EXTERNAL_OWNERS", "pm")
    usertools.init()

    def connect():
        c = sqlite3.connect(path); c.row_factory = sqlite3.Row
        return c
    return connect


T0 = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)


def _trigger(connect, owner="pm", alert_id=1, fail_after_enqueue=False):
    from api import alert_outbox
    c = connect()
    try:
        c.execute("INSERT INTO mkt_alerts(id,owner,symbol,kind,value,active) VALUES(?,?,?,?,?,1)", (alert_id, owner, "SPY", "above", 1))
        c.commit()
        c.execute("UPDATE mkt_alerts SET active=0, triggered_at=? WHERE id=?", (T0.isoformat(), alert_id))
        ids = alert_outbox.enqueue(c, alert_id, owner, "Alert: SPY above 1", now=T0)
        if fail_after_enqueue:
            raise RuntimeError("crash before commit")
        c.commit()
        return ids
    except RuntimeError:
        c.rollback()
        raise
    finally:
        c.close()


def test_intent_is_atomic_with_the_trigger(db):
    with pytest.raises(RuntimeError):
        _trigger(db, fail_after_enqueue=True)
    c = db()
    assert c.execute("SELECT triggered_at FROM mkt_alerts WHERE id=1").fetchone()[0] is None
    assert c.execute("SELECT count(*) FROM alert_deliveries").fetchone()[0] == 0


def test_success_is_recorded_with_a_stable_delivery_id(db):
    from api import alert_outbox
    ids = _trigger(db)
    sent = []
    out = alert_outbox.dispatch(db, sender=lambda ch, o, t, d: sent.append((ch, o, d)), now=T0)
    assert out["delivered"] == 1 and sent == [("webhook", "pm", ids[0])]
    row = db().execute("SELECT state, attempts, delivered_at FROM alert_deliveries").fetchone()
    assert row["state"] == "delivered" and row["attempts"] == 1 and row["delivered_at"]


def test_failures_back_off_then_exhaust_without_touching_the_alert(db):
    from api import alert_outbox

    def boom(*a):
        raise ConnectionError("stub down")
    _trigger(db)
    t = T0
    for k in range(alert_outbox.MAX_ATTEMPTS):
        assert alert_outbox.dispatch(db, sender=boom, now=t)["exhausted" if k == alert_outbox.MAX_ATTEMPTS - 1 else "retry"] == 1
        assert alert_outbox.dispatch(db, sender=boom, now=t) == {"delivered": 0, "retry": 0, "exhausted": 0}   # backoff respected
        t += timedelta(seconds=alert_outbox.BASE_BACKOFF_S * 2 ** k + 1)
    c = db()
    d = c.execute("SELECT state, attempts, last_error FROM alert_deliveries").fetchone()
    assert d["state"] == "exhausted" and d["attempts"] == alert_outbox.MAX_ATTEMPTS and "stub down" in d["last_error"]
    assert c.execute("SELECT triggered_at FROM mkt_alerts WHERE id=1").fetchone()[0]                 # the alert survives


def test_an_expired_lease_is_recovered_after_a_restart_but_a_live_lease_is_not_stolen(db):
    from api import alert_outbox
    _trigger(db)
    c = db()
    c.execute("UPDATE alert_deliveries SET state='attempting', lease_until=?, lease_token='crashed'",
              ((T0 + timedelta(seconds=60)).isoformat(timespec="seconds"),)); c.commit()
    sent = []
    assert alert_outbox.dispatch(db, sender=lambda *a: sent.append(a), now=T0)["delivered"] == 0            # still leased
    assert alert_outbox.dispatch(db, sender=lambda *a: sent.append(a), now=T0 + timedelta(seconds=61))["delivered"] == 1
    assert len(sent) == 1


def test_two_dispatchers_never_both_send_one_intent(db):
    from api import alert_outbox
    _trigger(db)
    c1, c2 = db(), db()
    a = alert_outbox._claim(c1, T0)
    b = alert_outbox._claim(c2, T0)
    assert a is not None and b is None


def test_owners_not_opted_in_stay_in_app_only(db):
    from api import alert_outbox
    assert _trigger(db, owner="analyst", alert_id=2) == []
    p = alert_outbox.permitted_channels("analyst")
    assert p["channels"] == [] and "ALERT_EXTERNAL_OWNERS" in p["reason"]


def test_the_checker_records_the_alert_and_its_intent_together(db, monkeypatch):
    from api import alert_outbox
    from api.marketdata import usertools
    c = db(); c.execute("INSERT INTO mkt_alerts(owner,symbol,kind,value,active) VALUES('pm','SPY','above',1,1)"); c.commit()
    monkeypatch.setattr(usertools, "quotes", lambda syms: [{"symbol": "SPY", "price": 500.0, "change_1d": 0.01}])
    calls = []
    monkeypatch.setattr(alert_outbox, "dispatch", lambda *a, **k: calls.append(1) or {})
    assert usertools.check_alerts()["triggered"] == 1
    c = db()
    assert c.execute("SELECT count(*) FROM alert_deliveries WHERE state='pending'").fetchone()[0] == 1 and calls == [1]
    assert usertools.alert_deliveries("pm")["deliveries"][0]["channel"] == "webhook"
