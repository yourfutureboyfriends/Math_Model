"""LP factsheet (api/factsheet.py): performance windows beside the benchmark, no annualising under 12 months, the
monthly grid, risk against the benchmark, month-end exposure with holdings hidden unless chosen, the commentary's
four-eyes approval that issues and freezes the factsheet, the label that is always printed, and the routes."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from api import factsheet as fs
from api.tests.test_oms_http import env  # noqa: F401 — signed-in pm / risk / analyst clients


def _days(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d.isoformat()
        d += timedelta(days=1)


def _series():
    """Jan–Mar 2026: the fund alternates +0.4% / −0.2% a day; the benchmark +0.2% / −0.1% (so beta 2, correlation 1)."""
    days = list(_days(date(2026, 1, 2), date(2026, 3, 31)))
    f = [{"date": d, "r": 0.004 if i % 2 == 0 else -0.002} for i, d in enumerate(days)]
    b = {d: (0.002 if i % 2 == 0 else -0.001) for i, d in enumerate(days)}
    nav, v = [{"date": "2026-01-01", "nav": 1_000_000.0}], 1_000_000.0
    for r in f:
        v *= 1 + r["r"]
        nav.append({"date": r["date"], "nav": v})
    return f, b, nav


SNAP = {"date": "2026-02-27", "rows": [{"book": "Equity", "symbol": "MSFT", "market_value": 300_000.0},
                                       {"book": "Equity", "symbol": "XOM", "market_value": -100_000.0},
                                       {"book": "Macro", "symbol": "GLD", "market_value": 50_000.0}]}
SECTOR = {"MSFT": "Technology", "XOM": "Energy", "GLD": "Funds / ETFs"}.get


def test_figures():
    f, b, nav = _series()
    out = fs.figures("2026-02", f, b, nav, SNAP, {"show_holdings": False}, SECTOR, today=date(2026, 3, 15))
    feb = [r["r"] for r in f if r["date"].startswith("2026-02")]
    assert out["performance"]["month"]["fund"] == pytest.approx(fs._compound(feb))
    janfeb = [r["r"] for r in f if r["date"] < "2026-03"]
    assert out["performance"]["ytd"]["fund"] == pytest.approx(fs._compound(janfeb))
    assert out["performance"]["since_inception"]["fund"] == out["performance"]["ytd"]["fund"]
    assert "fund_annualised" not in out["performance"]["since_inception"]                 # under 12 months
    assert out["performance"]["one_year"]["fund"] is None
    assert out["performance"]["month"]["excess"] == pytest.approx(out["performance"]["month"]["fund"] - out["performance"]["month"]["benchmark"])
    assert out["months_of_record"] == 2 and out["month_complete"] is True
    assert out["grid"][0]["year"] == "2026" and set(out["grid"][0]["months"]) == {"01", "02"} and out["grid"][0]["partial"]
    assert out["risk"]["beta"] == pytest.approx(2.0) and out["risk"]["correlation"] == pytest.approx(1.0)
    assert out["risk"]["volatility"] > 0 and out["risk"]["max_drawdown"] <= 0
    x = out["exposure"]
    nav_end = next(r["nav"] for r in reversed(nav) if r["date"] <= "2026-02-28")
    assert x["gross"] == pytest.approx(450_000 / nav_end) and x["net"] == pytest.approx(250_000 / nav_end)
    assert x["short"] == pytest.approx(-100_000 / nav_end) and x["positions"] == 3
    assert [s["name"] for s in x["by_sector"]][0] == "Technology" and "top_holdings" not in x       # names hidden by default
    shown = fs.figures("2026-02", f, b, nav, SNAP, {"show_holdings": True, "holdings_count": 2}, SECTOR, today=date(2026, 3, 15))
    assert [h["symbol"] for h in shown["exposure"]["top_holdings"]] == ["MSFT", "XOM"]
    assert fs.figures("2026-03", f, b, nav, SNAP, {}, None, today=date(2026, 3, 15))["month_complete"] is False


def test_twelve_months_are_annualised():
    days = list(_days(date(2025, 1, 2), date(2025, 12, 31)))
    f = [{"date": d, "r": 0.0004} for d in days]
    out = fs.figures("2025-12", f, {}, [{"date": "2025-01-01", "nav": 1.0}], {"rows": []}, {}, None, today=date(2026, 1, 5))
    si = out["performance"]["since_inception"]
    assert out["months_of_record"] == 12 and si["fund_annualised"] == pytest.approx(si["fund"])
    assert out["performance"]["one_year"]["fund"] == pytest.approx(si["fund"])
    assert out["performance"]["one_year"]["benchmark"] is None


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    fs._ready.clear()
    yield path
    fs._ready.clear()


def test_profile_commentary_and_issue(fund_db):
    assert fs.profile()["show_holdings"] is False
    with pytest.raises(ValueError, match="unknown"):
        fs.set_profile({"carry": "20%"})
    p = fs.set_profile({"objective": "Absolute returns from macro themes", "management_fee": "1.5%", "holdings_count": 3})
    assert p["holdings_count"] == 3 and p["objective"].startswith("Absolute")
    with pytest.raises(ValueError, match="40 characters"):
        fs.write_commentary("2026-02", "Up a bit.", "ana")
    text = "February: the fund gained on the long technology book while the energy short cost a little."
    fs.write_commentary("2026-02", text, "ana")
    f, b, nav = _series()
    data = {**fs.figures("2026-02", f, b, nav, SNAP, {}, None, today=date(2026, 3, 15)), "fund": "Moriah", "label": "Simulated"}
    with pytest.raises(PermissionError, match="four-eyes"):
        fs.approve_and_issue("2026-02", "ana", data)
    with pytest.raises(ValueError, match="hasn't ended"):
        fs.approve_and_issue("2026-02", "cco", {**data, "month_complete": False})
    out = fs.approve_and_issue("2026-02", "cco", data)
    assert out["status"] == "issued" and out["commentary"]["approved_by"] == "cco" and out["commentary"]["text"] == text
    assert fs.issued_months() == ["2026-02"]
    with pytest.raises(PermissionError, match="issued"):
        fs.write_commentary("2026-02", text + " Revised.", "ana")
    with pytest.raises(PermissionError, match="already issued"):
        fs.approve_and_issue("2026-02", "cco", data)
    assert fs.build("2026-02")["performance"] == out["performance"]          # frozen: build returns the issued copy
    # a revision before issue clears the approval
    fs.write_commentary("2026-03", text, "ana")
    assert fs.commentary("2026-03")["approved_by"] is None


def test_page_always_carries_the_label():
    f, b, nav = _series()
    d = {**fs.figures("2026-02", f, b, nav, SNAP, {}, None, today=date(2026, 3, 15)), "status": "draft", "fund": "Moriah <Fund>",
         "currency": "USD", "stage": "Phase I — paper", "label": "Simulated / paper results — not a fund track record",
         "benchmark": {"code": "SPY", "label": "S&P 500", "error": None}, "profile": {}, "commentary": None,
         "disclosures": fs.DISCLOSURES, "generated_at": "2026-03-15T00:00:00"}
    page = fs.render_html(d)
    assert "Simulated / paper results — not a fund track record" in page and "DRAFT" in page
    assert "Moriah &lt;Fund&gt;" in page and "<svg" in page and "nothing is annualised" in page
    assert "Past performance" in page
    # light and dark: colours are tokens, dark follows data-theme or the device, print is always light
    assert ':root[data-theme="dark"]' in page and "prefers-color-scheme: dark" in page and "@media print" in page
    assert "#0b5cad" not in page.split("<body>")[1]                  # no hard-coded colours in the page body
    assert "class='fund'" in page and 'class="k-fund"' in page


def test_routes(env, monkeypatch):                                          # noqa: F811
    from api import fund_store, governance_reports as gr
    fs._ready.clear()
    c, _ = env
    f, b, nav = _series()
    monkeypatch.setattr(fund_store, "nav_history", lambda *a, **k: nav)
    monkeypatch.setattr(fund_store, "position_snapshot", lambda *a, **k: SNAP)
    monkeypatch.setattr(gr, "_flows", lambda: {})
    from api.calculations import benchmark as bmk
    import pandas as pd
    monkeypatch.setattr(bmk, "series", lambda code, base: {"label": "S&P 500", "returns": pd.Series(
        list(b.values()), index=pd.to_datetime(list(b.keys())))})
    from api.marketdata import core
    monkeypatch.setattr(core, "_info", lambda s: {"sector": SECTOR(s)})
    d = c["analyst"].get("/api/v1/factsheet?month=2026-02").json()
    assert d["status"] == "draft" and d["risk"]["beta"] == pytest.approx(2.0) and "not a fund track record" in d["label"]
    page = c["analyst"].get("/api/v1/factsheet/page?month=2026-02")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html") and "DRAFT" in page.text
    assert c["analyst"].put("/api/v1/factsheet/profile", json={"objective": "x"}).status_code == 403
    assert c["pm"].put("/api/v1/factsheet/profile", json={"objective": "Macro returns"}).status_code == 200
    text = "February: gains on the technology longs; the energy short cost a little; gross stayed near 50%."
    assert c["analyst"].post("/api/v1/factsheet/commentary", json={"month": "2026-02", "text": text}).status_code == 200
    assert c["pm"].post("/api/v1/factsheet/issue", json={"month": "2026-02"}).status_code == 403          # compliance's job
    r = c["risk"].post("/api/v1/factsheet/issue", json={"month": "2026-02"})
    assert r.status_code == 200, r.text
    assert c["analyst"].get("/api/v1/factsheet?month=2026-02").json()["status"] == "issued"
    assert "DRAFT" not in c["analyst"].get("/api/v1/factsheet/page?month=2026-02").text
    assert c["analyst"].post("/api/v1/factsheet/commentary", json={"month": "2026-02", "text": text}).status_code == 409
    assert c["analyst"].get("/api/v1/factsheet?month=2026-13").status_code == 422
    from fastapi.testclient import TestClient
    from api.main import app
    assert TestClient(app).get("/api/v1/factsheet").status_code == 401
