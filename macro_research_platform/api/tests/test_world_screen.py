"""World fundamental screener (WSCR): derived metrics across currencies, percentiles within sector and market, factor
scores, filters, presets and the snapshot join. Synthetic rows and a scratch database; no network."""
from datetime import date

import pytest

from api.marketdata import world_screen as ws

FX = {"GBP": 0.8, "JPY": 150.0, "EUR": 0.9}


def raw(sym, sector="Energy", country="GB", region="Europe", currency="GBp", fin="USD", mcap=200e9, fcf=20e9, pe=10.0,
        roe=0.15, opm=0.2, de=0.5, rg=0.05, chg=0.3, beta=1.0, price=3000.0, **kw):
    return {"symbol": sym, "name": sym, "country": country, "region": region, "market_class": "Developed", "sector": sector,
            "currency": currency, "fin_currency": fin, "price": price, "market_cap": mcap, "change_52w": chg, "avg_200d": price / 1.1,
            "high_52w": price * 1.25, "beta": beta, "held_institutions": 0.4, "held_insiders": 0.01, "trailing_pe": pe,
            "forward_pe": pe * 0.9, "ev_to_ebitda": 5.0, "ev_to_revenue": 1.0, "price_to_book": 1.5, "dividend_yield": 0.04,
            "payout_ratio": 0.4, "roe": roe, "roa": roe / 2, "gross_margin": 0.4, "operating_margin": opm, "profit_margin": opm * 0.7,
            "debt_to_equity": de, "current_ratio": 1.2, "revenue_growth": rg, "earnings_growth": rg * 2, "free_cashflow": fcf,
            "trailing_eps": 2.0, "forward_eps": 2.2, "target_mean": 3600.0, "target_price": 3000.0, "n_opinions": 20,
            "strong_buy": 5, "buy": 10, "hold": 5, "sell": 0, "strong_sell": 0, **kw}


def test_derive_converts_currencies_and_blanks_negative_multiples():
    m = ws.derive(raw("SHEL.L"), FX)
    assert m["market_cap_usd"] == pytest.approx(250e9)                 # £200bn at 0.8 £/$ (market value is in pounds, not pence)
    assert m["fcf_yield"] == pytest.approx(20e9 / 250e9)               # USD cash flow over USD market value
    assert m["earnings_yield"] == pytest.approx(0.1) and m["eps_growth_fwd"] == pytest.approx(0.1)
    assert m["stretch_200d"] == pytest.approx(0.1) and m["off_52w_high"] == pytest.approx(-0.2)
    assert m["buy_share"] == 0.75 and m["target_upside"] == pytest.approx(0.2)
    loss = ws.derive(raw("LOSS.L", pe=-5.0, ev_to_ebitda=-3.0, trailing_eps=-1.0), FX)
    assert loss["trailing_pe"] is None and loss["earnings_yield"] is None and loss["ev_to_ebitda"] is None
    assert loss["eps_growth_fwd"] is None


def test_percentiles_by_sector_and_market_and_factor_scores():
    rows = ws.build_rows([
        raw("A.L", roe=0.30, opm=0.35, de=0.2, pe=8.0, chg=0.6),            # best quality, cheapest, strongest
        raw("B.L", roe=0.15, opm=0.20, de=0.6, pe=12.0, chg=0.1),
        raw("C.L", roe=0.05, opm=0.05, de=1.5, pe=20.0, chg=-0.3),
        raw("7203.T", sector="Consumer Discretionary", country="JP", region="Asia-Pacific", currency="JPY", fin="JPY",
            mcap=40e12, fcf=-3e12, price=3400.0)], FX)
    by = {r["symbol"]: r for r in rows}
    assert by["A.L"]["pct_sector"]["roe"] == 100.0 and by["C.L"]["pct_sector"]["roe"] == 0.0
    assert by["A.L"]["factor_quality"] > by["B.L"]["factor_quality"] > by["C.L"]["factor_quality"]
    assert by["A.L"]["factor_value"] > by["C.L"]["factor_value"]
    assert by["A.L"]["pct_country"]["change_52w"] == 100.0
    assert by["7203.T"]["fcf_yield"] < 0 and "roe" not in by["7203.T"]["pct_sector"]   # alone in its sector: unranked


def _patch(monkeypatch, rows):
    monkeypatch.setattr(ws, "table", lambda: {"date": "2026-12-06", "rows": rows})


def test_run_spec_filters_sorts_and_validates(monkeypatch):
    rows = ws.build_rows([raw("A.L", roe=0.30), raw("B.L", roe=0.15), raw("C.L", roe=0.05, rg=-0.1),
                          raw("BANK.L", sector="Financials", roe=0.12)], FX)
    _patch(monkeypatch, rows)
    r = ws.run_spec({"filters": [{"metric": "revenue_growth", "min": 0}], "sort": "roe"})
    assert [x["symbol"] for x in r["rows"]] == ["A.L", "B.L", "BANK.L"]
    r = ws.run_spec({"filters": [{"metric": "roe", "pct_min": 50}], "exclude_financials": True})
    assert {x["symbol"] for x in r["rows"]} == {"A.L", "B.L"}
    assert ws.run_spec({"filters": [{"metric": "change_52w", "pct_min": 0, "basis": "market"}], "countries": ["JP"]})["matched"] == 0
    for bad in ({"filters": [{"metric": "nope", "min": 1}]}, {"filters": [{"metric": "roe"}]}, {"sort": "nope"},
                {"filters": [{"metric": "roe", "min": 0, "basis": "planet"}]}):
        with pytest.raises(ValueError):
            ws.run_spec(bad)


def test_presets_are_valid_specs(monkeypatch):
    _patch(monkeypatch, ws.build_rows([raw("A.L"), raw("B.L")], FX))
    for p in ws.PRESETS:
        ws.run_spec(p["spec"])                                           # raises if a preset names an unknown metric


def test_snapshot_join(tmp_path, monkeypatch):
    from api.marketdata import consensus_snapshots as cs
    from api.tests.test_consensus_snapshots import STOCKS, result
    monkeypatch.setattr(cs, "MIN_INTERVAL", 0)
    db = tmp_path / "c.sqlite"
    cs.run(today=date(2026, 12, 7), stocks=STOCKS[:1], db=db, fetcher=lambda s: result())
    day, rows = ws.snapshot_rows(db)
    assert day == "2026-12-07" and rows[0]["symbol"] == "7203.T" and rows[0]["roe"] == 0.15
    assert rows[0]["target_mean"] == 120.0 and rows[0]["change_52w"] == 0.25 and rows[0]["country"] == "JP"
