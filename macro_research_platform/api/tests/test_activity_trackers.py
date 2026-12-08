"""Weekly activity trackers (api/activity_trackers.py): parsing, freshness, changes, unavailable trackers."""
from datetime import date, datetime, timedelta

from api.activity_trackers import build, iso_week_monday, parse_bundesbank_csv, parse_rushin


def test_bundesbank_csv_weeks_and_decimal_comma():
    text = "\"\";BBDE1.W.DE.Y.WAI\nunit;%\n2026-W47;0,3527;\n2026-W48;0,7280;\n2026-W49;.;\n"
    assert parse_bundesbank_csv(text) == {"2026-11-16": 0.3527, "2026-11-23": 0.728}
    assert iso_week_monday("2026-W01") == "2025-12-29" and iso_week_monday("junk") is None


def test_rushin_rows_accept_text_and_datetime_dates():
    rows = [(None, "Rushin index"), ("26.10.2026", 0.987), (datetime(2026, 11, 2), 0.748), ("Note", "text")]
    assert parse_rushin(rows) == {"2026-10-26": 0.987, "2026-11-02": 0.748}


def _weekly(end: date, values):
    return {(end - timedelta(weeks=len(values) - 1 - i)).isoformat(): v for i, v in enumerate(values)}


def test_build_changes_freshness_and_history():
    today = date(2026, 12, 7)
    series = {"US": _weekly(date(2026, 11, 28), [float(i) for i in range(60)]),
              "DE": _weekly(date(2026, 10, 19), [0.1] * 20)}
    out = build(series, today, {"CZ": "HTTP 503"})
    us, de, cz = out["trackers"]
    assert us["value"] == 59.0 and us["change_4w"] == 4.0 and us["change_13w"] == 13.0
    assert us["status"] == "FRESH" and len(us["history"]) == 52
    assert de["weeks_old"] == 7 and de["status"] == "STALE"
    assert cz["available"] is False and cz["reason"] == "HTTP 503"
    assert out["available"] is True


def test_nothing_loaded_is_unavailable():
    out = build({}, date(2026, 12, 7))
    assert out["available"] is False and all(t["reason"] == "no observations" for t in out["trackers"])
