"""Verification tests for Gap Remediation Batches 1-3 (security, multi-fund DB, Macro Model, ML config)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.core.access import SENSITIVE_READ_PREFIXES
from api.ml.deep_config import PROFILES, DeepConfig, fingerprint, validate
from api.model.core import (
    ModelParams,
    decide,
    realized_regimes,
    regime_weighted_covariance,
    shrunk_covariance,
)


def _synthetic_macro_data(n_months: int = 180):
    rng = np.random.default_rng(42)
    idx = pd.date_range("2010-01-01", periods=n_months, freq="MS")
    t = np.arange(n_months)
    g_latent = np.sin(2 * np.pi * t / 48.0) + 0.25 * rng.standard_normal(n_months)
    i_latent = np.cos(2 * np.pi * t / 60.0) + 0.25 * rng.standard_normal(n_months)

    panel = pd.DataFrame(
        {
            "INDPRO": g_latent + 0.15 * rng.standard_normal(n_months),
            "PAYEMS": 0.9 * g_latent + 0.20 * rng.standard_normal(n_months),
            "CPIAUCSL": i_latent + 0.15 * rng.standard_normal(n_months),
            "PCEPI": 0.9 * i_latent + 0.20 * rng.standard_normal(n_months),
        },
        index=idx,
    )
    rets = pd.DataFrame(
        {
            "SPY": 0.008 + 0.015 * g_latent - 0.006 * i_latent + 0.03 * rng.standard_normal(n_months),
            "TLT": 0.003 - 0.010 * g_latent - 0.012 * i_latent + 0.025 * rng.standard_normal(n_months),
            "GLD": 0.004 - 0.004 * g_latent + 0.012 * i_latent + 0.028 * rng.standard_normal(n_months),
            "DBC": 0.005 + 0.012 * g_latent + 0.014 * i_latent + 0.035 * rng.standard_normal(n_months),
        },
        index=idx,
    )
    blocks = {"INDPRO": "growth", "PAYEMS": "growth", "CPIAUCSL": "inflation", "PCEPI": "inflation"}
    env_class = {"SPY": "Goldilocks", "TLT": "Deflationary slowdown", "GLD": "Stagflation", "DBC": "Reflation"}
    return panel, rets, blocks, env_class


def test_model_params_boolean_flags_and_macro_decide_upgrades():
    p = ModelParams.from_dict(
        {
            "use_joint_quadrants": True,
            "allow_short": True,
            "regime_conditional_cov": True,
            "max_gross": 1.5,
            "min_history_months": 60,
        }
    )
    assert p.use_joint_quadrants is True
    assert p.allow_short is True
    assert p.regime_conditional_cov is True
    assert p.max_gross == 1.5

    with pytest.raises(ValueError, match="requires a boolean"):
        ModelParams.from_dict({"allow_short": "yes"})

    panel, rets, blocks, env_class = _synthetic_macro_data()
    as_of = panel.index[-1]
    decision = decide(panel, rets, blocks, env_class, as_of, p)
    assert decision is not None
    assert np.isfinite(decision.weights).all()
    assert abs(sum(decision.regime_probs.values()) - 1.0) < 1e-6
    assert np.allclose(decision.cov, decision.cov.T, atol=1e-10)
    assert float(np.sum(np.abs(decision.weights))) <= p.max_gross + 1e-3

    # Verify regime_weighted_covariance preserves symmetry and positive diagonal
    labels = realized_regimes(decision.growth, decision.inflation, p.momentum_months)
    base_cov = shrunk_covariance(rets.tail(60))
    rcov = regime_weighted_covariance(rets, labels, decision.regime_probs, base_cov)
    assert rcov.shape == base_cov.shape
    assert np.allclose(rcov, rcov.T, atol=1e-10)
    assert np.all(np.diag(rcov) > 0)


def test_macro_trader_multi_fund_db_init(tmp_path, monkeypatch):
    import api.config
    import api.macro_trader as mt

    db1 = tmp_path / "fund_alpha.db"
    db2 = tmp_path / "fund_beta.db"

    monkeypatch.setattr(api.config, "DATABASE_URL", f"sqlite:///{db1}")
    s1 = mt.get_settings()
    assert s1["portfolio"] == "tactical"
    assert str(db1) in mt._ready

    monkeypatch.setattr(api.config, "DATABASE_URL", f"sqlite:///{db2}")
    s2 = mt.get_settings()
    assert s2["portfolio"] == "tactical"
    assert str(db2) in mt._ready

    # Second DB must actually have the macro_trader_state table initialized
    import sqlite3

    with sqlite3.connect(db2) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='macro_trader_state'"
        ).fetchone()
    assert row is not None and row[0] == "macro_trader_state"


def test_security_prefixes_headers_and_metrics_token(monkeypatch):
    assert "/api/v1/accounting" in SENSITIVE_READ_PREFIXES
    assert "/api/data-debug" in SENSITIVE_READ_PREFIXES

    from api.main import app

    monkeypatch.setenv("METRICS_SCRAPE_TOKEN", "secret-scrape-token-123")
    with TestClient(app) as client:
        # Sensitive read prefixes enforce authentication
        assert client.get("/api/data-debug").status_code == 401
        assert client.get("/api/v1/accounting/funds").status_code == 401

        # Security headers on normal API responses
        r_health = client.get("/health")
        assert r_health.headers.get("X-Content-Type-Options") == "nosniff"
        assert r_health.headers.get("X-Frame-Options") == "DENY"
        assert r_health.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"

        # Metrics endpoint enforces METRICS_SCRAPE_TOKEN when configured
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        r_ok_bearer = client.get("/metrics", headers={"Authorization": "Bearer secret-scrape-token-123"})
        assert r_ok_bearer.status_code == 200
        r_ok_hdr = client.get("/metrics", headers={"X-Metrics-Token": "secret-scrape-token-123"})
        assert r_ok_hdr.status_code == 200


def test_deep_config_revin_compact_profile():
    assert "revin_compact" in PROFILES
    cfg = validate(PROFILES["revin_compact"])
    assert cfg.use_revin is True
    assert fingerprint(cfg) != fingerprint(PROFILES["compact"])
    # Default use_revin=False should not alter existing profile fingerprints
    assert fingerprint(DeepConfig(use_revin=False)) == fingerprint(PROFILES["expanded"])


def test_promotion_bridge_aligned_tasks_and_mandatory_hash(tmp_path):
    import json
    from api.quant import promotion_bridge as pb

    # Options config must fail closed if config_sha256 is omitted
    opt_file = tmp_path / "production.json"
    opt_file.write_text(json.dumps({"status": "production", "config": {"vol": 0.1}}), encoding="utf-8")
    res_opt = pb.load_promoted_options_config(opt_file)
    assert res_opt["eligible"] is False

    # Serving manifest with aligned 6-task schema (yields_up_3m at index 2, oil_up_3m at index 4)
    serving_file = tmp_path / "serving.json"
    serving_file.write_text(
        json.dumps(
            {
                "promoted": True,
                "model_id": "tft-v3-test",
                "as_of": "2026-12",
                "tasks": ["recession_12m", "spx_drawdown_6m", "yields_up_3m", "inflation_up_3m", "oil_up_3m", "unemployment_up_6m"],
                "horizons": [1, 3, 6, 12],
                "probabilities": [
                    [0.2, 0.2, 0.8, 0.6, 0.7, 0.2],
                    [0.2, 0.2, 0.8, 0.6, 0.7, 0.2],
                    [0.2, 0.3, 0.8, 0.6, 0.7, 0.2],
                    [0.2, 0.3, 0.8, 0.6, 0.7, 0.2],
                ],
                "calibration_ready": [[True] * 6 for _ in range(4)],
            }
        ),
        encoding="utf-8",
    )
    res_ml = pb.load_promoted_ml_signals(serving_file)
    assert res_ml["eligible"] is True
    assert "SPY" in res_ml["signals"] and "TLT" in res_ml["signals"] and "DBC" in res_ml["signals"]
    # Index 2 is yields_up_3m (not hy_oas_wide), so HYG must not be erroneously populated
    assert "HYG" not in res_ml["signals"]


def test_accounting_multi_book_recon_and_distribution_sign(tmp_path, monkeypatch):
    import api.config
    from api import multi_asset_accounting as maa

    db = tmp_path / "acct.db"
    monkeypatch.setattr(api.config, "DATABASE_URL", f"sqlite:///{db}")
    maa._ready.clear()

    # Distributions must be negated as cash outflows
    flow = maa.record_capital_flow("2026-12-08", "distribution", 50_000.0, currency="USD")
    assert flow["amount_base"] == -50_000.0

    # Multi-book internal positions for same symbol must sum (60 + 40 == 100) with zero recon break
    recon = maa.reconcile_external_statement(
        as_of="2026-12-08",
        counterparty="PB_TEST",
        internal_positions=[
            {"symbol": "SPY", "book": "Macro Model", "quantity": 60.0},
            {"symbol": "SPY", "book": "Discretionary", "quantity": 40.0},
        ],
        external_positions=[{"symbol": "SPY", "quantity": 100.0}],
        internal_cash={"USD": 0.0},
        external_cash={"USD": 0.0},
        halt_on_break=False,
    )
    assert recon["ok"] is True
    assert recon["breaks_count"] == 0


def test_rate_limit_rightmost_xff_and_krd_interpolation(monkeypatch):
    from starlette.requests import Request
    from api.core import rate_limit as rl
    from api.calculations.macro_risk import full_revaluation_scenario

    monkeypatch.setenv("RATE_LIMIT_TRUST_PROXY", "1")
    monkeypatch.setenv("RATE_LIMIT_TRUSTED_HOPS", "1")
    req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/test",
            "headers": [(b"x-forwarded-for", b"1.2.3.4, 203.0.113.9")],
            "client": ("10.0.0.1", 12345),
        }
    )
    # Must select proxy-appended rightmost IP (203.0.113.9), never client-spoofed leftmost IP (1.2.3.4)
    assert rl.client_of(req) == "203.0.113.9"

    # KRD tenor interpolation: 2Y bond under {2Y: +100bp, 10Y: 0bp} should see full +100bp shock (not 50bp average)
    pos = [{"symbol": "UST2Y", "asset_class": "bond", "quantity": 1000, "market_value": 100_000.0, "instrument_meta": {"maturity_years": 2.0, "duration": 2.0}}]
    out = full_revaluation_scenario(pos, {"rate_shocks_bps": {"2Y": 100.0, "10Y": 0.0}})
    assert out["total_pnl"] == pytest.approx(-2000.0, rel=1e-3)
