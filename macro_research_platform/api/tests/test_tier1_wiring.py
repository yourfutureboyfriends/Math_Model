"""Integration tests for Tier 1 runtime wiring:
- Prometheus HTTP middleware recording request counts into /metrics
- Free official institutional provider auto-bootstrap on startup
- Live desk context, promoted-signals, and 4 macro alpha sleeve endpoints
- Multi-asset accounting & external reconciliation HTTP routes with RBAC
- Fail-closed sanctions screening propagation
- docker-compose.yml profile gating for unused legacy Postgres/Celery services
"""
from __future__ import annotations

from pathlib import Path
import yaml
import pytest
from fastapi.testclient import TestClient


def _auth_headers(username: str = "pm") -> dict[str, str]:
    from api.core import accounts
    accounts.migrate()
    accounts.set_password(username, "Tier1-Test-Pass-2026!x")
    tok = accounts.issue_token(accounts.get_user(username))
    return {"Authorization": f"Bearer {tok}"}


def test_prometheus_middleware_records_http_requests_in_metrics():
    from api.main import app

    c = TestClient(app)
    r_health = c.get("/api/health")
    assert r_health.status_code == 200

    r_metrics = c.get("/metrics")
    assert r_metrics.status_code == 200
    body = r_metrics.text
    assert "macro_http_requests_total" in body
    assert 'route="/api/health"' in body


def test_desk_live_context_promoted_signals_and_macro_alpha_sleeves():
    from api.main import app

    c = TestClient(app)
    headers = _auth_headers("pm")

    r_ctx = c.get("/api/v1/desk/live-context", headers=headers)
    assert r_ctx.status_code == 200
    ctx = r_ctx.json()
    assert "fund_base_currency" in ctx
    assert "institutional_feeds" in ctx
    assert "cb_schedules" in ctx

    r_prom = c.get("/api/v1/desk/promoted-signals", headers=headers)
    assert r_prom.status_code == 200
    assert set(r_prom.json().keys()) == {"options", "ml"}

    # CTA sleeve
    r_cta = c.post(
        "/api/v1/desk/macro-alpha/cta",
        json={"prices": {"ES": [100 + i * 0.5 for i in range(60)], "ZN": [110 - i * 0.2 for i in range(60)]}, "horizons": [10, 20]},
        headers=headers,
    )
    assert r_cta.status_code == 200
    assert "weights" in r_cta.json()

    # FX carry sleeve
    r_fx = c.post(
        "/api/v1/desk/macro-alpha/fx-carry",
        json={"short_rates": {"USD": 0.045, "EUR": 0.025, "JPY": 0.005, "MXN": 0.095}, "vols": {"EUR": 0.08, "JPY": 0.11, "MXN": 0.14}},
        headers=headers,
    )
    assert r_fx.status_code == 200
    assert "weights" in r_fx.json()

    # Rates curve carry sleeve
    r_rates = c.post(
        "/api/v1/desk/macro-alpha/rates-carry",
        json={"curves": {
            "USD": {"cash": 0.045, "2y": 0.041, "5y": 0.043, "10y": 0.045},
            "EUR": {"cash": 0.025, "2y": 0.021, "5y": 0.023, "10y": 0.026},
        }},
        headers=headers,
    )
    assert r_rates.status_code == 200
    assert r_rates.json()["available"] is True and "curve_2s10s_dv01_neutral" in r_rates.json()

    # Commodity roll carry sleeve
    r_cmd = c.post(
        "/api/v1/desk/macro-alpha/commodity-carry",
        json={
            "term_structures": {
                "CL": {"front_price": 72.0, "deferred_price": 69.5, "dte_diff_days": 90.0},
                "NG": {"front_price": 2.8, "deferred_price": 3.2, "dte_diff_days": 90.0},
            },
            "vols": {"CL": 0.30, "NG": 0.45},
        },
        headers=headers,
    )
    assert r_cmd.status_code == 200
    assert "weights" in r_cmd.json()

    # Unknown sleeve rejected with 400
    assert c.post("/api/v1/desk/macro-alpha/unknown", json={}, headers=headers).status_code == 400


