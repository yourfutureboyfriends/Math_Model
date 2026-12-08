"""IBKR link: ticker mapping, Flex parsing, account pinning, reconciliation and the import guard (no network)."""
import xml.etree.ElementTree as ET

import pytest

FLEX = """<FlexQueryResponse queryName="bifs" type="AF"><FlexStatements count="1">
<FlexStatement accountId="DU1234567" fromDate="20261023" toDate="20261023" whenGenerated="20261026;080000">
<OpenPositions>
 <OpenPosition accountId="DU1234567" symbol="AZN" conid="1" assetCategory="STK" listingExchange="LSE" currency="GBP"
   position="25" markPrice="128.24" costBasisPrice="120.10" positionValue="3206" levelOfDetail="SUMMARY" reportDate="20261023"/>
 <OpenPosition accountId="DU1234567" symbol="BRK B" conid="2" assetCategory="STK" listingExchange="NYSE" currency="USD"
   position="10" markPrice="480" costBasisPrice="450" positionValue="4800" levelOfDetail="SUMMARY"/>
 <OpenPosition accountId="DU1234567" symbol="BRK B" conid="2" assetCategory="STK" listingExchange="NYSE" currency="USD"
   position="10" markPrice="480" levelOfDetail="LOT"/>
</OpenPositions>
<Trades><Trade symbol="AZN" listingExchange="LSE" currency="GBP" buySell="BUY" quantity="25" tradePrice="120.10"
   ibCommission="-3" tradeDate="20261020" tradeID="9"/></Trades>
<CashReport><CashReportCurrency currency="BASE_SUMMARY" endingCash="91234.5" endingSettledCash="91234.5"/></CashReport>
</FlexStatement></FlexStatements></FlexQueryResponse>"""


def test_ticker_mapping():
    from api.brokerage import ibkr
    assert ibkr.to_yahoo("AZN", "LSE", "GBP") == "AZN.L"
    assert ibkr.to_yahoo("BRK B", "NYSE", "USD") == "BRK-B"
    assert ibkr.to_yahoo("SAP", "IBIS", "EUR") == "SAP.DE"
    assert ibkr.to_yahoo("ULVR", None, "GBP") == "ULVR.L"


def test_parse_flex_summary_rows_only():
    from api.brokerage import ibkr
    d = ibkr.parse_flex(ET.fromstring(FLEX))
    assert d["accounts"][0]["account_id"] == "DU1234567"
    assert [(p["symbol"], p["quantity"]) for p in d["positions"]] == [("AZN", 25.0), ("BRK B", 10.0)]   # LOT row skipped
    assert d["trades"][0]["commission"] == -3 and d["cash"][0]["ending_cash"] == 91234.5


def test_account_pin_refuses_other_accounts(monkeypatch):
    from api.brokerage import ibkr
    monkeypatch.setenv("IBKR_BIFS_ACCOUNT_ID", "DU9999999")
    monkeypatch.setattr(ibkr, "gateway_status", lambda f: {"authenticated": False})
    monkeypatch.setattr(ibkr, "flex_statement", lambda f: ET.fromstring(FLEX))
    with pytest.raises(PermissionError):
        ibkr.broker_snapshot("bifs")
    monkeypatch.setenv("IBKR_BIFS_ACCOUNT_ID", "DU1234567")
    assert ibkr.broker_snapshot("bifs")["source"] == "flex"


def test_reconcile_positions():
    from api.brokerage import ibkr
    d = ibkr.parse_flex(ET.fromstring(FLEX))
    mine = [{"symbol": "AZN.L", "quantity": 25, "broker_contract_id": "1", "broker_account": "DU1234567"},
            {"symbol": "ULVR.L", "quantity": 5, "broker_contract_id": "77", "broker_account": "DU1234567"}]
    r = ibkr.reconcile_positions(mine, d["positions"], "DU1234567")
    st = {x["conid"]: x["status"] for x in r["rows"]}
    assert st == {"1": "match", "2": "broker_only", "77": "platform_only"} and not r["ok"]
    azn = next(x for x in r["rows"] if x["conid"] == "1")
    assert (azn["exchange"], azn["currency"], azn["asset_class"]) == ("LSE", "GBP", "STK")


