"""Sanctions screening (api/sanctions.py) and personal-trading pre-clearance (api/personal_trading.py)."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest

from api import personal_trading as pt
from api import restricted_list as rl
from api import sanctions as sx
from api.tests.test_oms_http import env  # noqa: F401

SDN = (b'100,"BAD BANK PJSC",-0- ,"RUSSIA-EO14024",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,"Equity Ticker BADB RU; Website x."\n'
       b'101,"SMITH, John","individual","SDGT",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- \n'
       b'102,"OCEAN STAR","vessel","IRAN",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- \n'
       + b"".join(f'{200 + i},"FILLER ENTITY {i} LTD",-0- ,"SDGT",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- \n'.encode() for i in range(120)))
ALT = b'100,1,"aka","BADBANK HOLDINGS",-0- \n'
CONS = (b'500,"CHINA SPACE TELECOM CORPORATION LIMITED",-0- ,"CMIC-EO13959",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,'
        b'"Equity Ticker CSTX US; alt. Equity Ticker 0999 HK; alt. Equity Ticker 601999  CN."\n'
        b'501,"NORTHERN OIL OJSC",-0- ,"UKRAINE-EO13662",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,"Equity Ticker NOIL RU"\n')
CONS_ALT = b'500,2,"aka","CHINA SPACE TELECOM",-0- \n'


@pytest.fixture()
def lists(tmp_path, monkeypatch):
    monkeypatch.setattr(sx, "DIR", tmp_path / "ofac")
    sx._mem.update(mtime=None, data=None)

    class R:
        def __init__(self, c, url):
            self.content, self.url = c, url
    files = {"SDN.CSV": SDN, "ALT.CSV": ALT, "CONS_PRIM.CSV": CONS, "CONS_ALT.CSV": CONS_ALT}
    meta = sx.refresh(get=lambda url: R(files[url.rsplit("/", 1)[1]], f"https://x/Published/a/2026-11-20/b/{url.rsplit('/', 1)[1]}"))
    assert meta["published"] == "2026-11-20" and meta["entities"] == 123            # individuals and vessels left out
    yield
    sx._mem.update(mtime=None, data=None)


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    for m in (sx, pt, rl):
        m._ready.clear()
    yield path
    for m in (sx, pt, rl):
        m._ready.clear()


def test_forms_and_names():
    assert sx.symbol_forms("0999.HK") >= {"0999 HK", "999 HK"} and "CSTX US" in sx.symbol_forms("CSTX")
    assert "601999 CN" in sx.symbol_forms("601999.SS") and "BRK.B US" in sx.symbol_forms("BRK.B")
    assert sx.norm("China Space Telecom Corp., Ltd.") == sx.norm("CHINA SPACE TELECOM CORPORATION LIMITED") == "CHINA SPACE TELECOM"
    assert sx.tickers_in("Equity Ticker 603019CN; Equity Ticker ROSB; Equity Ticker CHA US") == {"603019 CN", "ROSB *", "CHA US"}


def test_screen_decisions(lists, fund_db):
    sdn = sx.screen("BADB.ME", "SELL")
    assert sdn["decision"] == "BLOCK" and "SDN" in sdn["reasons"][0]                 # no dealings, even selling
    assert sx.screen("CSTX", "BUY")["decision"] == "BLOCK"                            # CMIC: no buying
    sell = sx.screen("0999.HK", "SELL")
    assert sell["decision"] == "WARN" and "divesting" in sell["reasons"][0]
    assert sx.screen("601999.SS", "BUY")["decision"] == "BLOCK"
    assert sx.screen("NOIL.ME", "BUY")["decision"] == "WARN"                           # sectoral, not a ban
    assert sx.screen("AAPL", "BUY", "Apple Inc.")["decision"] == "PASS"
    name = sx.screen("BBH.L", "BUY", "BadBank Holdings plc")                          # an alias, by name
    assert name["decision"] == "BLOCK" and name["matches"][0]["kind"] == "name" and "possible match" in name["reasons"][0]
    sx.clear("BBH.L", name["matches"][0]["entity"], "Different issuer: UK retail bank, LEI checked", "cco")
    assert sx.screen("BBH.L", "BUY", "BadBank Holdings plc")["decision"] == "PASS"
    later = date.today() + timedelta(days=sx.CLEAR_DAYS + 1)
    assert sx.screen("BBH.L", "BUY", "BadBank Holdings plc", today=later)["decision"] == "BLOCK"   # clearance expired
    with pytest.raises(ValueError, match="10 characters"):
        sx.clear("BBH.L", "SDN:100", "fine", "cco")


def test_not_loaded_says_so(tmp_path, monkeypatch, fund_db):
    monkeypatch.setattr(sx, "DIR", tmp_path / "none")
    sx._mem.update(mtime=None, data=None)
    out = sx.screen("CSTX", "BUY")
    assert out["decision"] == "WARN" and "not loaded" in out["reasons"][0]
    assert sx.status()["loaded"] is False


def test_pretrade_blocks_a_cmic_buy(lists, fund_db, monkeypatch):
    from api import fund_store, portfolio_store
    from api.handlers import market_handler
    from api.marketdata import core
    from api.routers import fund as fr

    async def closes(sym):
        return [100.0, 101.0]

    async def state(raw, settings, include_liquidity=False):
        return {"nav": 1e6, "metrics": {}, "positions": []}
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)
    monkeypatch.setattr(fr, "_book_state", state)
    monkeypatch.setattr(fund_store, "get_settings", lambda: {})
    monkeypatch.setattr(fund_store, "get_book_limits", lambda: {})
    monkeypatch.setattr(fund_store, "get_limit_overrides", lambda: {})
    monkeypatch.setattr(portfolio_store, "list_positions", lambda b=None: [])
    monkeypatch.setattr(fr, "_pretrade_result", lambda *a: {"decision": "PASS", "checks": [], "reasons": []})
    monkeypatch.setattr(core, "_info", lambda s: {"longName": {"AAPL": "Apple Inc."}.get(s, "Something Else")})
    buy = asyncio.run(fr._run_pretrade("CSTX", 10, "Macro"))
    assert buy["decision"] == "BLOCK" and buy["reasons"][0].startswith("sanctions:") and buy["sanctions"]["loaded"]
    sell = asyncio.run(fr._run_pretrade("CSTX", -10, "Macro"))
    assert sell["decision"] == "WARN"
    assert asyncio.run(fr._run_pretrade("AAPL", 10, "Macro"))["decision"] == "PASS"


def test_personal_checks_and_flow(lists, fund_db):
    rl.add("restricted", "XOM", "MNPI", "cco")
    rl.add("watch", "NVDA", "unusual flow", "cco")
    denied = pt.request("ana", "XOM", "BUY", 10, checks=pt.assess("ana", "XOM", "BUY"))
    assert denied["status"] == "denied" and denied["decided_by"] == "automatic" and "restricted" in denied["decision_note"]
    sc = sx.screen("CSTX", "BUY")
    assert pt.request("ana", "CSTX", "BUY", 5, checks=pt.assess("ana", "CSTX", "BUY", sanctions_result=sc))["status"] == "denied"
    today = date.today()
    ck = pt.assess("ana", "NVDA", "BUY", fund_trades=[{"symbol": "NVDA", "ts": (today - timedelta(days=2)).isoformat()}],
                   positions=[{"symbol": "NVDA", "quantity": 300}], working=[{"symbol": "NVDA"}])
    assert len(ck["flags"]) == 3 and ck["compliance_flags"] == ["on the fund's watch list"] and ck["deny"] is None
    r = pt.request("ana", "NVDA", "BUY", 20, checks=ck)
    assert r["status"] == "pending" and "compliance_flags" not in r                    # the watch list stays hidden
    assert pt.queue("pending")[0]["compliance_flags"] == ["on the fund's watch list"]
    with pytest.raises(PermissionError):
        pt.decide(r["id"], True, "", "ana")
    with pytest.raises(ValueError, match="reason"):
        pt.decide(r["id"], False, "", "cco")
    ok = pt.decide(r["id"], True, "fund flat by then", "cco", today=date(2026, 11, 27))       # a Friday
    assert ok["status"] == "approved" and ok["valid_until"] == "2026-11-30"                    # → Monday
    with pytest.raises(PermissionError):
        pt.report(r["id"], "bob", 20, 180.0, "2026-11-27")
    late = pt.report(r["id"], "ana", 20, 180.0, "2026-12-01")
    assert late["late"] is True
    # a sale within 30 days of the person's own cleared buy is flagged
    other = pt.request("ana", "AAPL", "BUY", 5, checks={"deny": None, "flags": [], "compliance_flags": []})
    pt.decide(other["id"], True, "", "cco")
    pt.report(other["id"], "ana", 5, 200.0, date.today().isoformat())
    assert any("holding period" in f for f in pt.assess("ana", "AAPL", "SELL")["flags"])
    assert not any("holding period" in f for f in pt.assess("ana", "MSFT", "SELL")["flags"])


def test_routes(env, lists):                                               # noqa: F811
    c, _ = env
    for m in (sx, pt):
        m._ready.clear()
    st = c["analyst"].get("/api/v1/compliance/sanctions").json()
    assert st["loaded"] and st["published"] == "2026-11-20" and "clearances" not in st
    assert "clearances" in c["risk"].get("/api/v1/compliance/sanctions").json()
    assert c["analyst"].get("/api/v1/compliance/sanctions/check?symbol=CSTX").json()["decision"] == "BLOCK"
    assert c["analyst"].post("/api/v1/compliance/sanctions/clear", json={"symbol": "CSTX", "entity": "NON-SDN:500",
                                                                        "note": "x" * 20}).status_code == 403
    assert c["risk"].post("/api/v1/compliance/sanctions/clear", json={"symbol": "CSTX", "entity": "NON-SDN:500",
                                                                     "note": "x" * 20}).status_code == 400   # ticker: certain
    r = c["analyst"].post("/api/v1/compliance/personal", json={"symbol": "MSFT", "side": "BUY", "quantity": 10})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    pid = r.json()["id"]
    assert c["analyst"].get("/api/v1/compliance/personal/queue").status_code == 403
    assert c["risk"].get("/api/v1/compliance/personal/queue").json()["requests"][0]["id"] == pid
    assert c["risk"].post(f"/api/v1/compliance/personal/{pid}/decide", json={"approve": True}).json()["status"] == "approved"
    rep = c["analyst"].post(f"/api/v1/compliance/personal/{pid}/report", json={"quantity": 10, "price": 400.0,
                                                                              "executed_on": date.today().isoformat()})
    assert rep.status_code == 200 and rep.json()["late"] is False
    assert c["analyst"].get("/api/v1/compliance/personal/mine").json()["requests"][0]["executed_qty"] == 10


UK_CSV = ("Report Date: 26-Nov-2026\n"
          "Last Updated,Unique ID,OFSI Group ID,UN Reference Number,Name 6,Name 1,Name 2,Name 3,Name 4,Name 5,Name type,Alias strength,"
          "Title,Name non-latin script,Non-latin script type,Non-latin script language,Regime Name,Designation Type,Designation source,"
          "Sanctions Imposed\n"
          + "".join(f'01/01/2026,RUS{i:04d},,,FILLER UK ENTITY {i} LLC,,,,,,Primary Name,,,,,,The Russia (Sanctions) (EU Exit) Regulations 2019,'
                    f'Entity,UK,Asset freeze\n' for i in range(110))
          + '01/01/2026,RUS9999,,,NORTHERN STAR METALS JSC,,,,,,Primary Name,,,,,,The Russia (Sanctions) (EU Exit) Regulations 2019,Entity,UK,Asset freeze\n'
          + '01/01/2026,RUS9999,,,NORDSTAR METAL HOLDINGS,,,,,,Alias,Good,,,,,The Russia (Sanctions) (EU Exit) Regulations 2019,Entity,UK,Asset freeze\n'
          + '01/01/2026,RUS8888,,,,IVAN,,,,PETROV,Primary Name,,,,,,The Russia (Sanctions) (EU Exit) Regulations 2019,Individual,UK,Asset freeze\n').encode()


def test_uk_list_parse_screen_and_independent_refresh(tmp_path, monkeypatch, fund_db):
    uk = sx.parse_uk(UK_CSV)
    assert uk["published"] == "2026-11-26" and len(uk["entities"]) == 111                 # entities only, aliases folded in
    nsm = next(e for e in uk["entities"] if e["id"] == "UK:RUS9999")
    assert nsm["name"] == "NORTHERN STAR METALS JSC" and nsm["aliases"] == ["NORDSTAR METAL HOLDINGS"]
    monkeypatch.setattr(sx, "DIR", tmp_path / "ofac2")
    sx._mem.update(mtime=None, data=None)

    class R:
        def __init__(self, c, url):
            self.content, self.url = c, url
    ofac = {"SDN.CSV": SDN, "ALT.CSV": ALT, "CONS_PRIM.CSV": CONS, "CONS_ALT.CSV": CONS_ALT}

    def get_all(url):
        return R(UK_CSV if url == sx.UK_URL else ofac[url.rsplit("/", 1)[1]], f"https://x/2026-11-20/{url.rsplit('/', 1)[1]}")
    meta = sx.refresh(get=get_all)
    assert meta["sources"]["UK"]["entities"] == 111 and meta["sources"]["OFAC"]["entities"] == 123 and meta["entities"] == 234
    hit = sx.screen("NSM.L", "BUY", "Northern Star Metals")
    assert hit["decision"] == "BLOCK" and hit["matches"][0]["list"] == "UK" and "UK Sanctions List" in hit["reasons"][0]
    assert sx.screen("NMH.L", "SELL", "Nordstar Metal Holdings plc")["decision"] == "BLOCK"     # by alias, selling too
    assert sx.screen("NSMX.L", "BUY", "NSM Holdings")["decision"] == "PASS"                     # too short a name to match safely

    def uk_down(url):
        if url == sx.UK_URL:
            raise RuntimeError("FCDO site down")
        return get_all(url)
    meta2 = sx.refresh(get=uk_down)                                                        # the UK list is kept
    assert "not refreshed" in meta2["sources"]["UK"]["error"] and meta2["sources"]["UK"]["published"] == "2026-11-26"
    assert sx.screen("NSM.L", "BUY", "Northern Star Metals")["decision"] == "BLOCK"
    sx._mem.update(mtime=None, data=None)