def test_accounting_http_routes_rbac_and_lifecycle():
    from api.main import app

    c = TestClient(app)
    pm_headers = _auth_headers("pm")
    analyst_headers = _auth_headers("analyst")

    # RBAC: analyst cannot access multi-asset accounting ops routes
    assert c.get("/api/v1/accounting/cash", headers=analyst_headers).status_code == 403
    assert c.post("/api/v1/accounting/capital-flows", json={"flow_date": "2026-12-08", "kind": "subscription", "amount_base": 1000.0}, headers=analyst_headers).status_code == 403

    # PM can record capital flow, sweep VM, record distribution, accrue financing, and reconcile external statement
    r_flow = c.post(
        "/api/v1/accounting/capital-flows",
        json={"flow_date": "2026-12-08", "kind": "subscription", "amount_base": 500_000.0, "currency": "USD", "investor_ref": "LP-1"},
        headers=pm_headers,
    )
    assert r_flow.status_code == 200

    r_vm = c.post(
        "/api/v1/accounting/variation-margin",
        json={"as_of": "2026-12-08", "futures_positions": [{
            "asset_class": "future", "symbol": "ES", "quantity": 2, "multiplier": 50.0,
            "prev_settle_price": 5900.0, "settle_price": 5920.0, "currency": "USD",
        }]},
        headers=pm_headers,
    )
    assert r_vm.status_code == 200 and r_vm.json()["total_vm_base"] == pytest.approx(2000.0)

    r_dist = c.post(
        "/api/v1/accounting/distributions",
        json={"as_of": "2026-12-08", "kind": "dividend", "symbol": "SPY", "quantity": 100.0, "gross_per_unit": 1.5, "withholding_tax_rate": 0.15},
        headers=pm_headers,
    )
    assert r_dist.status_code == 200 and r_dist.json()["net_base"] == pytest.approx(127.5)

    r_acc = c.post(
        "/api/v1/accounting/accruals",
        json={"as_of": "2026-12-08", "cash_rates_by_ccy": {"USD": 0.045}, "annual_fund_expenses_base": 36500.0},
        headers=pm_headers,
    )
    assert r_acc.status_code == 200

    r_rec = c.post(
        "/api/v1/accounting/reconcile-external",
        json={
            "as_of": "2026-12-08", "counterparty": "TestPB",
            "internal_positions": [{"symbol": "SPY", "quantity": 100.0}],
            "external_positions": [{"symbol": "SPY", "quantity": 100.0}],
            "internal_cash": {"USD": 1000.0}, "external_cash": {"USD": 1000.0},
            "internal_nav": 500_000.0, "external_nav": 500_000.0,
        },
        headers=pm_headers,
    )
    assert r_rec.status_code == 200 and r_rec.json()["ok"] is True and r_rec.json()["breaks_count"] == 0

    r_cash = c.get("/api/v1/accounting/cash", headers=pm_headers)
    assert r_cash.status_code == 200 and "cash_balances" in r_cash.json()


def test_sanctions_fail_closed_blocks_when_unavailable(monkeypatch, tmp_path):
    from api import sanctions, compliapi

    # 1. Lists not loaded yet -> fail_closed=True escalates WARN to BLOCK
    monkeypatch.setattr(sanctions, "DIR", tmp_path)
    sanctions._mem.update(mtime=None, data=None)
    res_unloaded = sanctions.screen("AAPL", "BUY", name="Apple Inc", fail_closed=True)
    assert res_unloaded["decision"] == "BLOCK"
    assert sanctions.screen("AAPL", "BUY", name="Apple Inc", fail_closed=False)["decision"] == "WARN"

    # 2. Lists loaded, CompliAPI unavailable -> fail_closed=True escalates to BLOCK
    (tmp_path / "entities.json").write_text('{"meta": {"published": "2026-12-08"}, "entities": []}')
    sanctions._mem.update(mtime=None, data=None)
    monkeypatch.setattr(compliapi, "lookup", lambda name, fail_closed=False: {
        "checked": False, "note": "CompliAPI unavailable", "matches": [], "fail_closed": fail_closed,
    })
    res_fc = sanctions.screen("AAPL", "BUY", name="Apple Inc", fail_closed=True)
    assert res_fc["decision"] == "BLOCK"
    assert any("CompliAPI unavailable" in r for r in res_fc["reasons"])


def test_docker_compose_legacy_services_profile_gated():
    compose_path = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    doc = yaml.safe_load(compose_path.read_text())
    services = doc["services"]
    assert "legacy-postgres" in services["timescaledb"].get("profiles", [])
    for svc in ("celery-worker", "celery-beat", "flower"):
        assert "legacy-celery" in services[svc].get("profiles", [])
    assert "timescaledb" not in (services["api"].get("depends_on") or {})
    assert "timescaledb" not in (services["scheduler"].get("depends_on") or {})
