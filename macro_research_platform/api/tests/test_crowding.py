"""Crowding (CRWD): which short source covers a listing, per-market short percentages, percentile ranks within markets,
the two scores and their labels, ASIC parsing, and screening. Synthetic inputs; no network."""
import pytest

from api.marketdata import crowding as cr


def test_short_market_by_listing():
    assert cr.short_market("AAPL", "US") == "US" and cr.short_market("SHEL.L", "GB") == "UK"
    assert cr.short_market("0700.HK", "CN") == "HK" and cr.short_market("7203.T", "JP") == "JP"
    assert cr.short_market("BHP.AX", "AU") == "AU"
    assert cr.short_market("SAP.DE", "DE") is None and cr.short_market("RY.TO", "CA") is None
    assert cr.short_market("PAYP", "JP") == "US"                       # a Japanese company listed in New York


def test_short_pct_per_market():
    from api.marketdata.core import _norm
    tables = {"US": {"ok": True, "data": {"AAPL": {"shares_short": 1e8, "days_to_cover": 3.0}, "BRKB": {"shares_short": 5e6, "days_to_cover": 1}}},
              "UK": {"ok": True, "data": {_norm("Ocado Group plc"): 0.08}},
              "HK": {"ok": True, "data": {700: 9e7}},
              "JP": {"ok": True, "data": {"7203": 0.012}},
              "AU": {"ok": True, "data": {"4DX": 0.12}},
              }
    assert cr.short_pct("AAPL", None, "US", 1e10, tables) == (0.01, 3.0)
    assert cr.short_pct("BRK-B", None, "US", 1e9, tables)[0] == 0.005          # FINRA's unseparated class shares
    assert cr.short_pct("OCDO.L", "Ocado Group plc", "UK", None, tables) == (0.08, None)
    assert cr.short_pct("SHEL.L", "Shell plc", "UK", None, tables) == (0.0, None)  # below the FCA's 0.2% publication level
    assert cr.short_pct("0700.HK", None, "HK", 9e9, tables) == (0.01, None)
    assert cr.short_pct("6758.T", None, "JP", None, tables) == (0.0, None)
    assert cr.short_pct("4DX.AX", None, "AU", None, tables) == (0.12, None)
    assert cr.short_pct("BHP.AX", None, "AU", None, tables) == (None, None)       # ASIC lists every stock: absent = unknown
    assert cr.short_pct("SAP.DE", None, None, None, tables) == (None, None)
    assert cr.short_pct("AAPL", None, "US", 1e10, {"US": {"ok": False, "data": {}}}) == (None, None)


def test_parse_asic():
    text = ("Product,Product Code,Reported Short Positions,Total Product in Issue,% of Total Product in Issue Reported as Short Positions\r\n"
            "4DMEDICAL LIMITED ORDINARY,4DX,74755127,603443777,12.38808483\r\nBAD,ZZZ,,,\r\n")
    assert cr.parse_asic(text) == {"4DX": pytest.approx(0.1238808483)}


def test_pct_ranks_within_groups_with_ties():
    r = cr.pct_ranks({"a": 1.0, "b": 2.0, "c": 2.0, "d": 3.0, "x": 5.0, "y": None},
                     {"a": "JP", "b": "JP", "c": "JP", "d": "JP", "x": "DE", "y": "JP"})
    assert r == {"a": 0.0, "b": 50.0, "c": 50.0, "d": 100.0, "x": None, "y": None}   # one DE stock can't be ranked


def test_labels():
    assert cr.label(85, 20) == "Crowded long" and cr.label(30, 90) == "Crowded short"
    assert cr.label(70, 70) == "Contested" and cr.label(60, None) is None


def _stock(sym, country="JP", region="Asia-Pacific", buy=8, hold=1, chg=0.5, price=120.0, avg=100.0, inst=0.6, shares=1e9):
    return {"symbol": sym, "name": sym, "country": country, "region": region, "sector": "Tech", "currency": "JPY",
            "price": price, "market_cap": price * shares, "shares_outstanding": shares, "held_institutions": inst,
            "change_52w": chg, "avg_200d": avg, "strong_buy": 0, "buy": buy, "hold": hold, "sell": 0, "strong_sell": 0}


def test_scores_rank_within_market_and_need_short_data(monkeypatch):
    monkeypatch.setattr(cr, "MIN_GROUP", 3)
    stocks = [_stock("HOT.T", buy=10, hold=0, chg=1.2, price=200, inst=0.9),           # loved, run up, owned, not shorted
              _stock("MID.T", buy=5, hold=5, chg=0.1, price=105, inst=0.5),
              _stock("COLD.T", buy=1, hold=8, chg=-0.4, price=70, inst=0.2),           # shunned, falling, heavily shorted
              _stock("SAP.DE", country="DE", region="Europe", chg=0.3)]                # alone in its market: ranked in Europe
    tables = {"JP": {"ok": True, "data": {"HOT": 0.0, "MID": 0.01, "COLD": 0.06}}}
    fees = {"HOT.T": 0.3, "MID.T": 0.5, "COLD.T": 12.0, "SAP.DE": 0.3}
    rows = {r["symbol"]: r for r in cr.score(stocks, tables, fees)}
    hot, cold = rows["HOT.T"], rows["COLD.T"]
    assert hot["long"] == 100.0 and hot["label"] == "Crowded long" and hot["short"] == 0.0
    assert cold["short"] == 100.0 and cold["label"] == "Crowded short" and cold["long"] == 0.0
    assert cold["inputs"]["buy_share"] == pytest.approx(1 / 9) and cold["inputs"]["short_pct"] == 0.06
    assert rows["SAP.DE"]["rank_group"] == "region:Europe" and rows["SAP.DE"]["short"] is None
    assert rows["SAP.DE"]["long"] is None                                            # nothing else in Europe to rank against
    unrated = cr.score([_stock("A.T"), _stock("B.T", buy=0, hold=0), _stock("C.T", chg=0.1)], tables, fees)
    assert next(r for r in unrated if r["symbol"] == "B.T")["long"] is None          # no ratings: no long score


def test_screen_and_one(monkeypatch):
    rows = [{"symbol": "A", "region": "Asia-Pacific", "country": "JP", "long": 90.0, "short": 10.0, "label": "Crowded long", "inputs": {"short_market": "JP"}},
            {"symbol": "B", "region": "Europe", "country": "DE", "long": 40.0, "short": None, "label": None, "inputs": {"short_market": None}},
            {"symbol": "C", "region": "Asia-Pacific", "country": "JP", "long": 70.0, "short": 72.0, "label": "Contested", "inputs": {"short_market": "JP"}}]
    b = {"date": "2026-12-06", "rows": rows, "markets": [], "short_sources": {"JP": {"source": "JPX"}}, "long_parts": {}, "short_parts": {},
         "source": "s", "method": "m", "evidence": "e"}
    monkeypatch.setattr(cr, "build", lambda: b)
    assert [r["symbol"] for r in cr.screen("long")["rows"]] == ["A", "C", "B"]
    assert [r["symbol"] for r in cr.screen("short")["rows"]] == ["C", "A"]          # B has no short data
    assert [r["symbol"] for r in cr.screen("contested")["rows"]] == ["C"]
    assert cr.screen("long", region="Europe")["matched"] == 1
    assert cr.one("a")["short_source"] == "JPX"
    with pytest.raises(LookupError):
        cr.one("ZZZ")
    with pytest.raises(ValueError):
        cr.screen("sideways")
