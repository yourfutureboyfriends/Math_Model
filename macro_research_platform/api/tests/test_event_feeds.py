"""Event-driven idea feeds (EVNT): EDGAR daily index and header parsing, Form 4 purchases, insider clusters, 8-K red
flags, earnings reactions, 13F adds and watchlist alerts. Synthetic filings and a scratch database; no network."""
import json
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from api.marketdata import event_feeds as ef

INDEX = """Description:           Daily Index of EDGAR Dissemination Feed by Form Type
Form Type        Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
4                908 Devices Inc.                                              1555279     20261204    edgar/data/1555279/0001836988-26-000033.txt
4                Smith John                                                    2000001     20261204    edgar/data/1555279/0001836988-26-000033.txt
8-K              ACCENDRA HEALTH INC/VA/                                       75252       20261204    edgar/data/75252/0001104659-26-134798.txt
SCHEDULE 13D     Cellebrite DI Ltd.                                            1854587     20261204    edgar/data/1854587/0000919574-26-008372.txt
SCHEDULE 13D/A   Other Co                                                      1           20261204    edgar/data/1/0000000001-26-000001.txt
"""

HEADER_8K = """<SEC-DOCUMENT>0001104659-26-134798.txt : 20261204
<SEC-HEADER>0001104659-26-134798.hdr.sgml : 20261204
<ACCEPTANCE-DATETIME>20261204160534
ACCESSION NUMBER:		0001104659-26-134798
CONFORMED SUBMISSION TYPE:	8-K
ITEM INFORMATION:		Non-Reliance on Previously Issued Financial Statements or a Related Audit Report or Completed Interim Review
ITEM INFORMATION:		Results of Operations and Financial Condition
ITEM INFORMATION:		Financial Statements and Exhibits
FILED AS OF DATE:		20261204

FILER:

	COMPANY DATA:
		COMPANY CONFORMED NAME:			ACCENDRA HEALTH INC/VA/
		CENTRAL INDEX KEY:			0000075252
</SEC-HEADER>
"""

HEADER_13D = """<SEC-HEADER>x
<ACCEPTANCE-DATETIME>20261204203117
CONFORMED SUBMISSION TYPE:	SCHEDULE 13D
SUBJECT COMPANY:

	COMPANY DATA:
		COMPANY CONFORMED NAME:			Cellebrite DI Ltd.
		CENTRAL INDEX KEY:			0001854587

FILED BY:

	COMPANY DATA:
		COMPANY CONFORMED NAME:			Pertento Partners LLP
		CENTRAL INDEX KEY:			0001894571
</SEC-HEADER>
"""


def form4_xml(owner, owner_cik, role_xml, code="P", shares=1000, price=20.0, owned_after=5000, date_="2026-12-01",
              symbol="ACME", issuer_cik="0000000042"):
    return f"""<SEC-DOCUMENT>
<XML>
<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerCik>{issuer_cik}</issuerCik><issuerName>Acme Corp</issuerName><issuerTradingSymbol>{symbol}</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerCik>{owner_cik}</rptOwnerCik><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship>{role_xml}</reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <securityTitle><value>Common Stock</value></securityTitle>
      <transactionDate><value>{date_}</value></transactionDate>
      <transactionCoding><transactionCode>{code}</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>{shares}</value></transactionShares>
        <transactionPricePerShare><value>{price}</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>{'A' if code == 'P' else 'D'}</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>{owned_after}</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
      <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
</XML>
</SEC-DOCUMENT>"""


DIRECTOR = "<isDirector>1</isDirector>"
CEO = "<isOfficer>1</isOfficer><officerTitle>Chief Executive Officer</officerTitle>"
TEN_PCT = "<isTenPercentOwner>1</isTenPercentOwner>"


def _f4(n, *a, **k):
    return ef.parse_form4_submission(form4_xml(*a, **k), f"edgar/data/42/0000000042-26-00000{n}.txt", "2026-12-02")


# ── Parsing ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_daily_index_rows_and_forms_with_spaces():
    rows = ef.parse_daily_index(INDEX)
    assert [r["form"] for r in rows] == ["4", "4", "8-K", "SCHEDULE 13D", "SCHEDULE 13D/A"]
    assert rows[2] == {"form": "8-K", "name": "ACCENDRA HEALTH INC/VA/", "cik": 75252, "filed": "2026-12-04",
                       "path": "edgar/data/75252/0001104659-26-134798.txt"}
    assert ef.filing_url(rows[2]["path"]) == ("https://www.sec.gov/Archives/edgar/data/75252/000110465926134798/"
                                              "0001104659-26-134798-index.htm")