def test_reconcile_never_matches_ticker_only_rows_and_scopes_by_account():
    """A position without a contract id is not matched by its converted ticker: it is reported unmapped with its
    candidate contracts. A position pinned to another account is left out of this account's reconciliation."""
    from api.brokerage import ibkr
    d = ibkr.parse_flex(ET.fromstring(FLEX))
    mine = [{"symbol": "AZN.L", "quantity": 25}, {"symbol": "BRK-B", "quantity": 10, "broker_contract_id": "2",
                                                  "broker_account": "U999"}]
    r = ibkr.reconcile_positions(mine, d["positions"], "DU1234567")
    rows = {x["ticker"]: x for x in r["rows"]}
    assert rows["AZN.L"]["status"] == "unmapped" and rows["AZN.L"]["candidates"][0]["conid"] == "1"
    assert rows["BRK-B"]["status"] == "broker_only" and r["other_account"][0]["account"] == "U999"
    assert not r["ok"]


def test_mapping_proposals_and_validation_never_merge_ambiguity():
    from api.brokerage import ibkr
    broker = [{"symbol": "AZN", "conid": "1", "asset_class": "STK", "exchange": "LSE", "currency": "GBP", "quantity": 25},
              {"symbol": "SHEL", "conid": "10", "asset_class": "STK", "exchange": "LSE", "currency": "GBP", "quantity": 5},
              {"symbol": "SHEL", "conid": "11", "asset_class": "STK", "exchange": "LSEIOB1", "currency": "USD", "quantity": 5},
              {"symbol": "VOD", "conid": "20", "asset_class": "OPT", "exchange": "LSE", "currency": "GBP", "quantity": 1}]
    mine = [{"id": 1, "symbol": "AZN.L", "quantity": 25, "book": "IBKR"}, {"id": 2, "symbol": "SHEL.L", "quantity": 10, "book": "IBKR"},
            {"id": 3, "symbol": "VOD.L", "quantity": 1, "book": "IBKR"}, {"id": 4, "symbol": "MSFT", "quantity": 1, "book": "IBKR"}]
    st = {p["symbol"]: p["status"] for p in ibkr.propose_mappings(mine, broker, "DU1")}
    assert st == {"AZN.L": "proposed", "SHEL.L": "ambiguous", "VOD.L": "conflict", "MSFT": "no_candidate"}
    assert not ibkr.validate_mapping([{"position_id": 3, "conid": "20"}], mine, broker, "DU1")["ok"]        # asset class
    assert not ibkr.validate_mapping([{"position_id": 1, "conid": "10"}], mine, broker, "DU1")["ok"]        # not a candidate
    v = ibkr.validate_mapping([{"position_id": 1, "conid": "1"}, {"position_id": 2, "conid": "10"}], mine, broker, "DU1")
    assert v["ok"] and {r["conid"] for r in v["rows"]} == {"1", "10"} and v["rows"][0]["price_unit"] == "GBp"
    assert not ibkr.validate_mapping([], mine, broker, "DU1")["ok"]


def test_gateway_must_be_local(monkeypatch):
    from api.brokerage import ibkr
    monkeypatch.setenv("IBKR_GATEWAY_URL", "https://example.com:5000")
    assert ibkr.config("bifs")["gateway_local"] is False
    with pytest.raises(RuntimeError):
        ibkr._gw("bifs", "iserver/auth/status")


def test_import_needs_confirm_and_capability(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api import funds, positions
    from api.brokerage import ibkr
    from api.core import accounts
    path = str(tmp_path / "d.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    monkeypatch.setattr(auth, "get_db_path", lambda: path)
    accounts.invalidate_cache(); accounts.migrate()
    for u in ("pm", "analyst"):
        accounts.set_password(u, f"Ibkr-{u}-Pass-2026!x")
    positions._bust()
    monkeypatch.setattr(ibkr, "broker_snapshot", lambda f, s="auto": {**ibkr.parse_flex(ET.fromstring(FLEX)), "source": "flex", "account_id": "DU1234567"})
    from api.marketdata import core
    monkeypatch.setattr(core, "quote", lambda s: {"price": 12824.0} if s == "AZN.L" else {"price": 480.0})
    from api.main import app
    c = {}
    for u in ("pm", "analyst"):
        c[u] = TestClient(app); c[u].headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user(u))}"
    assert c["analyst"].post("/api/v1/broker/ibkr/import", json={"confirm": True}).status_code == 403
    assert c["pm"].post("/api/v1/broker/ibkr/import", json={}).status_code == 400
    r = c["pm"].post("/api/v1/broker/ibkr/import", json={"confirm": True})
    assert r.status_code == 200, r.text
    rows = {p["symbol"]: p for p in r.json()["positions"]}
    assert rows["AZN.L"]["avg_cost"] == pytest.approx(12010.0) and rows["BRK-B"]["avg_cost"] == 450.0   # pounds → pence
    rec = c["pm"].post("/api/v1/broker/ibkr/reconcile").json()
    assert rec["ok"] and rec["matched"] == 2
    accounts.invalidate_cache(); positions._bust()


