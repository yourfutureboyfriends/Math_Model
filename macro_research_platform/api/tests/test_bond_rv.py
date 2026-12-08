"""Treasury bond search and relative value (api/marketdata/bond_rv.py), offline: the NSS fit, rich/cheap, on-the-run
selection, the history z-score, carry and roll-down, and the route."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from api.marketdata import bond_rv as brv
from api.marketdata.core import Upstream
from api.marketdata.fixed_income import bond_measures, settle_for

PARAMS = [0.048, -0.008, 0.01, -0.005, 1.5, 9.0]
TODAY = date(2026, 11, 24)                    # a Tuesday: the latest price day is Monday 2026-11-23


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(brv, "STORE", tmp_path / "bondrv")


def test_fit_recovers_a_known_curve_and_drops_an_outlier():
    t = np.linspace(1, 30, 60)
    y = brv.nss(t, *PARAMS)
    y[10] += 0.004                                                  # one bad print, 40 bp off
    fit = brv.fit_nss(list(t), list(y))
    assert fit["dropped"] >= 1 and fit["rmse_bp"] < 0.5
    for x in (2, 5, 10, 30):
        assert brv.fitted(fit, x) == pytest.approx(float(brv.nss(x, *PARAMS)), abs=2e-5)


def test_too_few_points_is_no_fit():
    assert brv.fit_nss([1, 2, 3], [0.04, 0.041, 0.042]) is None


def _rows(day: date, cheap_bp: float = 0.0, shift_bp: float = 0.0):
    """FedInvest-shaped rows priced off the known curve; one 2036 bond is `cheap_bp` cheap; a bill for funding."""
    settle = settle_for(day)
    rows = []
    for i, yrs in enumerate(np.linspace(1.1, 29.5, 40)):
        mat = settle + timedelta(days=int(yrs * 365.25))
        y = float(brv.nss((mat - settle).days / 365.25, *PARAMS)) + shift_bp / 1e4
        cusip = f"91282C{i:03d}"
        if i == 15:
            y += cheap_bp / 1e4
        px = bond_measures(0.04, mat, settle, 2, ytm=y)["clean"]
        rows.append([cusip, "MARKET BASED NOTE", "4.000%", mat.strftime("%m/%d/%Y"), "", "0", "0", f"{px:.6f}"])
    bill_mat = settle + timedelta(days=91)
    rows.append(["912797AA1", "MARKET BASED BILL", "0.000%", bill_mat.strftime("%m/%d/%Y"), "", "0", "0", "98.9"])
    return rows


def test_build_flags_the_cheap_bond_scores_z_and_marks_on_the_run():
    def fetch_rows(day):                       # history: the bond wobbles ±1 bp around fair; today it is 12 bp cheap
        return _rows(day, cheap_bp=12.0 if day == date(2026, 11, 23) else float(np.sin(day.toordinal())))
    otr_cusip = "91282C020"
    auctions = {otr_cusip: {"term": 10, "first_issue": "2026-11-16", "last_issue": "2026-11-16"},
                "91282C019": {"term": 10, "first_issue": "2026-08-15", "last_issue": "2026-08-15"},
                "91282C015": {"term": 10, "first_issue": "2016-02-15", "last_issue": "2016-05-15"}}
    debt = {"91282C015": {"first_issue": "2016-02-15", "outstanding_bn": 30.5}}
    d = brv.build(fetch_rows=fetch_rows, ref=(auctions, "2026-10-31", debt), today=TODAY)
    s = {x["cusip"]: x for x in d["securities"]}
    assert d["price_date"] == "2026-11-23" and d["history_days"] == brv.HISTORY_DAYS
    assert d["on_the_run"] == [otr_cusip] and s[otr_cusip]["on_the_run"]       # newest issue for the term
    cheap = s["91282C015"]
    assert cheap["rich_cheap_bp"] == pytest.approx(12.0, abs=1.0)
    assert cheap["z"] is not None and cheap["z"] > 3 and cheap["change_5d_bp"] == pytest.approx(12.0, abs=2.0)
    assert cheap["outstanding_bn"] == 30.5 and cheap["age_years"] == pytest.approx(10.77, abs=0.05)
    others = [x["rich_cheap_bp"] for c, x in s.items() if c not in ("91282C015",) and x["rich_cheap_bp"] is not None]
    assert max(abs(v) for v in others) < 1.0
    assert s["912797AA1"]["rich_cheap_bp"] is None                        # bills are listed, not scored
    assert d["funding"]["rate"] == pytest.approx(s["912797AA1"]["ytm"])
    long = s["91282C039"]
    assert long["carry_roll_3m_pct"] == pytest.approx(long["carry_3m_pct"] + long["modified"] * long["rolldown_bp"] / 100, abs=1e-3)
    assert long["breakeven_bp"] == pytest.approx(long["carry_roll_3m_pct"] / long["modified"] * 100, abs=0.1)
    # a second build reads the cached past days instead of fetching them again
    calls = []
    brv.build(fetch_rows=lambda day: calls.append(day) or fetch_rows(day), ref=(auctions, None, {}), today=TODAY)
    assert calls == []


def test_without_history_there_is_no_z():
    d = brv.build(fetch_rows=lambda day: _rows(day) if day == date(2026, 11, 23) else [], ref=({}, None, {}), today=TODAY)
    assert d["history_days"] == 0 and all(x["z"] is None for x in d["securities"])


def test_no_prices_is_upstream():
    with pytest.raises(Upstream):
        brv.build(fetch_rows=lambda day: [], ref=({}, None, {}), today=TODAY)


def test_debt_statement_parsing():
    def fetch(url, params):
        if params.get("page[size]") == 1:
            return {"data": [{"record_date": "2026-10-31"}]}
        return {"data": [
            {"security_class2_desc": "912828U24", "issue_date": "2016-12-15", "outstanding_amt": "null"},
            {"security_class2_desc": "912828U24", "issue_date": "2016-11-15", "outstanding_amt": "64287.5749"},
            {"security_class2_desc": "Total Marketable", "issue_date": "null", "outstanding_amt": "1"}]}
    rd, out = brv.debt_outstanding(fetch)
    assert rd == "2026-10-31" and out == {"912828U24": {"first_issue": "2016-11-15", "outstanding_bn": 64.29}}


def test_auction_parsing_keeps_the_original_issue_and_term():
    data = {"Note": [{"cusip": "X1", "originalSecurityTerm": "10-Year", "securityTerm": "9-Year 10-Month", "issueDate": "2026-01-15T00:00:00", "reopening": "Yes"},
                     {"cusip": "X1", "originalSecurityTerm": "10-Year", "securityTerm": "10-Year", "issueDate": "2025-11-17T00:00:00", "reopening": "No"}],
            "Bond": [], "TIPS": []}
    out = brv.auctions(lambda u: data[u.split("type=")[1].split("&")[0]])
    assert out == {"X1": {"term": 10, "first_issue": "2025-11-17", "last_issue": "2026-01-15"}}


def test_route(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    monkeypatch.setattr(brv, "bond_rv", lambda: {"securities": [], "method": "m"})
    r = TestClient(app).get("/api/v1/mkt/brv")
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        assert r.json()["method"] == "m"
