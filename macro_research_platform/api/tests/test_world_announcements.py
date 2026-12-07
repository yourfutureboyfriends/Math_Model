"""Company announcements outside the US: the exchange parsers (TDnet, HKEX, Investegate, KIND, Oslo, Nasdaq Nordic, ASX,
CNINFO) on trimmed copies of their real formats, the event-type rules in four languages, the store, the feed and the
reactions. Scratch databases and synthetic prices; no network."""
from datetime import date

import pytest

from api.marketdata import consensus_snapshots as cs
from api.marketdata import world_announcements as wa


@pytest.mark.parametrize("text,kind", [
    ("RNS | Transaction in Own Shares", "buyback"),
    ("RNS | Director/PDMR Shareholding", "insider"),
    ("RNS | Holding(s) in Company", "holdings"),
    ("RNS | Form 8.3 - Smiths Group plc", "holdings"),
    ("RNS | Results of AGM", "meeting"),
    ("RNS | Interim Results", "results"),
    ("RNS | Trading Update and Profit Warning", "guidance"),
    ("RNS | Recommended Cash Offer for XYZ plc - Rule 2.7", "m_and_a"),
    ("RNS | Total Voting Rights", "routine"),
    ("Announcements and Notices - [Inside Information] | INSIDE INFORMATION - POTENTIAL DATA SECURITY INCIDENT", "risk"),
    ("Announcements and Notices - [Profit Warning] | POSITIVE PROFIT ALERT", "guidance"),
    ("Monthly Returns | Monthly Return of Equity Issuer", "routine"),
    ("Change In Substantial Holding | Change in substantial holding", "holdings"),
    ("Trading Halt | Trading Halt", "risk"),
    ("Placement | Completion of $200m placement", "capital"),
    ("MANAGERS’ TRANSACTION | Mandatory notification of trade by primary insider", "insider"),
    (" | 業績予想の修正に関するお知らせ", "guidance"),
    (" | 自己株式取得に係る事項の決定に関するお知らせ", "buyback"),
    (" | 英国F2G社の全株式取得に関するお知らせ", "m_and_a"),
    (" | 不正アクセスによる個人情報漏洩に関するお詫び", "risk"),
    (" | 2026年第三季度报告", "results"),
    (" | 关于控股股东增持公司股份的公告", "holdings"),
    (" | 关于董事减持股份计划的公告", "insider"),
    (" | 关于回购公司股份的进展公告", "buyback"),
    (" | 港股公告：证券变动月报表", "routine"),
    (" | 임원ㆍ주요주주특정증권등소유상황보고서", "insider"),
    (" | 영업(잠정)실적(공정공시)", "results"),
    (" | 증권발행실적보고서", "routine"),                     # mostly brokers' structured notes
    (" | 유상증자결정", "capital"),
    (" | 단일판매ㆍ공급계약체결", "contract"),
    ("Investor News | Skanska to build a clinical lab in Pleasanton for USD 72M", "contract"),
    ("Annual Caps | Something unclassifiable", "other"),
])
def test_classify(text, kind):
    assert wa.classify(text)[0] == kind


def test_insider_direction():
    assert wa.classify(" | 关于董事减持股份计划的公告") == ("insider", "sell")
    assert wa.classify("RNS | Director/PDMR Shareholding - Purchase of shares") == ("insider", "buy")
    assert wa.classify("RNS | Director/PDMR Shareholding") == ("insider", None)


def test_source_of():
    assert wa.source_of("7203.T") == "tdnet" and wa.source_of("VOLV-B.ST") == "nordic" and wa.source_of("EQNR.OL") == "oslo"
    assert wa.source_of("SHEL.L") == "rns" and wa.source_of("0700.HK") == "hkex" and wa.source_of("601398.SS") == "cninfo"
    assert wa.source_of("005930.KS") == "kind" and wa.source_of("AAPL") is None and wa.source_of("SAP.DE") is None


