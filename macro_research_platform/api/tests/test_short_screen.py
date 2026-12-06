"""Short-side screen (SHRT): part scores from sector percentiles, FINRA short-interest parsing, borrow tiers, insider
selling and red flags from event days, filters and sorting. Synthetic data; no network."""
from datetime import date

import pytest

from api.marketdata import short_screen as ss


def row(sym, cik, pct, sector="Industrials", cap=5e9, price=50.0, **kw):
    return {"symbol": sym, "cik": cik, "name": sym + " Inc", "sector": sector, "market_cap": cap, "price": price,
            "pct": pct, "adv_20d": 1e8, **kw}


BAD = {"piotroski": 10, "accruals": 90, "revenue_growth": 10, "revenue_acceleration": 20, "op_margin_change": 10,
       "share_change_1y": 90, "net_debt_to_ebitda": 90, "interest_coverage": 10, "current_ratio": 20,
       "earnings_yield": 5, "fcf_yield": 10, "ev_sales": 95, "ret_12_1": 10, "ret_6m": 20}
GOOD = {k: 100 - v for k, v in BAD.items()}


def test_part_scores_flip_so_100_is_the_short_side():
    p = ss.part_scores(row("BAD", 1, BAD))
    assert p["deteriorating"] == pytest.approx((90 + 90 + 90 + 80 + 90 + 90) / 6, abs=0.1)
    assert p["trend"] == 85.0 and p["expensive"] == pytest.approx(93.3, abs=0.1)
    assert ss.composite(p) > 85
    g = ss.part_scores(row("GOOD", 2, GOOD))
    assert ss.composite(g) < 15


def test_parts_need_enough_components():
    p = ss.part_scores(row("THIN", 3, {"piotroski": 10, "accruals": 90, "ret_12_1": 5, "earnings_yield": 5}))
    assert p["deteriorating"] is None and p["expensive"] is None and p["trend"] == 95.0
    assert ss.composite(p) is None                                   # one part of four is not enough


def test_finra_rows_parsed_with_yahoo_symbols():
    rows = ss.parse_short_interest([
        {"symbolCode": "ACME", "currentShortPositionQuantity": 1_000_000, "previousShortPositionQuantity": 800_000,
         "changePercent": 25.0, "daysToCoverQuantity": 4.2, "averageDailyVolumeQuantity": 240_000, "settlementDate": "2026-11-13"},
        {"symbolCode": "XYZ.WS", "currentShortPositionQuantity": None},
    ])
    assert rows == {"ACME": {"shares_short": 1_000_000.0, "previous": 800_000, "change_pct": 25.0, "days_to_cover": 4.2,
                             "avg_daily_volume": 240_000, "settlement": "2026-11-13"}}


def test_build_rows_joins_short_interest_borrow_and_events():
    t = {"rows": [row("ACME", 1, BAD, cap=5e9, price=50.0), row("BRK-B", 2, BAD), row("NOPE", 3, {})]}
    si = {"ACME": {"shares_short": 10_000_000.0, "days_to_cover": 5}, "BRKB": {"shares_short": 1.0}}
    borrow = {"ACME": {"fee": 7.5, "available": 20000, "available_label": "20000"}, "BRK B": {"fee": 0.3, "available": 10_000_000}}
    sales = {1: {"value": 2_000_000, "unplanned_value": 1_500_000, "sellers": 2, "url": "u", "last": "2026-12-01"}}
    flags = {1: [{"items": ["4.02"], "labels": ["Restatement"], "filed": "2026-12-02", "url": "u"}]}
    rows = ss.build_rows(t, si, borrow, sales, flags)
    assert [r["symbol"] for r in rows] == ["ACME", "BRK-B"]           # NOPE has no percentiles, so no score
    a = rows[0]
    assert a["short"]["pct_shares"] == 0.1 and a["borrow"]["tier"] == "hard to borrow"
    assert a["insider_selling"]["unplanned_value"] == 1_500_000 and a["red_flags"][0]["items"] == ["4.02"]
    b = rows[1]
    assert b["short"]["shares_short"] == 1.0 and b["borrow"]["tier"] == "general collateral"   # class shares matched


def _patch_table(monkeypatch, rows):
    monkeypatch.setattr(ss, "table", lambda: {"rows": rows, "built_at": "b", "price_date": "p", "short_interest_date": "s",
                                              "borrow_as_of": "a", "notes": [], "evidence": {}, "source": "x"})


def test_screen_filters_and_sorts(monkeypatch):
    t = {"rows": [row("BIG", 1, BAD, cap=50e9), row("SMALL", 2, BAD, cap=5e8), row("BANK", 3, BAD, sector="Financials"),
                  row("MILD", 4, {k: 60 for k in BAD}), row("COSTLY", 5, BAD)]}
    borrow = {"BIG": {"fee": 0.3}, "BANK": {"fee": 0.3}, "MILD": {"fee": 0.4}, "COSTLY": {"fee": 40.0}}
    si = {"MILD": {"shares_short": 30e6}}                              # 30m of 100m shares = 30%
    rows = ss.build_rows(t, si, borrow, {5: {"value": 1, "unplanned_value": 1, "sellers": 1}}, {})
    _patch_table(monkeypatch, rows)
    r = ss.screen(min_cap=1e9)
    assert "SMALL" not in [x["symbol"] for x in r["rows"]] and r["matched"] == 4
    r = ss.screen(min_cap=1e9, max_fee=1.0, exclude_financials=True)
    assert [x["symbol"] for x in r["rows"]] == ["BIG", "MILD"]         # COSTLY too dear to borrow; BANK excluded
    assert [x["symbol"] for x in ss.screen(min_cap=1e9, events_only=True)["rows"]] == ["COSTLY"]
    assert [x["symbol"] for x in ss.screen(min_cap=1e9, min_short_pct=0.2)["rows"]] == ["MILD"]
    assert ss.screen(min_cap=1e9, sort="borrow_fee")["rows"][0]["symbol"] == "COSTLY"
    assert ss.screen(min_cap=1e9, sort="market_cap")["rows"][0]["symbol"] == "BIG"
    with pytest.raises(ValueError):
        ss.screen(sort="nonsense")


