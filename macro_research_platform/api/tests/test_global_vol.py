"""Global volatility shadow pipeline (api/ml/global_vol.py): target, no look-ahead, issuance, settlement, policy."""
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from api.ml import global_vol as G
from api.ml import research_ledger as ledger


def _close(seed, end="2026-12-08", start="1990-01-01", calm=0.008, storm=0.03):
    """Daily closes whose volatility switches between calm and stormy regimes lasting a few months (clustering)."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    regime = np.zeros(len(idx))
    i = 0
    while i < len(idx):
        span = int(rng.integers(40, 160))
        regime[i:i + span] = rng.random() < 0.3
        i += span
    r = rng.normal(0, np.where(regime == 1, storm, calm))
    return pd.Series(100 * np.exp(np.cumsum(r)), index=idx)


def _sources(end="2026-12-08"):
    closes = {m: _close(i, end) for i, m in enumerate(G.MARKETS)}
    vix = pd.Series(np.abs(_close(99, end).pct_change().fillna(0).rolling(21).std().fillna(0.01)) * 1600 + 10)
    months = pd.date_range("1985-01-01", end, freq="MS")
    credit = pd.Series(np.linspace(1.5, 2.5, len(months)), index=months)
    curve = pd.Series(np.sin(np.arange(len(months)) / 20), index=months)
    return closes, vix, credit, curve


@pytest.fixture(autouse=True)
def isolated_disk(tmp_path, monkeypatch):
    from api.handlers import macro_inputs
    monkeypatch.setattr(macro_inputs, "_DISK_DIR", tmp_path / "disk")


def test_volatility_target_flags_turbulent_windows_only():
    idx = pd.bdate_range("2000-01-03", periods=2000)
    r = np.full(len(idx), 0.0)
    rng = np.random.default_rng(0)
    r[:] = rng.normal(0, 0.005, len(idx))
    storm = (idx >= "2005-03-01") & (idx < "2005-06-01")
    r[storm] = rng.normal(0, 0.04, storm.sum())
    y = G.volatility_target(pd.Series(100 * np.exp(np.cumsum(r)), index=idx))
    assert y["2005-03"] == 1 and y["2004-06"] == 0 and y["2005-09"] == 0
    # a month is answered only once its 63-day window has fully elapsed
    for m in y:
        assert idx.searchsorted(pd.Timestamp(m + "-01")) + G.WINDOW < len(idx)
    assert "2007-06" in y and "2007-07" not in y                      # June's window ends 29 Aug; July's is open


def test_inputs_never_use_the_month_in_progress():
    c = _close(1, end="2026-12-08")
    feats = G.own_features(c, today=date(2026, 12, 8))
    assert max(feats) == "2026-12"                                    # December is forecast from November's data
    later = c.copy()
    later.loc[pd.Timestamp("2026-12-07")] *= 3                         # a December shock must not move the inputs
    assert G.own_features(later, today=date(2026, 12, 8))["2026-12"] == feats["2026-12"]


def test_backtest_finds_clustering_skill_and_reports_every_market():
    panel = G.build_panel(_sources(), today=date(2026, 12, 8))
    bt = G.backtest(panel)
    assert set(bt["markets"]) == set(G.MARKETS)
    assert bt["mean_skill"] > 0.05 and bt["positive_markets"] >= 10   # volatility clustering is forecastable


def test_issue_is_once_inside_the_window_then_settles():
    panel = G.build_panel(_sources(), today=date(2026, 12, 3))
    assert G.issue(panel, datetime(2026, 12, 9, tzinfo=timezone.utc)) == "Outside issuance window"
    assert G.issue(panel, datetime(2026, 12, 3, tzinfo=timezone.utc)) == "Issued"
    assert G.issue(panel, datetime(2026, 12, 4, tzinfo=timezone.utc)) == "Already issued"
    e = next(x for x in ledger.events("global_vol_issue") if x["month"] == "2026-12")
    assert set(e["forecasts"]) == set(G.MARKETS) and all(0 < f["probability"] < 1 for f in e["forecasts"].values())
    assert G.settle(panel) == 0                                       # December's windows have not elapsed
    # an old month whose outcome is known settles exactly once
    old = {"identity": f"{G.VERSION}/2024-01", "month": "2024-01",
           "forecasts": {"US": {"probability": 0.7, "challenger": 0.6, "base_rate": 0.3}}}
    ledger.append("global_vol_issue", old["identity"], {k: v for k, v in old.items() if k != "identity"})
    assert G.settle(panel) == 1 and G.settle(panel) == 0
    s = next(x for x in ledger.events("global_vol_score") if x["market"] == "US" and x["month"] == "2024-01")
    y = next(r["y"] for r in panel["rows"]["US"] if r["month"] == "2024-01")
    assert s["outcome"] == y and abs(s["brier"] - (0.7 - y) ** 2) < 1e-12


def test_review_policy_waits_then_judges_the_bound():
    months = [f"{2027 + i // 12}-{i % 12 + 1:02d}" for i in range(30)]
    good = [{"month": m, "market": k, "brier": 0.1, "base_brier": 0.2, "challenger_brier": 0.15}
            for m in months for k in range(9)]
    early = G.review(good[:9 * 10], months[:10])
    assert early["state"] == "awaiting data" and early["needed_months"] == 14
    ok = G.review(good, months)
    assert ok["state"] == "eligible for review" and ok["lower_bound"] > 0 and ok["prospective_skill"] == 0.5
    bad = [dict(s, brier=0.25) for s in good]
    assert G.review(bad, months)["state"] == "not eligible"
    gap = [s for s in good if s["month"] != months[5]]
    assert G.review(gap, months)["state"] == "review required"
    thin = [s for s in good if s["market"] < 5]                       # fewer than 8 markets: months do not count
    assert G.review(thin, months)["state"] == "awaiting data"


def test_cycle_caches_backtest_and_preview_and_report_reads_them():
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    out = G.cycle(_sources(), now)
    assert out["issued"] == "Outside issuance window"
    from api.handlers.macro_inputs import _disk_load
    cached = _disk_load(G._cache_key(now.date()))
    assert cached["backtest"]["markets"] and cached["preview"]["month"] == "2026-12"
    assert "not an issued forecast" in cached["preview"]["note"]
    assert G._next_window(date(2026, 12, 8)) == "2027-01-01" and G._next_window(date(2026, 12, 3)) == "2026-12-03"