TDNET = """<table><tr><td class="header-L">時刻</td></tr>
<tr>
<td class="oddnew-L kjTime" noWrap>15:30</td>
<td class="oddnew-M kjCode" noWrap>72030</td>
<td class="oddnew-M kjName" noWrap>トヨタ</td>
<td class="oddnew-M kjTitle" align="left"><a href="140120261204591000.pdf" target="_blank">業績予想の修正に関するお知らせ</a></td>
</tr><tr>
<td class="evennew-L kjTime" noWrap>18:30</td>
<td class="evennew-M kjCode" noWrap>402A0</td>
<td class="evennew-M kjName" noWrap>Ｇ－アクセル</td>
<td class="evennew-M kjTitle" align="left"><a href="140120261204591987.pdf" target="_blank">お知らせ</a></td>
</tr><tr>
<td class="evennew-L kjTime" noWrap>18:30</td>
<td class="evennew-M kjCode" noWrap>13061</td>
<td class="evennew-M kjName" noWrap>ETF</td>
<td class="evennew-M kjTitle" align="left"><a href="x.pdf" target="_blank">x</a></td>
</tr></table>"""


def test_parse_tdnet():
    rows = wa.parse_tdnet(TDNET, date(2026, 12, 4))
    assert [r["symbol"] for r in rows] == ["7203.T", "402A.T"]            # a code not ending in 0 is not a share
    assert rows[0]["ts"] == "2026-12-04 15:30 JST" and rows[0]["url"].endswith("140120261204591000.pdf")
    assert rows[0]["title"] == "業績予想の修正に関するお知らせ"


def test_parse_hkex():
    import json
    payload = {"result": json.dumps([
        {"NEWS_ID": "1", "STOCK_CODE": "00700", "DATE_TIME": "04/12/2026 22:58", "TITLE": "VOLUNTARY ANNOUNCEMENT",
         "LONG_TEXT": "Announcements and Notices - [Inside Information]", "FILE_LINK": "/a.pdf"},
        {"NEWS_ID": "2", "STOCK_CODE": "02802<br/>03121", "DATE_TIME": "04/12/2026 09:00",
         "TITLE": "An announcement has just been published by the issuer in the Chinese section of this website, a corresponding version",
         "LONG_TEXT": "Announcements and Notices - [Overseas Regulatory Announcement - Other]", "FILE_LINK": "/b.pdf"}])}
    rows = wa.parse_hkex(payload)
    assert [r["symbol"] for r in rows] == ["0700.HK", "2802.HK", "3121.HK"]
    assert rows[0]["day"] == "2026-12-04" and rows[0]["url"] == "https://www1.hkexnews.hk/a.pdf"
    assert rows[1]["title"].startswith("(Chinese only) Overseas Regulatory Announcement")


INVESTEGATE = """<table class="table-investegate"><tbody><tr>
<td>04 Dec 2026 06:20 PM</td>
<td><div class="text-center"><a class="regulatory source-RNS" href="https://www.investegate.co.uk/source/RNS">RNS</a></div></td>
<td><div><a href="https://www.investegate.co.uk/company/BT.A">BT Group (BT.A)</a></div></td>
<td><a class="announcement-link" href="https://www.investegate.co.uk/announcement/rns/bt-group--bt.a/transaction-in-own-shares/9910736">Transaction in Own Shares</a></td>
</tr></tbody></table>"""


def test_parse_investegate():
    rows = wa.parse_investegate(INVESTEGATE, date(2026, 12, 4))
    assert rows == [{"id": "9910736", "symbol": "BT-A.L", "day": "2026-12-04", "ts": "2026-12-04 18:20 UK",
                     "title": "Transaction in Own Shares", "category": "RNS",
                     "url": "https://www.investegate.co.uk/announcement/rns/bt-group--bt.a/transaction-in-own-shares/9910736"}]


KIND = """<tr class="first"><td class="first txc">20:12</td>
<td><a id="companysum" href="#companysum" onclick="companysummary_open('00593'); return false;" title='삼성전자'>삼성전자</a></td>
<td><a href="#viewer" onclick="openDisclsViewer('20261204000898','')" title='단일판매ㆍ공급계약체결'>단일판매ㆍ공급계약체결</a></td></tr>
<tr><td class="first txc">20:10</td>
<td><a onclick="companysummary_open('99999'); return false;">기타</a></td>
<td><a onclick="openDisclsViewer('20261204000899','')" title='x'>x</a></td></tr>"""


