"""Sector primers (PRMR): every sector has its notes and series; the sensitivity regression recovers known loadings
and scales them to the stated moves; series changes are read correctly; the page assembles offline with each part's
failure reported rather than hidden."""
import numpy as np
import pandas as pd
import pytest

from api.marketdata import sector_primer as sp


def test_every_sector_is_complete():
    assert len(sp.SECTORS) == 11
    for k, s in sp.SECTORS.items():
        assert s["etf"].startswith("XL") and s["summary"] and len(s["drivers"]) >= 4 and len(s["watch"]) >= 4, k
        assert s["risks"] and s["industries"] and s["series"] and isinstance(s["news"], list), k
        assert all(how in ("pct", "level") for _, _, how in s["series"]), k
    assert sp._sector("XLE")["id"] == "energy" and sp._sector("energy")["etf"] == "XLE"
    with pytest.raises(sp.NotFound):
        sp._sector("crypto")


def _weekly(n=160, seed=1, oil_load=0.3, rate_load=-0.05):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2023-01-06", periods=n, freq="W-FRI")
    spy = rng.normal(0.002, 0.02, n)
    tnx_d = rng.normal(0, 0.08, n)                                # weekly 10-year changes, in percentage points
    oil = rng.normal(0, 0.04, n)
    uup = rng.normal(0, 0.01, n)
    hyg, ief = rng.normal(0, 0.01, n), rng.normal(0, 0.008, n)
    excess = rate_load * tnx_d + oil_load * oil + rng.normal(0, 0.002, n)       # no credit loading
    sector = spy + excess
    lvl = lambda r: 100 * np.cumprod(1 + r)
    return pd.DataFrame({"SECTOR": lvl(sector), "SPY": lvl(spy), "^TNX": 4 + np.cumsum(tnx_d), "CL=F": lvl(oil),
                         "UUP": lvl(uup), "HYG": lvl(hyg), "IEF": lvl(ief)}, index=idx)


def test_sensitivities_recover_known_loadings_scaled_to_the_stated_moves():
    w = _weekly()
    r = sp.sensitivities(w)
    by = {x["factor"]: x for x in r["rows"]}
    assert by["oil"]["effect"] == pytest.approx(0.3 * 0.10, abs=0.004)          # +10% oil → +3% over SPY
    assert by["rates"]["effect"] == pytest.approx(-0.05 * 0.10, abs=0.002)      # +10 bp → −0.5%
    assert by["oil"]["significant"] and not by["dollar"]["significant"]
    assert r["r2"] > 0.5 and r["weeks"] == 159
    with pytest.raises(sp.NotFound):
        sp.sensitivities(w.head(30))


def test_series_reads_latest_and_year_change(monkeypatch):
    from api.handlers import macro_inputs

    class DS:
        dates = ["2025-10-01", "2025-11-01", "2026-10-01", "2026-11-01"]
        values = [100.0, 110.0, 105.0, 121.0]
    monkeypatch.setattr(macro_inputs, "_fetch_fred_history_sync", lambda sid, days: DS)
    pct = sp._series("X", "x", "pct")
    assert pct["value"] == 121.0 and pct["change_1y"] == pytest.approx(0.10) and pct["as_of"] == "2026-11-01"
    assert sp._series("X", "x", "level")["change_1y"] == pytest.approx(11.0)
    monkeypatch.setattr(macro_inputs, "_fetch_fred_history_sync", lambda sid, days: (_ for _ in ()).throw(RuntimeError("FRED down")))
    assert sp._series("X", "x", "pct")["error"] == "FRED down"


def test_primer_assembles_offline_and_reports_failed_parts(monkeypatch):
    from api.marketdata import core, funds, monitors, workbench
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn: fn())
    monkeypatch.setattr(sp, "_cached", lambda key, ttl, fn: fn())
    w = _weekly()
    monkeypatch.setattr(sp, "_weekly", lambda etf: (w, w))
    monkeypatch.setattr(funds, "ssga_holdings", lambda etf: (_ for _ in ()).throw(core.NotFound("No full holdings file for XLE.")))
    monkeypatch.setattr(workbench, "data_grid", lambda syms, fields: {"rows": [{"symbol": "XLE", "pe": 15.1, "div_yield": 2.2}, {"symbol": "SPY", "pe": 22.9, "div_yield": 1.0}]})
    monkeypatch.setattr(sp, "_series", lambda sid, label, how: {"id": sid, "label": label, "value": 1.0})
    monkeypatch.setattr(monitors, "news_hub", lambda q=None, limit=6, **k: {"items": [{"title": f"{q} news", "source": "X", "url": "u", "time": q}]})
    monkeypatch.setattr(sp, "_regime", lambda etf: {"available": True, "regime": "Reflation", "stance": "overweight"})
    o = sp.primer("energy")
    assert o["valuation"]["sector_pe"] == 15.1 and o["valuation"]["spy_pe"] == 22.9
    assert "holdings" not in o and "No full holdings file" in o["errors"]["holdings"]
    assert o["performance"]["sector"]["1m"] is not None and len(o["sensitivities"]["rows"]) == 4
    assert [n["title"] for n in o["news"]] == ["oil news", "natural gas news", "crude news", "OPEC news"]   # newest first
    assert o["regime"]["stance"] == "overweight" and o["notes"]["summary"].startswith("Oil and gas")
    assert o["notes"]["valuation_note"] is None and "FFO" in sp.SECTORS["re"]["valuation_note"]


def test_regime_stance_comes_from_the_models_playbook(monkeypatch):
    from types import SimpleNamespace
    from api.marketdata import field_alerts
    monkeypatch.setattr(field_alerts, "_dash", lambda: SimpleNamespace(regime=SimpleNamespace(current="Reflation")))
    assert sp._regime("XLE")["stance"] == "overweight" and sp._regime("XLK")["stance"] == "underweight"
    assert sp._regime("XLV")["stance"] == "neutral"
    monkeypatch.setattr(field_alerts, "_dash", lambda: SimpleNamespace(regime=SimpleNamespace(current="stagflation")))
    r = sp._regime("XLE")
    assert r["regime"] == "Stagflation" and r["stance"] == "overweight" and r["rationale"].startswith("Real assets")
    monkeypatch.setattr(field_alerts, "_dash", lambda: None)
    assert sp._regime("XLE")["available"] is False