def test_insider_selling_and_red_flags_from_event_days(monkeypatch):
    from api.marketdata import event_feeds as ef
    day = {"form4": [
        {"issuer_cik": 7, "url": "u1", "rows": [
            {"code": "S", "value": 100.0, "role": "CFO", "insider": "A", "owner_cik": "1", "date": "2026-12-01", "shares": 10, "price": 10, "plan_10b5_1": True},
            {"code": "S", "value": 300.0, "role": "Director", "insider": "B", "owner_cik": "2", "date": "2026-12-02", "shares": 30, "price": 10, "plan_10b5_1": False},
            {"code": "S", "value": 900.0, "role": "10% owner", "insider": "F", "owner_cik": "3", "date": "2026-12-02", "shares": 90, "price": 10, "plan_10b5_1": None},
            {"code": "P", "value": 50.0, "role": "CEO", "insider": "C", "owner_cik": "4", "date": "2026-12-02", "shares": 5, "price": 10}]},
        {"issuer_cik": 7, "url": "u2", "rows": [   # the director's trust reports the same trade
            {"code": "S", "value": 300.0, "role": "Director", "insider": "B Trust", "owner_cik": "5", "date": "2026-12-02", "shares": 30, "price": 10, "plan_10b5_1": False}]}],
        "eightk": [{"cik": 7, "items": ["3.01", "9.01"], "filed": "2026-12-02", "url": "x"},
                   {"cik": 7, "items": ["4.01"], "filed": "2026-12-03", "url": "y"}]}
    monkeypatch.setattr(ef, "window_days", lambda today=None: [date(2026, 12, 4)])
    monkeypatch.setattr(ef, "load_day", lambda d: day)
    s = ss.insider_selling()[7]
    assert s == {"value": 400, "unplanned_value": 300, "sellers": 2, "url": "u1", "last": "2026-12-02"}
    f = ss.red_flags_by_cik()[7]
    assert [x["items"] for x in f] == [["4.01"]]                        # a listing notice alone is not a red flag here


def wrow(sym, country, pct, **kw):
    return {"symbol": sym, "name": sym, "country": country, "region": "Asia-Pacific", "sector": "Industrials", "currency": "JPY",
            "market_cap_usd": 5e9, "pct_sector": pct, **kw}


WBAD = {"revenue_growth": 10, "earnings_growth": 5, "eps_growth_fwd": 10, "debt_to_equity": 95, "current_ratio": 5,
        "earnings_yield": 5, "fcf_yield": 10, "ev_to_revenue": 90, "change_52w": 5, "off_52w_high": 10}


def test_world_rows_scored_with_regulator_short_data():
    rows = ss.build_world_rows(
        [wrow("7201.T", "JP", WBAD), wrow("9024.T", "JP", WBAD), wrow("AAPL", "US", WBAD), wrow("MANU", "GB", WBAD),
         wrow("THIN.T", "JP", {"change_52w": 5})],
        {"7201.T": {"short_pct": 0.075, "short_market": "JP", "borrow_fee": 6.1},
         "9024.T": {"short_pct": 0.0, "short_market": "JP", "borrow_fee": None}},
        skip={"MANU"})
    by = {r["symbol"]: r for r in rows}
    assert set(by) == {"7201.T", "9024.T"}                   # US and SEC-filed listings and thin data left out
    n = by["7201.T"]
    assert n["basis"] == "world" and n["score"] > 85 and n["parts"]["deteriorating"] == pytest.approx(91.7, abs=0.1)
    assert n["short"]["pct_shares"] == 0.075 and n["borrow"]["tier"] == "hard to borrow" and n["market_cap"] == 5e9
    assert by["9024.T"]["short"]["below_threshold"] == 0.005 and by["9024.T"]["borrow"] is None


def test_screen_filters_by_region_and_market(monkeypatch):
    us = ss.build_rows({"rows": [row("ACME", 1, BAD)]}, {}, {}, {}, {})
    world = ss.build_world_rows([wrow("7201.T", "JP", WBAD), {**wrow("SAP.DE", "DE", WBAD), "region": "Europe"}], {})
    _patch_table(monkeypatch, us + world)
    assert {r["symbol"] for r in ss.screen(min_cap=1e9)["rows"]} == {"ACME", "7201.T", "SAP.DE"}
    assert [r["symbol"] for r in ss.screen(min_cap=1e9, countries=["JP"])["rows"]] == ["7201.T"]
    assert [r["symbol"] for r in ss.screen(min_cap=1e9, regions=["Europe"])["rows"]] == ["SAP.DE"]
    m = ss.screen(min_cap=1e9)["markets"]
    assert dict(m["Asia-Pacific"])["JP"] == 1 and dict(m["Americas"])["US"] == 1