# ── staged import: completeness, identity, units, unknown cost ───────────────
def _snap(rows, sections=True):
    return {"source": "flex", "account_id": "DU1", "positions": rows,
            "sections": {"DU1": {"OpenPositions": sections}}}


def _row(**k):
    r = {"symbol": "AAPL", "conid": "265598", "asset_class": "STK", "exchange": "NASDAQ", "currency": "USD",
         "quantity": 10.0, "mark_price": 190.0, "cost_price": 150.0}
    r.update(k)
    return r


def test_stage_refuses_incomplete_or_unidentified_snapshots():
    from api.brokerage import ibkr
    assert not ibkr.stage_import(_snap([_row()], sections=False))["ok"]                 # no Open Positions section
    assert "contract id" in ibkr.stage_import(_snap([_row(conid=None)]))["problems"][0]
    st = ibkr.stage_import(_snap([_row(), _row(symbol="AAPL  261218C00200000", conid="9", asset_class="OPT")]))
    assert not st["ok"] and "not importable" in st["problems"][0]
    assert not ibkr.stage_import({"source": "gateway", "account_id": "DU1", "positions": [_row()], "complete": False})["ok"]


def test_stage_keeps_missing_cost_basis_unknown_and_checks_units():
    from api.brokerage import ibkr
    st = ibkr.stage_import(_snap([_row(cost_price=None)]))
    assert st["ok"] and st["rows"][0]["cost_basis_known"] == 0 and st["rows"][0]["avg_cost"] == 190.0
    lse = _row(symbol="AZN", exchange="LSE", currency="GBP", mark_price=128.24, cost_price=120.1)
    assert not ibkr.stage_import(_snap([lse]))["ok"]                                    # no price to confirm GBP vs GBp
    assert ibkr.stage_import(_snap([lse]), lambda t: 12824.0)["rows"][0]["avg_cost"] == pytest.approx(12010.0)
    assert not ibkr.stage_import(_snap([lse]), lambda t: 5000.0)["ok"]                  # contradicting price
    gbx = _row(symbol="AZN", exchange="LSE", currency="GBX", mark_price=12824, cost_price=12010)
    assert ibkr.stage_import(_snap([gbx]))["rows"][0]["avg_cost"] == 12010.0            # pence by metadata


def test_unknown_cost_basis_presents_no_pnl():
    from api.calculations.portfolio import enrich_position
    p = enrich_position({"symbol": "AAPL", "quantity": 10, "avg_cost": 190, "cost_basis_known": 0}, 200.0)
    assert p["market_value"] == 2000 and p["unrealized_pnl"] is None and p["cost_basis_known"] is False
    assert enrich_position({"symbol": "AAPL", "quantity": 10, "avg_cost": 190}, 200.0)["unrealized_pnl"] == 100


