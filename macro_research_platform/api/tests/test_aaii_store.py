"""AAII sentiment held on the platform (api/aaii_store.py): weeks typed in from aaii.com's public page, or saved from a
download that worked; the summary the dashboard shows when the download is blocked; the entry route."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from api import aaii_store as st


@pytest.fixture()
def app_db(tmp_path, monkeypatch):
    from api.core import app_db as adb
    monkeypatch.setattr(adb, "app_db_path", lambda: str(tmp_path / "app.db"))
    st._ready.clear()
    yield
    st._ready.clear()


def test_checks_and_paste():
    assert st.check({"date": "2026-11-26", "bullish": "38.2", "neutral": 30.1, "bearish": 31.7})["bearish"] == 31.7
    with pytest.raises(ValueError, match="add up to"):
        st.check({"date": "2026-11-26", "bullish": 50, "neutral": 30, "bearish": 31.7})
    with pytest.raises(ValueError, match="percent, not a fraction|add up"):
        st.check({"date": "2026-11-26", "bullish": 0.38, "neutral": 0.30, "bearish": 0.32})
    with pytest.raises(ValueError, match="future"):
        st.check({"date": (date.today() + timedelta(days=3)).isoformat(), "bullish": 40, "neutral": 30, "bearish": 30})
    rows = st.parse_paste("Reported Date  Bullish  Neutral  Bearish\n11/26/2026 38.2% 30.1% 31.7%\n2026-11-19\t41.0\t28.5\t30.5\n")
    assert rows == [{"date": "2026-11-26", "bullish": 38.2, "neutral": 30.1, "bearish": 31.7},
                    {"date": "2026-11-19", "bullish": 41.0, "neutral": 28.5, "bearish": 30.5}]
    with pytest.raises(ValueError, match="no dated rows"):
        st.parse_paste("Bullish Neutral Bearish")


def test_store_summary_and_precedence(app_db):
    st.save([{"date": "2026-11-19", "bullish": 41.0, "neutral": 28.5, "bearish": 30.5}], "manual", "ana")
    st.save([{"date": "2026-11-19", "bullish": 10, "neutral": 10, "bearish": 80},           # a download never overwrites
             {"date": "2026-11-12", "bullish": 35, "neutral": 30, "bearish": 35}], "download")  # a hand-entered week
    w = {r["date"]: r for r in st.weeks()}
    assert w["2026-11-19"]["bullish"] == 41.0 and w["2026-11-19"]["entered_by"] == "ana" and w["2026-11-12"]["source"] == "download"
    s = st.summary(st.weeks(), "test")
    assert s["latest"]["date"] == "2026-11-19" and s["latest"]["spread"] == 10.5
    assert s["percentile_weeks"] == 2 and s["percentile_short"] and s["contrarian"] == "not enough history"
    assert s["manual_weeks"] == 1 and s["since"] == "2026-11-12"


def test_blocked_download_falls_back_to_held_weeks(app_db, monkeypatch):
    from api.marketdata import core, freedata
    from api.marketdata.core import Upstream
    monkeypatch.setattr(core, "_disk_load", lambda key: None)
    core._cache.pop("free:aaii", None)
    freedata._aaii_blocked_at[:] = [__import__("time").time()]                            # blocked a moment ago
    st.save([{"date": "2026-11-26", "bullish": 38.2, "neutral": 30.1, "bearish": 31.7}], "manual", "ana")
    out = freedata.aaii_sentiment()
    assert out["latest"]["spread"] == 6.5 and "entered by hand" in out["source"] and out["download_blocked"]
    freedata._aaii_blocked_at.clear()
    st._ready.clear()


def test_entry_route(app_db, monkeypatch):
    from api.tests.test_oms_http import env  # noqa: F401
    from fastapi.testclient import TestClient
    from api.core import accounts
    from api.main import app
    import api.core.auth as auth
    from api.core import app_db as adb
    from api import funds
    funds.update(funds.MAIN, members=["analyst"])
    path = adb.app_db_path()
    monkeypatch.setattr(auth, "get_db_path", lambda: path)
    accounts.invalidate_cache(); accounts.migrate()
    for u in ("analyst",):
        accounts.set_password(u, "Aaii-test-Pass-2026!x")
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('analyst'))}"
    bad = c.post("/api/v1/sentiment/aaii/weeks", json={"paste": "11/26/2026 50% 30% 31.7%"})
    assert bad.status_code == 400 and "add up" in bad.text
    r = c.post("/api/v1/sentiment/aaii/weeks", json={"paste": "11/26/2026 38.2% 30.1% 31.7%\n11/19/2026 41.0% 28.5% 30.5%"})
    assert r.status_code == 200 and r.json() == {"saved": 2, "weeks": 2}
    g = c.get("/api/v1/sentiment/aaii/weeks").json()
    assert g["weeks"][0]["date"] == "2026-11-26" and g["summary"]["latest"]["spread"] == 6.5
    assert TestClient(app).post("/api/v1/sentiment/aaii/weeks", json={"paste": "x"}).status_code == 401
    accounts.invalidate_cache()
