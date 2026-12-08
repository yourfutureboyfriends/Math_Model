"""Macro yield-curve panel: non-US curves from the issuers' official daily curves (dashboard_sections.official_curve)."""
from api.handlers.dashboard_sections import OFFICIAL_CURVE_CODES, official_curve


def _off(points, date="2026-12-04", slope=None, week=None, month=None, name="Japan", source="Ministry of Finance JGB curve"):
    return {"code": "JP", "name": name, "date": date, "source": source, "slope_2s10s_bp": slope,
            "points": [{"tenor": t, "yield": y, "change_1w_bp": None, "change_1m_bp": None} for t, y in points],
            "week_ago": week, "month_ago": month}


def test_official_curve_carries_points_spreads_history_and_basis():
    off = _off([(1.0, 0.9), (2.0, 1.1), (10.0, 2.031), (30.0, 3.4)], slope=93.1,
               week={"date": "2026-11-27", "points": [{"tenor": 2.0, "yield": 1.05}, {"tenor": 10.0, "yield": 2.0}]},
               month={"date": "2026-11-04", "points": [{"tenor": 2.0, "yield": 1.0}, {"tenor": 10.0, "yield": 1.9}]})
    c = official_curve("JP", off, fallback=None)
    assert c["points"][2] == {"tenor": 10.0, "yield": 2.03}
    assert c["spread2s10s"] == 93.1 and c["shape"] == "normal"
    assert set(c["history"]) == {"1W ago", "1M ago"} and c["history"]["1M ago"]["date"] == "2026-11-04"
    assert c["asOf"] == {"curve": "2026-12-04"}
    assert c["basis"] == "official daily curve" and c["source"] == "Ministry of Finance JGB curve"
    assert c["recessionProb"] is None


def test_3m10y_from_official_points_when_present():
    c = official_curve("CA", _off([(0.25, 2.5), (2.0, 2.6), (10.0, 3.0)], slope=40.0), None)
    assert c["spread3m10y"] == 50.0 and c["shortRate"] == "3M"


def test_uk_short_end_uses_overnight_rate_only_when_dated_close_to_the_curve():
    off = _off([(5.0, 4.1), (10.0, 4.6), (20.0, 5.1)], date="2026-12-02", name="United Kingdom")
    fallback = {"points": [{"tenor": 0.0027, "yield": 3.72}, {"tenor": 10, "yield": 4.5}], "shortRate": "SONIA",
                "asOf": {"SONIA": "2026-12-02", "10Y": "2026-10-01"}}
    c = official_curve("UK", off, fallback)
    assert c["points"][0] == {"tenor": 0.0027, "yield": 3.72}
    assert c["spreadShort10y"] == 88.0 and c["shortRate"] == "SONIA" and c["shape"] == "normal"
    assert c["asOf"] == {"curve": "2026-12-02", "SONIA": "2026-12-02"}
    stale = {**fallback, "asOf": {"SONIA": "2026-11-01"}}
    c2 = official_curve("UK", off, stale)
    assert c2["points"][0]["tenor"] == 5.0 and c2["spreadShort10y"] is None and c2["shape"] is None


def test_without_official_curve_the_monthly_fallback_is_marked():
    fb = {"country": "AU", "points": [{"tenor": 0.25, "yield": 4.0}, {"tenor": 10, "yield": 4.4}], "source": "FRED / OECD MEI"}
    c = official_curve("AU", None, fb)
    assert c["points"] == fb["points"] and c["basis"].startswith("monthly OECD")
    assert official_curve("AU", _off([(10.0, 4.4)]), fb)["basis"].startswith("monthly OECD")   # one point is not a curve
    assert official_curve("EA", None, None) is None


def test_codes_cover_every_panel_country_plus_euro_area():
    assert set(OFFICIAL_CURVE_CODES) == {"UK", "DE", "EA", "JP", "CA", "AU"}


def _gc_payload():
    return {"curves": {
        "GB": _off([(5.0, 4.1), (10.0, 4.6), (20.0, 5.1)], name="United Kingdom", source="Bank of England"),
        "JP": _off([(2.0, 1.1), (10.0, 2.03)], slope=93.0),
    }}


def test_foreign_curves_merge_official_and_fallback(monkeypatch):
    import asyncio
    from api.handlers import market_handler
    monkeypatch.setattr("api.marketdata.curves.curves", _gc_payload)
    monkeypatch.setattr(market_handler, "_official_build", None)
    out = asyncio.run(market_handler._foreign_curves({}))
    assert out["JP"]["basis"] == "official daily curve" and out["UK"]["source"] == "Bank of England"
    # issuers missing from the official build keep the monthly fallback, labelled
    assert out["DE"]["basis"].startswith("monthly OECD")
    # no official euro curve and no monthly fallback: the tab says why instead of disappearing
    assert out["EA"]["points"] == [] and out["EA"]["basis"].startswith("unavailable")


def test_slow_official_build_falls_back_within_the_budget(monkeypatch):
    import asyncio
    import time
    from api.handlers import market_handler

    def slow():
        time.sleep(0.5)
        return _gc_payload()
    monkeypatch.setattr("api.marketdata.curves.curves", slow)
    monkeypatch.setattr(market_handler, "_official_build", None)
    monkeypatch.setattr(market_handler, "OFFICIAL_CURVES_BUDGET_S", 0.05)
    out = asyncio.run(market_handler._foreign_curves({}))
    assert all(c["basis"].startswith("monthly OECD") for k, c in out.items() if k != "EA")
    assert out["EA"]["basis"] == "unavailable — official curve still loading or not returned"


def test_missing_issuer_is_retried_in_background_and_merged(monkeypatch):
    from api.marketdata import curves
    monkeypatch.setattr(curves, "_retry", {})
    monkeypatch.setattr(curves, "_retrying", set())
    out = {"curves": {"JP": {"code": "JP"}}, "unavailable": {"EA": "Read timed out"}, "order": ["JP"]}
    started = []
    first = curves._retry_missing(out, now=1000.0, start=started.append)
    assert started == ["EA"] and "EA" not in first["curves"] and first["unavailable"] == {"EA": "Read timed out"}
    # a second call while the retry is running does not start another
    curves._retry_missing(out, now=1001.0, start=started.append)
    assert started == ["EA"]
    # the retry succeeded: merged into the answer, in issuer order, without waiting for the 3-hour rebuild
    curves._retry["EA"] = (1002.0, {"code": "EA"}, None)
    curves._retrying.discard("EA")
    merged = curves._retry_missing(out, now=1003.0, start=started.append)
    assert merged["curves"]["EA"] == {"code": "EA"} and merged["unavailable"] == {} and merged["order"] == ["EA", "JP"]
    assert started == ["EA"]                                     # not due again for RETRY_S


def test_failed_retry_reports_its_own_error_and_waits_before_trying_again(monkeypatch):
    from api.marketdata import curves
    monkeypatch.setattr(curves, "_retry", {"EA": (1000.0, None, "503 Service Unavailable")})
    monkeypatch.setattr(curves, "_retrying", set())
    out = {"curves": {}, "unavailable": {"EA": "old"}, "order": []}
    started = []
    assert curves._retry_missing(out, now=1100.0, start=started.append)["unavailable"] == {"EA": "503 Service Unavailable"}
    assert started == []
    curves._retry_missing(out, now=1000.0 + curves.RETRY_S, start=started.append)
    assert started == ["EA"]
