"""Phase 3 tests: multi-asset accounting & external PB/admin recon, multi-asset EMS/algos/locates/TCA,
regulatory filings (Annex IV derivatives+XML, Form PF, CPO-PQR, 13F, EMIR/MiFIR, MAR surveillance,
LP KYC/AML gate, fail-closed sanctions), and Prometheus/paging observability."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace
import pytest


def test_multi_asset_accounting_accruals_flow_ledger_and_recon(tmp_path, monkeypatch):
    from api import funds, governance, governance_reports, multi_asset_accounting as maa, portfolio_store

    db = str(tmp_path / "fund.db")
    monkeypatch.setattr(funds, "db_path", lambda *a, **k: db)
    monkeypatch.setattr(portfolio_store, "_db_path", lambda: db)
    maa._ready.clear()
    governance.init_db()

    # 1. Immutable capital_flow_ledger + TWR integration
    f1 = maa.record_capital_flow("2026-12-01", "subscription", 1_000_000.0, "USD", investor_ref="LP-1", recorded_by="ops")
    assert f1["amount_base"] == 1_000_000.0
    assert maa.get_cash_balances()["USD"] == 1_000_000.0
    assert governance_reports._flows() == {"2026-12-01": 1_000_000.0}
    with pytest.raises(sqlite3.IntegrityError):
        with maa._conn() as c:
            c.execute("DELETE FROM capital_flow_ledger")

    # 2. Futures variation margin cash sweep
    vm = maa.sweep_futures_variation_margin(
        "2026-12-02",
        [{"symbol": "ES_H27", "asset_class": "future", "quantity": 4, "multiplier": 50.0,
          "prev_settle_price": 6000.0, "settle_price": 6025.0, "currency": "USD"}],
    )
    assert vm["total_vm_base"] == 5000.0
    assert maa.get_cash_balances()["USD"] == 1_005_000.0

    # 3. Bond accrued interest + dividend/coupon with WHT
    ai = maa.bond_accrued_interest(100.0, 0.05, days_since_last_coupon=90, day_count="ACT/365")
    assert ai["accrued_interest"] == pytest.approx(100.0 * 0.05 * 90 / 365.0, rel=1e-4)
    dist = maa.record_distribution("2026-12-02", "dividend", "ASML.AS", 100, 2.0, currency="EUR",
                                   withholding_tax_rate=0.15, fx_rate_to_base=1.10)
    assert dist["net_local"] == 170.0
    assert maa.get_cash_balances()["EUR"] == 170.0

    # 4. Daily financing & expense accruals
    acc = maa.accrue_daily_financing_and_expenses(
        "2026-12-02",
        cash_rates_by_ccy={"USD": 0.045, "EUR": 0.025},
        short_positions=[{"symbol": "HYG", "quantity": -1000, "market_value": -75_000.0, "borrow_rate_annual": 0.01}],
        fx_to_base={"USD": 1.0, "EUR": 1.10},
        repo_borrow_base=100_000.0, repo_rate_annual=0.05, annual_fund_expenses_base=36_500.0,
    )
    assert acc["cash_interest_base"] > 0
    assert acc["short_borrow_base"] < 0
    assert acc["fund_expenses_base"] == pytest.approx(-100.0)

    # 5. External PB/FCM/Admin recon: clean pass then break triggers halt
    clean = maa.reconcile_external_statement(
        "2026-12-02", "PrimeBrokerA",
        internal_positions=[{"symbol": "SPY", "broker_contract_id": "756733", "quantity": 100}],
        external_positions=[{"symbol": "SPY", "broker_contract_id": "756733", "quantity": 100}],
        internal_cash={"USD": 1_000_000.0}, external_cash={"USD": 1_000_000.0},
        internal_nav=1_050_000.0, external_nav=1_050_100.0, halt_on_break=True,
    )
    assert clean["ok"] is True and clean["halted"] is False

    broken = maa.reconcile_external_statement(
        "2026-12-03", "PrimeBrokerA",
        internal_positions=[{"symbol": "SPY", "broker_contract_id": "756733", "quantity": 100}],
        external_positions=[{"symbol": "SPY", "broker_contract_id": "756733", "quantity": 95}],
        internal_cash={"USD": 1_000_000.0}, external_cash={"USD": 990_000.0},
        internal_nav=1_050_000.0, external_nav=1_040_000.0, halt_on_break=True,
    )
    assert broken["ok"] is False and broken["breaks_count"] == 3 and broken["halted"] is True
    assert governance.active_halt()["kind"] == "reconciliation_break"


def test_multi_asset_ems_algos_locates_block_allocation_and_tca():
    from api.oms.instruments import build_contract
    from api.oms import multi_asset_ems as ems

    # 1. Parameterized algos
    algo = ems.AlgoSpec(algorithm="POV", start_time="14:30", end_time="20:00", max_participation=0.10, urgency="passive")
    assert algo.validate() == []
    tags = algo.to_fix_tags()
    assert tags["TargetStrategy"] == "POV" and tags["ParticipationRate"] == 0.10
    assert ems.AlgoSpec(algorithm="POV").validate()  # missing max_participation

    # 2. Multi-asset adapter refuses live while LIVE_ENABLED=False
    adapter = ems.MultiAssetExecutionAdapter(name="IBKR_FIX", protocol="FIX_4.4")
    fut = build_contract("ZN", "future", expiry="2027-03-19", multiplier=1000.0)
    msg = adapter.build_new_order_single("MM-1-1-1", fut, "BUY", 10, limit_price=110.5, algo=algo, mode="broker_paper")
    assert msg["SecurityType"] == "FUT" and msg["MaturityMonthYear"] == "202703"
    with pytest.raises(RuntimeError, match="Live execution is disabled"):
        adapter.build_new_order_single("MM-1-1-2", fut, "BUY", 10, mode="live")

    # 3. Fail-closed short-sale locate
    ems.register_locate_provider(None)
    deny = ems.verify_short_locate("AAPL", "SELL", 100, current_qty=0.0, asset_class="equity")
    assert deny["required"] is True and deny["approved"] is False

    class _MockLocate:
        name = "pb_locate"
        def locate(self, symbol, qty, account):
            return {"approved": True, "locate_id": "LOC-999", "located_qty": qty, "borrow_rate_bps": 45.0}

    ems.register_locate_provider(_MockLocate())
    try:
        ok = ems.verify_short_locate("AAPL", "SELL", 100, current_qty=0.0, asset_class="equity")
        assert ok["approved"] is True and ok["locate_id"] == "LOC-999"
    finally:
        ems.register_locate_provider(None)

    # 4. Pro-rata block fill allocation conserves exact quantity
    alloc = ems.allocate_block_fill(100, 50.25, {"Macro": 60, "CTA": 40, "RV": 20}, lot_size=1.0)
    assert alloc["allocated_total"] == 100.0
    assert alloc["allocations"]["Macro"]["quantity"] == 50.0

    # 5. Intraday TCA with arrival, VWAP, TWAP, and markouts
    tca = ems.intraday_tca("BUY", fill_price=100.10, quantity=1000, arrival_price=100.00,
                           interval_vwap=100.05, interval_twap=100.04,
                           markout_prices={"+5m": 100.25, "+30m": 100.40}, explicit_fees=50.0)
    assert tca["arrival_slippage_bps"] == 10.0
    assert tca["explicit_fee_bps"] == 5.0
    assert tca["implementation_shortfall_bps"] == 15.0
    assert tca["post_trade_markouts_bps"]["+5m"] > 0


def test_regulatory_filings_annex_iv_derivatives_mar_kyc_and_sanctions(tmp_path, monkeypatch):
    from api import annex_iv, capital_accounts, compliapi, funds, regulatory_filings as rf

    db = str(tmp_path / "fund.db")
    monkeypatch.setattr(funds, "db_path", lambda *a, **k: db)
    capital_accounts._ready.clear()

    positions = [
        {"symbol": "SPY", "asset_class": "etf", "quantity": 1000, "market_value": 500_000.0, "country": "US", "currency": "USD"},
        {"symbol": "ES_H27", "asset_class": "future", "quantity": 2, "market_value": 600_000.0, "currency": "USD",
         "instrument_meta": {"delta": 1.0}},
        {"symbol": "EURUSD_FWD", "asset_class": "fx_forward", "quantity": -1, "market_value": -300_000.0, "currency": "EUR",
         "instrument_meta": {"hedge": True}},
    ]
    # 1. Annex IV true derivative gross vs commitment + ESMA XML
    aiv = annex_iv.compile_return(
        "2026-Q4", {"name": "Macro Alpha LP", "currency": "USD"}, positions, cash=200_000.0, nav=1_000_000.0,
        adv={"SPY": 50_000_000}, balances=[{"balance": 1_000_000.0}],
    )
    assert aiv["leverage_detail"]["derivatives_included"] is True
    assert aiv["leverage"]["gross"] == pytest.approx(1.4, abs=1e-4)
    assert aiv["leverage"]["commitment"] == pytest.approx(1.1, abs=1e-4)
    xml = annex_iv.export_esma_xml(aiv)
    assert "<AIFReportingInfo" in xml and "<CommitmentMethodRate>1.1</CommitmentMethodRate>" in xml

    # 2. Form PF, CPO-PQR, Form 13F, EMIR/MiFIR
    pf = rf.compile_form_pf("2026-Q4", "Macro Alpha LP", 1_000_000.0, positions, var_95_1d=25_000.0)
    assert pf["filing"] == "SEC_FORM_PF" and pf["gross_leverage"] == pytest.approx(1.4)
    pqr = rf.compile_cpo_pqr("2026-Q4", "Macro Alpha LP", 1_000_000.0, positions, fcm_balances={"Marex": 200_000.0})
    assert pqr["derivative_positions_count"] == 2 and pqr["total_derivative_notional"] == 900_000.0
    f13 = rf.compile_form_13f("2026-Q4", "Macro Alpha LLC", positions)
    assert f13["entry_count"] == 1 and f13["information_table"][0]["symbol"] == "SPY"
    emir = rf.compile_emir_mifir_trades("549300TESTLEI0000001", [
        {"order_id": 1, "exec_id": "E1", "symbol": "ES_H27", "asset_class": "future", "side": "BUY", "quantity": 2, "price": 6000.0, "multiplier": 50.0}
    ])
    assert emir["record_count"] == 1 and emir["records"][0]["notional"] == 600_000.0

    # 3. Post-trade MAR surveillance (wash trade, marking close, cross-book dispersion)
    mar = rf.run_mar_surveillance([
        {"symbol": "SPY", "side": "BUY", "quantity": 100, "price": 500.00, "book": "Macro",
         "executed_at": "2026-12-08T15:56:00+00:00", "minutes_to_close": 4},
        {"symbol": "SPY", "side": "SELL", "quantity": 100, "price": 500.05, "book": "CTA",
         "executed_at": "2026-12-08T15:57:00+00:00", "minutes_to_close": 3},
        {"symbol": "AAPL", "side": "BUY", "quantity": 50, "price": 200.00, "book": "Macro",
         "executed_at": "2026-12-08T11:00:00+00:00", "minutes_to_close": 300},
        {"symbol": "AAPL", "side": "BUY", "quantity": 50, "price": 201.50, "book": "RV",
         "executed_at": "2026-12-08T11:05:00+00:00", "minutes_to_close": 295},
    ])
    rules = {a["rule"] for a in mar["alerts"]}
    assert {"wash_trade", "marking_the_close", "cross_book_allocation_dispersion"} <= rules

    # 4. LP KYC/AML gate blocks flow approval until KYC approved
    inv = capital_accounts.add_investor("Pending LP", by="ops", kyc_status="pending")
    fl = capital_accounts.record_flow(inv["id"], "subscription", "2026-12", 250_000.0, by="ops")
    with pytest.raises(PermissionError, match="KYC/AML"):
        capital_accounts.decide_flow(fl["id"], by="compliance", approve=True)
    capital_accounts.set_kyc_status(inv["id"], "approved", by="compliance")
    approved = capital_accounts.decide_flow(fl["id"], by="compliance", approve=True)
    assert approved["status"] == "approved"

    # 5. Fail-closed sanctions lookup on unconfigured / quota-exhausted CompliAPI
    monkeypatch.delenv("COMPLIAPI_KEY", raising=False)
    blocked = compliapi.lookup("Acme Corp", fail_closed=True)
    assert blocked["checked"] is False and blocked["decision"] == "BLOCK" and blocked["fail_closed"] is True


def test_observability_prometheus_metrics_and_paging(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    from api import observability as obs

    obs.record_http_request("/api/health", 200)
    resp = TestClient(app).get("/metrics")
    assert resp.status_code == 200
    assert "macro_http_requests_total" in resp.text
    assert "macro_execution_halt_active" in resp.text
    assert "macro_institutional_feeds_configured" in resp.text

    monkeypatch.setenv("PAGERDUTY_ROUTING_KEY", "test-routing-key")
    captured = {}
    def _fake_post(url, json=None, headers=None, timeout=10):
        captured["url"] = url
        captured["json"] = json
        return SimpleNamespace(status_code=202)
    res = obs.send_paging_alert("Hard risk breach on ES", severity="critical", post=_fake_post)
    assert res["sent"] is True and res["provider"] == "pagerduty"
    assert captured["json"]["routing_key"] == "test-routing-key"
