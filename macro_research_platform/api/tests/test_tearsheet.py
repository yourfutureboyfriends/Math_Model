"""Stock tearsheet (TEAR): sections assembled independently, failures explained, highlights descriptive, symbol checks.
Every section is replaced by a fake; no network."""
import time

import pytest

from api.marketdata import tearsheet as ts


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    from api.marketdata import core
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn, *a, **k: fn())


def fake_sections(monkeypatch, **over):
    base = {
        "company": lambda s: {"name": "Acme Corp", "type": "Stock", "sector": "Industrials"},
        "price": lambda s: {"last": 10.0, "off_high": -0.5, "returns": {"12m": {"stock": -0.4, "vs_spy": -0.55}}},
        "fundamentals": lambda s: {"sector": "Industrials", "factors": [
            {"key": "factor_quality", "label": "Quality", "score": 9.0, "verdict": "weak"},
            {"key": "factor_value", "label": "Value", "score": 50.0, "verdict": "supported"},
            {"key": "factor_low_vol", "label": "Low volatility", "score": 95.0, "verdict": "no evidence"}]},
        "earnings": lambda s: {"beat_rate": 0.25, "sample": 8},
        "analysts": lambda s: {"target_mean": 15.0, "analysts": 7},
        "short_side": lambda s: {"score": 80.0, "rank": 12, "of": 3000, "short": {"pct_shares": 0.18}, "borrow": {"fee": 9.0}},
        "ownership": lambda s: {"funds": [], "insiders": None},
        "events": lambda s: {"insiders": [{"buyers": 2, "value": 1.5e6, "last_date": "2026-12-01"}], "activists": [],
                             "red_flags": [{"labels": ["Auditor changed"], "filed": "2026-12-02"}],
                             "earnings": [{"excess_return_3d": -0.12, "reaction_day": "2026-11-20"}], "fund_adds": []},
    }
    base.update(over)
    monkeypatch.setattr(ts, "SECTIONS", base)


def test_build_collects_sections_and_highlights(monkeypatch):
    fake_sections(monkeypatch)
    d = ts.build("acme")
    assert d["symbol"] == "ACME" and d["name"] == "Acme Corp"
    assert all(v["ok"] and v["source"] for v in d["sections"].values())
    texts = [h["text"] for h in d["highlights"]]
    tones = {h["text"]: h["tone"] for h in d["highlights"]}
    assert "Quality score 9 of 100 within Industrials" in texts and tones["Quality score 9 of 100 within Industrials"] == "negative"
    assert tones["Low volatility score 95 of 100 within Industrials"] == "neutral"      # a style, not good or bad
    assert "Behind SPY by 55 points over 12 months" in texts and "50% below its 52-week high" in texts
    assert "Average analyst target implies +50% (7 analysts)" in texts
    assert "18% of shares sold short" in texts and "Costly to borrow: 9% a year" in texts
    assert "2 insiders bought $1.5M in the open market (to 2026-12-01)" in texts
    assert "8-K: Auditor changed (2026-12-02)" in texts and "Earnings reaction -12% vs SPY (2026-11-20)" in texts
    assert "Beat consensus EPS in 25% of the last 8 quarters" in texts
    assert not any(w in " ".join(texts).lower() for w in ("buy now", "sell now", "recommend"))


def test_failed_section_explains_itself_and_others_render(monkeypatch):
    def boom(s):
        raise RuntimeError("provider down")

    def missing(s):
        raise LookupError("ACME isn't in the fundamental table.")
    fake_sections(monkeypatch, analysts=boom, fundamentals=missing)
    d = ts.build("ACME")
    assert d["sections"]["analysts"] == {"ok": False, "reason": "Unavailable (RuntimeError).", "source": ts.SOURCES["analysts"]}
    assert d["sections"]["fundamentals"]["reason"] == "ACME isn't in the fundamental table."
    assert d["sections"]["price"]["ok"]


def test_slow_section_times_out(monkeypatch):
    monkeypatch.setattr(ts, "SECTION_TIMEOUT", 0.2)
    fake_sections(monkeypatch, ownership=lambda s: time.sleep(2) or {})
    t0 = time.monotonic()
    d = ts.build("ACME")
    assert time.monotonic() - t0 < 1.0                                # the page doesn't wait for the slow section
    assert not d["sections"]["ownership"]["ok"] and "too long" in d["sections"]["ownership"]["reason"]
    assert d["sections"]["company"]["ok"]


def test_rejects_non_stocks_and_bad_symbols(monkeypatch):
    with pytest.raises(ValueError):
        ts.build("^GSPC")
    fake_sections(monkeypatch, company=lambda s: {"name": "SPDR S&P 500", "type": "ETF"})
    with pytest.raises(ValueError, match="not a stock"):
        ts.build("SPY")
    nothing = lambda s: (_ for _ in ()).throw(LookupError("none"))
    fake_sections(monkeypatch, company=nothing, price=nothing, fundamentals=nothing)
    with pytest.raises(LookupError):
        ts.build("ZZZZ")


def test_price_section_returns_against_spy(monkeypatch):
    import pandas as pd
    from api.providers import massive
    idx = pd.bdate_range("2025-12-01", periods=260)
    stock = pd.Series([100.0 + i for i in range(260)], index=idx)
    spy = pd.Series([200.0] * 260, index=idx)
    monkeypatch.setattr(massive, "panel", lambda syms, days=260, field="c": pd.DataFrame({"ACME": stock, "SPY": spy}))
    from api.marketdata import core
    monkeypatch.setattr(core, "quote", lambda s: (_ for _ in ()).throw(RuntimeError("no quote")))
    p = ts.price("ACME")
    assert p["last"] == 359.0 and p["high_52w"] == 359.0 and p["off_high"] == 0
    assert p["returns"]["1m"]["stock"] == pytest.approx(359 / 338 - 1) and p["returns"]["1m"]["vs_spy"] == pytest.approx(359 / 338 - 1)
    assert len(p["chart"]) == 260 and "quote" not in p
