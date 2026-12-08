"""Satellite vessel presence (GFW): a refused refresh says why and the layer reports its age."""
from datetime import date

from api.marketdata import tracking as T


def test_presence_age_and_stale_threshold():
    assert T.presence_age_days("2026-10-30", today=date(2026, 11, 30)) == 31
    assert T.presence_age_days(None) is None and T.presence_age_days("not a day") is None
    assert T.PRESENCE_STALE_DAYS == 7


def test_refused_refresh_keeps_the_snapshot_and_reports_the_providers_reason(monkeypatch):
    class Resp:
        ok, status_code = False, 404
        def json(self):
            return {"messages": [{"title": "Not Found", "detail": "This feature is temporarily unavailable"}]}
    import requests
    monkeypatch.setenv("GFW_API_TOKEN", "test-token")
    monkeypatch.setattr(requests, "post", lambda *a, **k: Resp())
    monkeypatch.setitem(T._presence, "day", "2026-10-30")
    monkeypatch.setitem(T._presence, "status", "ready (from disk)")
    T._presence_build()
    assert T._presence["status"] == "refresh failed — This feature is temporarily unavailable"
    assert T._presence["day"] == "2026-10-30"                     # the snapshot is kept, still dated