def test_one_filing_listed_under_two_parties_is_read_once(monkeypatch):
    two = INDEX.replace("edgar/data/1555279/0001836988-26-000033.txt\n4                Smith John                                                    2000001     20261204    edgar/data/1555279/",
                        "edgar/data/1555279/0001836988-26-000033.txt\n4                Smith John                                                    2000001     20261204    edgar/data/2000001/")
    assert "edgar/data/2000001/0001836988-26-000033.txt" in two
    fetched = []
    def fake(path, header_only=False):
        fetched.append(path)
        return two if path.endswith(".idx") else None
    monkeypatch.setattr(ef, "_sec_text", fake)
    monkeypatch.setattr(ef, "_save_day", lambda d, data: None)
    out = ef.process_day(date(2026, 12, 4), workers=1)
    assert out["counts"]["form4"] == 1 and sum(p.endswith("000033.txt") for p in fetched) == 1


def test_8k_header_items_time_and_filer():
    h = ef.parse_header(HEADER_8K)
    assert h["items"] == ["4.02", "2.02", "9.01"]
    assert h["form"] == "8-K" and h["parties"]["FILER"] == {"name": "ACCENDRA HEALTH INC/VA/", "cik": 75252}
    assert h["accepted"].startswith("2026-12-04T16:05:34")


def test_13d_header_subject_and_filer():
    h = ef.parse_header(HEADER_13D)
    assert h["parties"]["SUBJECT COMPANY"]["cik"] == 1854587
    assert h["parties"]["FILED BY"]["name"] == "Pertento Partners LLP"


def test_form4_keeps_open_market_trades_only():
    f = _f4(1, "Jane Doe", "111", DIRECTOR)
    assert f["symbol"] == "ACME" and f["issuer_cik"] == 42 and f["rows"][0]["value"] == 20000
    assert _f4(2, "Jane Doe", "111", DIRECTOR, code="A") is None           # a grant is compensation, not a trade
    assert ef._clean_symbol("brk.b") == "BRK-B" and ef._clean_symbol("NONE") is None and ef._clean_symbol("A,B") is None


# ── Feeds ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _day(*form4, eightk=(), d13=()):
    return {"form4": [x for x in form4 if x], "eightk": list(eightk), "d13": list(d13)}


def test_insider_cluster_counts_officers_and_directors_once_each():
    by_cik = {42: {"cik": 42, "symbol": "ACME", "name": "Acme", "sector": "Industrials", "market_cap": 1e9,
                   "factor_value": 80, "factor_quality": 60}}
    days = [_day(_f4(1, "Jane Doe", "111", DIRECTOR),
                 _f4(2, "John Roe", "222", CEO, shares=2000, owned_after=2000),
                 _f4(3, "Big Fund LP", "333", TEN_PCT, shares=50000, price=19.0),
                 _f4(4, "Big Fund GP", "334", TEN_PCT, shares=50000, price=19.0),     # the same trade, jointly filed
                 _f4(5, "Jane Doe", "111", DIRECTOR, code="S", shares=10, price=21.0))]
    out = ef.insider_clusters(days, by_cik, {}, {})
    assert len(out) == 1
    c = out[0]
    assert c["kind"] == "cluster" and c["buyers"] == 2 and c["ten_pct_buyers"] == 1
    assert c["value"] == 60000 and c["value_to_market_cap"] == pytest.approx(6e-5)
    assert c["senior_buyer"] and c["sales_same_window"] == 210
    assert c["profile"]["factor_value"] == 80 and c["sector"] == "Industrials"
    roe = next(b for b in c["detail"] if b["name"] == "John Roe")
    assert roe["holding_increase"] is None                                  # owned nothing before: a first purchase
    jane = next(b for b in c["detail"] if b["name"] == "Jane Doe")
    assert jane["holding_increase"] == 0.25                                  # 1,000 on top of 4,000


def test_single_buyer_listed_only_when_large():
    small = [_day(_f4(1, "Jane Doe", "111", DIRECTOR))]
    assert ef.insider_clusters(small, {}, {}, {}) == []
    big = [_day(_f4(1, "Jane Doe", "111", CEO, shares=40000, price=20.0, owned_after=90000))]
    out = ef.insider_clusters(big, {}, {}, {})
    assert out[0]["kind"] == "large" and out[0]["symbol"] == "ACME" and out[0]["value"] == 800000
    funds_only = [_day(_f4(1, "Big Fund", "333", TEN_PCT, shares=10 ** 6))]
    assert ef.insider_clusters(funds_only, {}, {}, {}) == []                 # a 10% holder alone is not an insider cluster