def test_parse_kind():
    pref = wa.kind_prefixes(["005930.KS", "005935.KS", "000660.KS"])
    assert pref == {"00593": "005930.KS", "00066": "000660.KS"}           # preferred shares (…5) left out
    rows = wa.parse_kind(KIND, date(2026, 12, 4), pref)
    assert len(rows) == 1 and rows[0]["symbol"] == "005930.KS" and rows[0]["ts"] == "2026-12-04 20:12 KST"
    assert rows[0]["url"].endswith("acptno=20261204000898")


def test_parse_oslo_nordic_asx_cninfo():
    o = wa.parse_oslo({"data": {"messages": [{"messageId": 7, "title": "Q3 results", "issuerSign": "EQNR",
                                              "publishedTime": "2026-12-04T22:07:04.551Z", "category": [{"category_en": "INSIDE INFORMATION"}]}]}})
    assert o[0]["symbol"] == "EQNR.OL" and o[0]["day"] == "2026-12-04" and o[0]["category"] == "INSIDE INFORMATION"
    names = wa.nordic_names([{"symbol": "VOLV-B.ST", "name": "AB Volvo (publ)"}, {"symbol": "VOLV-A.ST", "name": "AB Volvo (publ)"},
                             {"symbol": "SAP.DE", "name": "SAP SE"}])
    n = wa.parse_nordic([{"disclosureId": 1, "company": "AB Volvo", "releaseTime": "2026-12-04 08:00:00", "headline": "Volvo Q3",
                          "cnsCategory": "Inside information", "messageUrl": "u"},
                         {"disclosureId": 2, "company": "Unknown AB", "releaseTime": "2026-12-04 08:00:00", "headline": "x"}], names)
    assert [r["symbol"] for r in n] == ["VOLV-B.ST"]
    a = wa.parse_asx([{"symbol": "BHP", "date": "2026-12-03T02:27:48.000Z", "headline": "BHP approves Vicuna", "documentKey": "k",
                       "announcementTypes": ["Progress Report"], "isPriceSensitive": True},
                      {"symbol": "ZZZ", "date": "2026-12-03T02:27:48.000Z", "headline": "x", "documentKey": "z"}], {"BHP.AX"})
    assert len(a) == 1 and a[0]["sensitive"] and a[0]["day"] == "2026-12-03" and a[0]["ts"].endswith("AEST")
    c = wa.parse_cninfo({"announcements": [{"announcementId": "9", "announcementTime": 1796400000000,
                                            "announcementTitle": "工商银行<em>H股</em>公告", "adjunctUrl": "finalpage/x.pdf"}]}, "601398.SS")
    assert c[0]["title"] == "工商银行H股公告" and c[0]["url"] == "http://static.cninfo.com.cn/finalpage/x.pdf"


@pytest.fixture
def dbs(tmp_path):
    cons = tmp_path / "c.sqlite"
    c = cs._conn(cons)
    with c:
        c.executemany("INSERT INTO stocks (symbol, name, country, region, sector) VALUES (?,?,?,?,?)", [
            ("7203.T", "Toyota Motor", "JP", "Asia-Pacific", "Consumer Discretionary"),
            ("SHEL.L", "Shell plc", "GB", "Europe", "Energy"), ("AAPL", "Apple", "US", "Americas", "Information Technology")])
    c.close()
    return tmp_path / "w.sqlite", cons


def _store(db, rows):
    c = wa._conn(db)
    with c:
        for src, r in rows:
            wa._save(c, src, [r])
    c.close()