def test_import_refusal_and_failure_leave_the_book_unchanged(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api import funds, portfolio_store, positions
    from api.brokerage import ibkr
    from api.core import accounts
    path = str(tmp_path / "d.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    monkeypatch.setattr(auth, "get_db_path", lambda: path)
    accounts.invalidate_cache(); accounts.migrate()
    accounts.set_password("pm", "Ibkr-pm-Pass-2026!x")
    positions._bust()
    portfolio_store.add_position({"symbol": "MSFT", "quantity": 5, "avg_cost": 300, "book": "IBKR"})
    snap = {"value": _snap([_row(), _row(symbol="X", conid=None)])}
    monkeypatch.setattr(ibkr, "broker_snapshot", lambda f, s="auto": snap["value"])
    from api.main import app
    c = TestClient(app); c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('pm'))}"
    pv = c.post("/api/v1/broker/ibkr/import", json={"stage_only": True}).json()
    assert pv["applied"] is False and not pv["staged"]["ok"]
    r = c.post("/api/v1/broker/ibkr/import", json={"confirm": True})
    assert r.status_code == 409 and [p["symbol"] for p in portfolio_store.list_positions("IBKR")] == ["MSFT"]
    snap["value"] = _snap([_row()])
    from api.portfolio_store import _conn as real_conn
    import sqlite3

    class Boom(sqlite3.Connection):
        def execute(self, sql, *a):
            if sql.startswith("INSERT INTO broker_imports"):
                raise sqlite3.OperationalError("disk full")
            return super().execute(sql, *a)

    def conn():
        c_ = sqlite3.connect(path, timeout=5, factory=Boom)
        c_.row_factory = sqlite3.Row
        return c_
    import api.portfolio_store as ps
    monkeypatch.setattr(ps, "_conn", conn)
    with pytest.raises(sqlite3.OperationalError):
        c.post("/api/v1/broker/ibkr/import", json={"confirm": True})
    monkeypatch.setattr(ps, "_conn", real_conn)
    assert [p["symbol"] for p in portfolio_store.list_positions("IBKR")] == ["MSFT"]        # rolled back
    r = c.post("/api/v1/broker/ibkr/import", json={"confirm": True})
    assert r.status_code == 200 and [p["symbol"] for p in portfolio_store.list_positions("IBKR")] == ["AAPL"]
    accounts.invalidate_cache(); positions._bust()


def test_mapping_apply_is_validated_and_identity_survives_trading(tmp_path, monkeypatch):
    """Mapping changes nothing until every selection validates; once applied, the contract identity (conid, account,
    exchange, currency, price unit) stays on the position through fills, and reconciliation matches by conid."""
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api import blotter_store, funds, portfolio_store, positions
    from api.brokerage import ibkr
    from api.core import accounts
    path = str(tmp_path / "d.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    monkeypatch.setattr(auth, "get_db_path", lambda: path)
    accounts.invalidate_cache(); accounts.migrate()
    accounts.set_password("pm", "Ibkr-pm-Pass-2026!x")
    positions._bust()
    old = portfolio_store.add_position({"symbol": "AZN.L", "quantity": 25, "avg_cost": 12010, "book": "Legacy"})
    snap = {**ibkr.parse_flex(ET.fromstring(FLEX)), "source": "flex", "account_id": "DU1234567"}
    monkeypatch.setattr(ibkr, "broker_snapshot", lambda f, s="auto": snap)
    from api.main import app
    c = TestClient(app); c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('pm'))}"
    m = c.get("/api/v1/broker/ibkr/mapping").json()
    assert [r["status"] for r in m["rows"]] == ["proposed"]
    bad = c.post("/api/v1/broker/ibkr/mapping/apply", json={"confirm": True, "selections": [{"position_id": old["id"], "conid": "2"}]})
    assert bad.status_code == 409 and portfolio_store.list_positions("Legacy")[0]["broker_contract_id"] is None
    ok = c.post("/api/v1/broker/ibkr/mapping/apply", json={"confirm": True, "selections": [{"position_id": old["id"], "conid": "1"}]})
    assert ok.status_code == 200, ok.text
    p = portfolio_store.list_positions("Legacy")[0]
    assert (p["broker_contract_id"], p["broker_account"], p["contract_exchange"], p["contract_currency"], p["price_unit"],
            p["quantity"], p["avg_cost"]) == ("1", "DU1234567", "LSE", "GBP", "GBp", 25, 12010)
    blotter_store.init_db()
    blotter_store.book_fill("Legacy", "AZN.L", 5, 12500.0, 0.0, "pm")         # identity survives a fill
    p = portfolio_store.list_positions("Legacy")[0]
    assert p["broker_contract_id"] == "1" and p["price_unit"] == "GBp" and p["quantity"] == 30
    rec = c.post("/api/v1/broker/ibkr/reconcile").json()
    row = next(r for r in rec["rows"] if r["conid"] == "1")
    assert row["status"] == "quantity_break" and row["platform"] == 30 and row["broker"] == 25
    accounts.invalidate_cache(); positions._bust()