def test_red_flags_ranked_and_labelled():
    e = lambda acc, items, filed: {"cik": 7, "name": "Co", "filed": filed, "accepted": None, "items": items,
                                   "url": "u", "accession": acc}
    days = [_day(eightk=[e("a", ["2.05", "9.01"], "2026-12-01"), e("b", ["2.02", "9.01"], "2026-12-02"),
                         e("c", ["9.01", "4.01", "4.02"], "2026-12-02")])]
    out = ef.red_flags(days, {}, {}, {7: "COCO"})
    assert [x["id"] for x in out] == ["8k:c", "8k:a"]
    assert out[0]["items"] == ["4.02", "4.01"] and out[0]["symbol"] == "COCO" and "restatement" in out[0]["labels"][0]


def test_reaction_day_respects_the_close():
    s = [date(2026, 12, d) for d in (1, 2, 3, 4)]
    assert ef._reaction_index(s, "2026-12-02T08:00:00-05:00", "2026-12-02") == 1   # before the open: same day
    assert ef._reaction_index(s, "2026-12-02T16:05:00-05:00", "2026-12-02") == 2   # after the close: next session
    assert ef._reaction_index(s, None, "2026-12-02") == 2
    assert ef._reaction_index(s, "2026-12-04T17:00:00-05:00", "2026-12-04") is None


def test_earnings_moves_excess_return_and_drift():
    idx = pd.bdate_range("2026-10-01", periods=40)
    spy = np.full(40, 100.0)
    up = np.full(40, 50.0)
    up[30:] = 55.0                                     # +10% on the reaction day (session 30), held
    up[35:] = 60.5                                     # then drifts another +10%
    dn = np.full(40, 20.0)
    dn[30:] = 17.0
    closes = pd.DataFrame({"SPY": spy, "UP": up, "DN": dn, "PENNY": np.full(40, 2.0)}, index=idx)
    vols = pd.DataFrame({"SPY": 1e8, "UP": 1e6, "DN": 1e6, "PENNY": 1e8}, index=idx)
    vols.iloc[30, 1] = 3e6
    filed = idx[30].date().isoformat()
    e = lambda cik, acc: {"cik": cik, "name": "x", "filed": filed, "accepted": f"{filed}T07:00:00-05:00",
                          "items": ["2.02", "9.01"], "url": "u", "accession": acc}
    days = [_day(eightk=[e(1, "a"), e(2, "b"), e(3, "c")])]
    out = ef.earnings_moves(days, {}, {}, {1: "UP", 2: "DN", 3: "PENNY"}, prices=(closes, vols))
    assert out["count"] == 2                                                  # the $2 stock is filtered out
    u, d = out["up"][0], out["down"][0]
    assert u["symbol"] == "UP" and u["excess_return_3d"] == pytest.approx(0.10) and u["drift_since"] == pytest.approx(0.10)
    assert u["volume_ratio"] == 3.0 and u["window_complete"]
    assert d["symbol"] == "DN" and d["excess_return_3d"] == pytest.approx(-0.15)


def test_fund_adds_from_13f_panel(tmp_path, monkeypatch):
    from api.quant import smartmoney as sm
    monkeypatch.setattr(sm, "CACHE", tmp_path)
    berk = "1067983"
    top = lambda tickers: [{"ticker": t, "cusip": t + "0", "issuer": t + " INC", "weight": 0.1} for t in tickers]
    panel = {"built": "2026-11-20", "filings": [
        {"cik": berk, "period": "2026-06-30", "filed": "2026-08-14", "total": 1, "n_positions": 3, "top": top(["AAPL", "KO"])},
        {"cik": berk, "period": "2026-09-30", "filed": "2026-11-14", "total": 1, "n_positions": 3, "top": top(["AAPL", "KO", "UNH"])},
    ]}
    (tmp_path / "panel.json").write_text(json.dumps(panel))
    out = ef.fund_adds({}, {}, today="2026-12-06")
    assert [n["symbol"] for n in out["names"]] == ["UNH"]
    assert out["names"][0]["funds"][0]["certainly_new"] and out["funds"][0]["new"] == 1


