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
        "price": lambda s: {"last": 10.0, "off_high": -0.5, "returns": {"12m": {"stock": -0.4, "vs_bench": -0.55}}, "benchmark": "SPY"},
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
    assert p["returns"]["1m"]["stock"] == pytest.approx(359 / 338 - 1) and p["returns"]["1m"]["vs_bench"] == pytest.approx(359 / 338 - 1)
    assert p["benchmark"] == "SPY"
    assert len(p["chart"]) == 260 and "quote" not in p


def test_symbols_from_every_market():
    assert [ts.normalize(x) for x in ("brk.b", "SHEL.L", "7203.T", "0700.hk", "VOLV-B.ST", "RY.TO")] == \
        ["BRK-B", "SHEL.L", "7203.T", "0700.HK", "VOLV-B.ST", "RY.TO"]
    assert ts.is_us("BRK-B") and not ts.is_us("7203.T")
    for ok in ("AAPL", "BRK-B", "7203.T", "005930.KS", "RELIANCE.NS", "VOLV-B.ST"):
        assert ts._SYMBOL.match(ok)
    assert not ts._SYMBOL.match("^GSPC") and not ts._SYMBOL.match("EURUSD=X")


def test_price_outside_the_us_uses_the_home_index(monkeypatch):
    from api.marketdata import security
    days = [f"2026-{m:02d}-{d:02d}" for m in range(1, 13) for d in (5, 12, 19, 26)][:40]
    stock = [{"date": d, "close": 100.0 + i} for i, d in enumerate(days)]
    index = [{"date": d, "close": 1000.0} for d in days if d != days[-2]]            # the index missed a day
    monkeypatch.setattr(security, "home_benchmark", lambda s: "^N225")
    monkeypatch.setattr(security, "history", lambda s, p, i: {"rows": list(reversed(index if s == "^N225" else stock))})
    from api.marketdata import core
    monkeypatch.setattr(core, "quote", lambda s: (_ for _ in ()).throw(RuntimeError("x")))
    p = ts.price("7203.T")
    assert p["benchmark"] == "^N225" and p["source"] == "Yahoo daily prices" and p["last"] == 139.0
    assert p["returns"]["1m"]["vs_bench"] == pytest.approx(p["returns"]["1m"]["stock"])   # flat index, gap carried over


def test_non_us_sections(monkeypatch):
    from api.marketdata import world_screen as ws
    row = {"symbol": "7203.T", "sector": "Consumer Discretionary", "market_cap_usd": 2.5e11, "fin_currency": "JPY",
           "roe": 0.12, "pct_sector": {"roe": 64.0}, "factor_value": 70.0, "factor_quality": 40.0, "factor_growth": None,
           "factor_momentum": 55.0, "factor_low_vol": 90.0, "held_institutions": 0.26, "held_insiders": 0.09, "date": "2026-12-06"}
    monkeypatch.setattr(ws, "one", lambda s: row)
    monkeypatch.setattr(ws, "table", lambda: {"rows": [row, {"sector": "Consumer Discretionary"}, {"sector": "Energy"}]})
    f = ts.fundamentals("7203.T")
    assert f["basis"] == "world" and f["peers"] == 2 and f["_source"].startswith("Yahoo")
    roe = next(m for m in f["metrics"] if m["key"] == "roe")
    assert roe["value"] == 0.12 and roe["sector_pct"] == 64.0
    assert {x["key"]: x["score"] for x in f["factors"]}["factor_low_vol"] == 90.0
    o = ts.ownership("7203.T")
    assert o["institutions_pct"] == 0.26 and o["funds"] == [] and o["insiders"] is None
    from api.marketdata import world_announcements as wa
    ann = [{"day": "2026-12-03", "title": "業績予想の修正", "kind": "guidance", "kind_label": "Guidance / profit warning",
            "direction": None, "sensitive": False, "url": "u", "lang": "ja",
            "reaction": {"excess_return": -0.08, "window_complete": True, "reaction_day": "2026-12-04", "benchmark": "^N225", "drift_since": None}},
           {"day": "2026-12-02", "title": "月次", "kind": "routine", "kind_label": "Routine filings", "direction": None,
            "sensitive": False, "url": None, "lang": "ja", "reaction": None}]
    monkeypatch.setattr(wa, "feed", lambda **kw: {"rows": ann, "count": 2})
    ev = ts.events("7203.T")
    assert [a["kind"] for a in ev["announcements"]] == ["guidance"] and ev["routine_left_out"] == 1
    monkeypatch.setattr(wa, "feed", lambda **kw: {"rows": [{**ann[0], "kind": "buyback", "title": "Transaction in Own Shares"},
                                                           {**ann[0], "kind": "buyback", "title": "Transaction in own shares"}], "count": 2})
    ev = ts.events("7203.T")
    assert len(ev["announcements"]) == 1 and ev["announcements"][0]["repeats"] == 2 and ev["announcements_total"] == 2
    assert ev["_source"].startswith("TDnet")
    with pytest.raises(LookupError, match="No free exchange announcement feed"):
        ts.events("SAP.DE")


def test_estimates_section_and_basis_guard(monkeypatch):
    from api.marketdata import consensus_snapshots as cs
    pt = lambda d, eps, e30, e7=None: {"date": d, "end_date": "2027-03-31", "currency": "JPY", "eps_avg": eps, "eps_30d": e30,
                                       "eps_7d": e7 if e7 is not None else eps, "eps_n": 18, "up_30d": 6, "down_30d": 4, "rev_avg": 5e13}
    monkeypatch.setattr(cs, "history", lambda s: {"days": 2, "estimates": {"0y": [pt("2026-12-06", 300, 290), pt("2026-12-07", 316, 300)],
                                                                            "+1y": [pt("2026-12-07", 68.7, 33.3, e7=36.1)]}})
    e = ts.estimates("7203.T")
    assert e["periods"]["0y"]["change_30d"] == pytest.approx(316 / 300 - 1) and e["periods"]["0y"]["recorded_since"] == "2026-12-06"
    assert e["periods"]["+1y"]["change_30d"] is None                       # Yahoo's trend on an old share basis


def test_highlights_from_new_sections(monkeypatch):
    fake_sections(monkeypatch,
                  estimates=lambda s: {"days": 1, "periods": {"0y": {"change_30d": -0.08}}},
                  positioning=lambda s: {"long": 20.0, "short": 91.0, "label": "Crowded short"},
                  short_side=lambda s: {"score": None, "short": {"pct_shares": 0.12}, "borrow": None})
    texts = {h["text"]: h["tone"] for h in ts.build("ACME")["highlights"]}
    assert texts["This year's consensus EPS cut 8% in 30 days"] == "negative"
    assert texts["Crowded short within its market (long score 20, short score 91)"] == "negative"
    assert "12% of shares sold short" in texts


def test_non_us_short_below_disclosure_threshold(monkeypatch):
    from api.marketdata import crowding as cr
    monkeypatch.setattr(cr, "one", lambda s: {"inputs": {"short_pct": 0.0, "short_market": "JP", "days_to_cover": None, "borrow_fee": None}})
    monkeypatch.setattr(cr, "build", lambda: {"short_sources": {"JP": {"source": "JPX", "as_of": "2026-12-03"}}})
    sh = ts.short_side("7203.T")
    assert sh["short"]["below_threshold"] == 0.005 and sh["borrow"] is None and sh["short_interest_date"] == "2026-12-03"
    monkeypatch.setattr(cr, "one", lambda s: {"inputs": {"short_pct": None, "short_market": None}})
    with pytest.raises(LookupError, match="regulators publish"):
        ts.short_side("SAP.DE")