def test_feed_reactions_and_coverage(dbs):
    db, cons = dbs
    _store(db, [
        ("tdnet", {"id": "a", "symbol": "7203.T", "day": "2026-12-03", "ts": "2026-12-03 15:30 JST", "title": "業績予想の修正に関するお知らせ"}),
        ("rns", {"id": "b", "symbol": "SHEL.L", "day": "2026-12-04", "ts": "2026-12-04 07:00 UK", "title": "Transaction in Own Shares",
                 "category": "RNS"}),
        ("rns", {"id": "c", "symbol": "SHEL.L", "day": "2026-10-01", "ts": "2026-10-01 07:00 UK", "title": "Profit warning"}),
    ])
    days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"]
    prices = {"7203.T": list(zip(days, [100, 100, 110, 112, 115])), "^N225": list(zip(days, [1000] * 5))}
    from api.marketdata import security
    orig = security.home_benchmark
    security.home_benchmark = lambda s: "^N225"
    try:
        rx = wa.compute_reactions(today=date(2026, 12, 8), db=db, prices=prices)
    finally:
        security.home_benchmark = orig
    assert rx["computed"] == 1                                            # only the notable one (guidance)
    f = wa.feed(days=14, today=date(2026, 12, 8), db=db, cons_db=cons)
    assert [r["id"] for r in f["rows"]] == ["a"]                          # buyback isn't notable; October is outside the window
    r = f["rows"][0]
    assert r["kind"] == "guidance" and r["name"] == "Toyota Motor" and r["lang"] == "ja"
    assert r["reaction"]["excess_return"] == pytest.approx(0.12) and r["reaction"]["window_complete"]
    assert f["biggest_moves"][0]["id"] == "a"
    everything = wa.feed(days=14, notable=False, today=date(2026, 12, 8), db=db, cons_db=cons)
    assert [r["id"] for r in everything["rows"]] == ["b", "a"]            # newest first
    assert wa.feed(kind="buyback", region="Europe", days=14, today=date(2026, 12, 8), db=db, cons_db=cons)["count"] == 1
    assert wa.feed(symbol="shel.l", days=90, today=date(2026, 12, 8), db=db, cons_db=cons)["count"] == 2
    cov = {c["source"]: c for c in f["coverage"]}
    assert cov["tdnet"]["stocks"] == 1 and cov["tdnet"]["announcements"] == 1 and cov["kind"]["stocks"] == 0
    with pytest.raises(ValueError):
        wa.feed(kind="gossip", db=db, cons_db=cons)
    with pytest.raises(LookupError):
        wa.feed(db=db.parent / "none.sqlite", cons_db=cons)


def test_reclassify_updates_old_rows(dbs):
    db, _ = dbs
    _store(db, [("rns", {"id": "x", "symbol": "SHEL.L", "day": "2026-12-04", "title": "Transaction in Own Shares"})])
    c = wa._conn(db)
    with c:
        c.execute("UPDATE ann SET kind = 'other'")
    c.close()
    assert wa.reclassify(db) == 1
    c = wa._conn(db)
    assert c.execute("SELECT kind FROM ann").fetchone()["kind"] == "buyback"
    c.close()


def test_day_source_marks_complete_days_and_skips_them(dbs, monkeypatch):
    db, _ = dbs
    monkeypatch.setattr(wa, "WINDOW_DAYS", 3)
    monkeypatch.setattr(wa, "_complete", lambda d, tz: d < date(2026, 12, 3))   # "now" is the evening of the 4th
    calls = []

    def reader(d):
        calls.append(d)
        return [{"id": f"t{d}", "symbol": "7203.T", "day": d.isoformat(), "title": "決算短信"}]
    today = date(2026, 12, 4)                                              # Friday: Tue–Fri in the window
    rep = wa._run_day_source("tdnet", reader, {"7203.T"}, today, db)
    assert rep["days"] == 4 and rep["saved"] == 4
    calls.clear()
    wa._run_day_source("tdnet", reader, {"7203.T"}, today, db)
    assert calls == [date(2026, 12, 4), date(2026, 12, 3)]                    # finished days aren't read again


def test_director_dealings_notable_only_with_a_direction(dbs):
    db, cons = dbs
    _store(db, [("rns", {"id": "p", "symbol": "SHEL.L", "day": "2026-12-04", "title": "Director/PDMR Shareholding"}),
                ("rns", {"id": "q", "symbol": "SHEL.L", "day": "2026-12-04", "title": "Director/PDMR Shareholding - purchase of shares"})])
    f = wa.feed(days=14, today=date(2026, 12, 8), db=db, cons_db=cons)
    assert [r["id"] for r in f["rows"]] == ["q"] and f["rows"][0]["direction"] == "buy"
    assert f["kind_counts"]["insider"] == 2