# ── Watchlist alerts ──────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "app.db")
    import api.core.app_db as app_db
    from api.marketdata import usertools
    monkeypatch.setattr(app_db, "app_db_path", lambda: path)
    monkeypatch.setattr(usertools, "_ready", False)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("ALERT_SMTP_HOST", raising=False)
    return path


def test_watchlist_alert_only_for_new_events(db):
    from api.marketdata import usertools
    usertools.create_watchlist("ana", "Mine", ["ACME", "SPY"])
    prev = {"coverage": {"last": "2026-12-03"}, "feeds": {"red_flags": [{"id": "8k:old", "symbol": "ACME", "filed": "2026-12-01"}]}}
    snap = {"feeds": {"red_flags": [{"id": "8k:old", "symbol": "ACME", "filed": "2026-12-01"},
                                    {"id": "8k:new", "symbol": "ACME", "filed": "2026-12-04"},
                                    {"id": "8k:backfilled", "symbol": "SPY", "filed": "2026-11-20"},   # an older day read late
                                    {"id": "8k:other", "symbol": "ZZZ", "filed": "2026-12-04"}],
                      "insiders": [{"id": "ins:42:2", "symbol": "ACME", "last_filed": "2026-12-04"}]}}
    assert ef.alert_watchlists(None, snap) == 0                              # first build: baseline only
    assert ef.alert_watchlists(prev, snap) == 1
    a = usertools.triggered_unseen("ana")
    assert len(a) == 1 and a[0]["kind"] == "watchlist_event"
    assert "ACME — 8-K red flag" in a[0]["triggered_text"] and "insider buying" in a[0]["triggered_text"]
    assert "SPY" not in a[0]["triggered_text"]                              # the back-filled day stays quiet
    with pytest.raises(ValueError):
        usertools.create_alert("ana", "ACME", "watchlist_event", 0)          # raised by the system only


def test_feeds_before_first_build(tmp_path, monkeypatch):
    monkeypatch.setattr(ef, "SNAPSHOT", tmp_path / "feeds.json")
    monkeypatch.setattr(ef, "_memo", {"key": None, "value": None})
    out = ef.feeds()
    assert out["available"] is False and "SEC" in out["reason"]


def test_window_days_are_business_days_newest_first():
    w = ef.window_days(date(2026, 12, 4))
    assert w[0] == date(2026, 12, 4) and all(d.weekday() < 5 for d in w) and len(w) == 22
    sat_morning = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
    assert ef._last_complete_day(sat_morning) == date(2026, 12, 4)


def test_build_stops_cleanly_when_sec_throttles(tmp_path, monkeypatch):
    monkeypatch.setattr(ef, "DAYS_DIR", tmp_path / "days")
    monkeypatch.setattr(ef, "STORE", tmp_path)
    monkeypatch.setattr(ef, "SNAPSHOT", tmp_path / "feeds.json")
    monkeypatch.setattr(ef, "_memo", {"key": None, "value": None})
    monkeypatch.setattr(ef, "compute", lambda today=None, prices=None: {"feeds": {}, "coverage": {}})
    calls = []

    def throttled(d, workers=2):
        calls.append(d)
        raise ef.SecThrottled("SEC is limiting requests")
    monkeypatch.setattr(ef, "process_day", throttled)
    snap = ef.build(today=date(2026, 12, 4))
    assert len(calls) == 1                                        # no further days attempted
    assert ef.status()["state"] == "error" and "0 of 22 days" in ef.status()["error"]
    assert snap == {"feeds": {}, "coverage": {}} and (tmp_path / "feeds.json").exists()


def test_throttled_requests_give_up_together(monkeypatch):
    import requests

    class R:
        status_code = 429
        def close(self):
            pass
    gets = []
    monkeypatch.setattr(requests, "get", lambda *a, **k: gets.append(1) or R())
    monkeypatch.setattr(ef.time, "sleep", lambda s: None)
    monkeypatch.setattr(ef, "MIN_INTERVAL", 0)
    from api.providers import sec_edgar as se
    monkeypatch.setattr(se, "wait_for_request_slot", lambda: None)
    ef._abort.clear()
    with pytest.raises(ef.SecThrottled):
        ef._sec_text("edgar/x.txt")
    assert len(gets) == 3
    with pytest.raises(ef.SecThrottled):
        ef._sec_text("edgar/y.txt")                              # gives up without asking SEC again
    assert len(gets) == 3
    ef._abort.clear()
