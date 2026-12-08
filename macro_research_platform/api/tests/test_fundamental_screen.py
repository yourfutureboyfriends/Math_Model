"""Fundamental screener (FSCR): metrics from XBRL facts, valuation and momentum, sector percentiles, screening, the
EDGAR form index and saved screens with entry alerts. Synthetic facts and a scratch database; no network."""
import json
from datetime import date

import pytest

from api.marketdata import fundamental_screen as fs


# ── Synthetic XBRL facts ──────────────────────────────────────────────────────────────────────────────────────────────
QUARTERS = [("2024-01-01", "2024-03-31"), ("2024-04-01", "2024-06-30"), ("2024-07-01", "2024-09-30"),
            ("2024-10-01", "2024-12-31"), ("2025-01-01", "2025-03-31"), ("2025-04-01", "2025-06-30"),
            ("2025-07-01", "2025-09-30"), ("2025-10-01", "2025-12-31"), ("2026-01-01", "2026-03-31"),
            ("2026-04-01", "2026-06-30")]


def _filed(end: str) -> str:
    y, m, _ = end.split("-")
    return f"{int(y) + (m == '12')}-{'02' if m == '12' else f'{int(m) + 1:02d}'}-10"


def _flow(values, annual=True):
    """3-month facts per quarter (10-Q, or 10-K for the December quarter's year) plus fiscal-year totals."""
    pts = []
    for (s, e), v in zip(QUARTERS, values):
        pts.append({"start": s, "end": e, "val": v, "accn": f"a-{e}", "form": "10-Q", "filed": _filed(e)})
    if annual:
        for y in (2024, 2025):
            tot = sum(v for (s, e), v in zip(QUARTERS, values) if e.startswith(str(y)))
            pts.append({"start": f"{y}-01-01", "end": f"{y}-12-31", "val": tot, "accn": f"k-{y}", "form": "10-K",
                        "filed": f"{y + 1}-02-10"})
    return {"units": {"USD": pts}}


def _inst(values):
    return {"units": {"USD": [{"end": e, "val": v, "accn": f"a-{e}", "form": "10-Q", "filed": _filed(e)}
                              for (_, e), v in zip(QUARTERS, values)]}}


def make_facts(rev_growth=0.025, shares=1_000_000_000):
    rev = [100e6 * (1 + rev_growth) ** i for i in range(10)]
    gaap = {
        "Revenues": _flow(rev),
        "GrossProfit": _flow([r * 0.6 for r in rev]),
        "OperatingIncomeLoss": _flow([r * 0.25 for r in rev]),
        "NetIncomeLoss": _flow([r * 0.2 for r in rev]),
        "NetCashProvidedByUsedInOperatingActivities": _flow([r * 0.22 for r in rev]),
        "PaymentsToAcquirePropertyPlantAndEquipment": _flow([r * 0.04 for r in rev]),
        "EarningsPerShareDiluted": {"units": {"USD/shares": _flow([r * 0.2 / shares for r in rev])["units"]["USD"]}},
        "PaymentsOfDividends": _flow([r * 0.05 for r in rev]),
        "PaymentsForRepurchaseOfCommonStock": _flow([r * 0.05 for r in rev]),
        "InterestExpense": _flow([1e6] * 10),
        "Assets": _inst([1e9] * 10),
        "StockholdersEquity": _inst([5e8] * 10),
        "CashAndCashEquivalentsAtCarryingValue": _inst([1e8] * 10),
        "LongTermDebt": _inst([2e8] * 10),
        "AssetsCurrent": _inst([3e8] * 10),
        "LiabilitiesCurrent": _inst([1.5e8] * 10),
    }
    dei = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"end": "2025-07-20", "val": shares * 1.02, "accn": "c1", "form": "10-Q", "filed": "2025-08-10", "frame": "CY2025Q2I"},
        {"end": "2026-07-20", "val": shares, "accn": "c2", "form": "10-Q", "filed": "2026-07-10", "frame": "CY2026Q2I"}]}}}
    return {"entityName": "Synthetic Co", "facts": {"us-gaap": gaap, "dei": dei}}


TODAY = date(2026, 8, 1)


def test_fundamentals_from_facts():
    f = fs.fundamentals(make_facts(), today=TODAY)
    assert f["period_end"] == "2026-06-30" and f["basis"] == "ttm"
    rev = sum(100e6 * 1.025 ** i for i in range(6, 10))
    assert f["revenue"] == pytest.approx(rev)
    assert f["revenue_growth"] == pytest.approx(1.025 ** 4 - 1, rel=1e-6)
    assert f["gross_margin"] == pytest.approx(0.6) and f["operating_margin"] == pytest.approx(0.25)
    assert f["fcf_margin"] == pytest.approx(0.18)
    assert f["roe"] == pytest.approx(0.2 * rev / 5e8)
    assert f["debt_to_equity"] == pytest.approx(0.4)
    assert f["current_ratio"] == pytest.approx(2.0)
    assert f["interest_coverage"] == pytest.approx(0.25 * rev / 4e6)
    assert f["share_change_1y"] == pytest.approx(1 / 1.02 - 1)
    assert f["shares_source"] == "cover page"
    assert f["revenue_acceleration"] == pytest.approx(0, abs=1e-9)        # constant growth: no acceleration
    assert f["accruals"] == pytest.approx((0.2 - 0.22) * rev / 1e9)
    assert 0 <= f["piotroski"] <= 9


def test_inactive_company_is_dropped():
    assert fs.fundamentals(make_facts(), today=date(2028, 6, 1)) is None


def test_share_count_falls_back_when_cover_is_stale():
    facts = make_facts()
    facts["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"] = [
        {"end": "2011-04-29", "val": 941481, "accn": "old", "form": "10-Q", "filed": "2011-05-06"}]
    facts["facts"]["us-gaap"]["CommonStockSharesOutstanding"] = {"units": {"shares": [
        {"end": "2026-06-30", "val": 9e8, "accn": "x", "form": "10-Q", "filed": "2026-07-10"}]}}
    sc = fs.share_count(facts, "2026-06-30")
    assert sc["shares"] == 9e8 and sc["source"] == "balance sheet"
    del facts["facts"]["us-gaap"]["CommonStockSharesOutstanding"]
    assert fs.share_count(facts, "2026-06-30")["shares"] is None          # nothing current → no valuation, not a wrong one


def test_price_metrics_valuation_and_momentum():
    f = fs.fundamentals(make_facts(), today=TODAY)
    closes = [100.0] * 30 + [100 + i * 0.5 for i in range(230)]
    pm = fs.price_metrics(f, closes[-1], closes, [1e6] * len(closes), "Industrials")
    mcap = closes[-1] * 1e9
    assert pm["market_cap"] == pytest.approx(mcap)
    assert pm["pe"] == pytest.approx(mcap / f["net_income"])
    assert pm["enterprise_value"] == pytest.approx(mcap + 2e8 - 1e8)
    assert pm["ret_12_1"] == pytest.approx(closes[-22] / closes[-253] - 1)
    assert pm["off_52w_high"] == pytest.approx(0)
    assert pm["adv_20d"] == pytest.approx(sum(c * 1e6 for c in closes[-20:]) / 20)


def test_price_metrics_guards():
    f = fs.fundamentals(make_facts(), today=TODAY)
    loss = {**f, "net_income": -1e6, "ebit": -1e6}
    pm = fs.price_metrics(loss, 50.0, None, None, "Industrials")
    assert pm["pe"] is None and pm["ev_ebit"] is None and pm["earnings_yield"] < 0
    bank = fs.price_metrics(f, 50.0, None, None, "Financials")
    assert bank["enterprise_value"] is None and bank["ev_ebit"] is None and bank["pe"] is not None
    split = fs.price_metrics(f, 50.0, None, None, "Industrials", class_spread=1500)
    assert split["market_cap"] is None and "share classes" in split["note"].lower()


@pytest.mark.parametrize("sic,sector", [(3571, "Information Technology"), (2834, "Health Care"), (1311, "Energy"),
                                        (6021, "Financials"), (6798, "Real Estate"), (4911, "Utilities"),
                                        (5812, "Consumer Discretionary"), (5411, "Consumer Staples"),
                                        (7372, "Information Technology"), (4813, "Communication Services"),
                                        (3711, "Consumer Discretionary"), (3721, "Industrials"), (6770, None), ("", None)])
def test_sic_sector(sic, sector):
    assert fs.sic_sector(sic) == sector


def _rows():
    rows = []
    for i in range(10):
        rows.append({"symbol": f"T{i}", "name": f"Tech {i}", "sector": "Information Technology", "roic": i / 10,
                     "market_cap": (i + 1) * 1e9, "pe": None if i == 0 else 10 + i})
    for i in range(3):                                                    # too few peers to rank
        rows.append({"symbol": f"U{i}", "name": f"Util {i}", "sector": "Utilities", "roic": 0.05, "market_cap": 1e9, "pe": 15})
    for r in rows:
        for k in fs.METRIC_KEYS:
            r.setdefault(k, None)
    fs.add_percentiles(rows)
    return {"rows": rows, "built_at": "b1", "price_date": "2026-08-01"}


def test_sector_percentiles():
    t = _rows()
    tech = {r["symbol"]: r for r in t["rows"]}
    assert tech["T0"]["pct"]["roic"] == 0 and tech["T9"]["pct"]["roic"] == 100
    assert "roic" not in tech["U0"]["pct"]                                # 3 peers: no percentile


def test_run_spec_filters_sort_and_validation():
    t = _rows()
    r = fs.run_spec({"filters": [{"metric": "roic", "pct_min": 50}], "sort": "market_cap", "desc": True}, t)
    assert r["symbols"] == ["T9", "T8", "T7", "T6", "T5"]
    r = fs.run_spec({"filters": [{"metric": "roic", "min": 0.04, "max": 0.06}], "sectors": ["Utilities"]}, t)
    assert r["matched"] == 3
    r = fs.run_spec({"filters": [], "sort": "pe", "desc": False}, t)
    assert r["symbols"][0] == "T1" and "T0" in r["symbols"][-4:]         # blanks sort last
    with pytest.raises(ValueError):
        fs.run_spec({"filters": [{"metric": "nope", "min": 1}]}, t)
    with pytest.raises(ValueError):
        fs.run_spec({"filters": [{"metric": "roic", "pct_min": 150}]}, t)


def test_parse_form_index():
    text = """Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------
10-K        APPLE INC                                                     320193      2026-10-31  edgar/data/320193/x.txt
10-Q        APPLE INC                                                     320193      2026-08-01  edgar/data/320193/y.txt
8-K         APPLE INC                                                     320193      2026-11-05  edgar/data/320193/z.txt
SC 13G      SOMEONE                                                       111         2026-11-05  edgar/data/111/z.txt
10-Q/A      SMALL CO                                                      222         2026-11-02  edgar/data/222/z.txt
"""
    assert fs.parse_form_index(text) == {320193: "2026-10-31", 222: "2026-11-02"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "app.db")
    import api.core.app_db as app_db
    from api.marketdata import usertools
    monkeypatch.setattr(app_db, "app_db_path", lambda: path)
    monkeypatch.setattr(usertools, "_ready", False)
    monkeypatch.setattr(fs, "_db_ready", False)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("ALERT_SMTP_HOST", raising=False)
    return path


def test_saved_screen_records_entries_and_alerts(db, monkeypatch):
    t1 = _rows()
    monkeypatch.setattr(fs, "load_table", lambda: t1)
    spec = {"filters": [{"metric": "roic", "min": 0.75}]}
    s = fs.save("ana", "High ROIC", spec, alert=True)
    assert s["count"] == 2 and s["entered"] == []                        # T8, T9 are the baseline
    t2 = json.loads(json.dumps(t1))
    t2["built_at"] = "b2"
    next(r for r in t2["rows"] if r["symbol"] == "T5")["roic"] = 0.9      # T5 enters
    next(r for r in t2["rows"] if r["symbol"] == "T8")["roic"] = 0.1      # T8 leaves
    assert fs.evaluate_saved(t2) == 1
    s = fs.list_saved("ana")[0]
    assert s["entered"] == ["T5"] and s["exited"] == ["T8"] and s["count"] == 2
    from api.marketdata import usertools
    alerts = usertools.triggered_unseen("ana")
    assert len(alerts) == 1 and alerts[0]["kind"] == "screen_entry" and "T5" in alerts[0]["triggered_text"]
    assert fs.evaluate_saved(t2) == 0                                     # same build: not re-evaluated
    assert fs.list_saved("bob") == []
    with pytest.raises(LookupError):
        fs.delete("bob", s["id"])                                         # someone else's screen
    fs.delete("ana", s["id"])
    assert fs.list_saved("ana") == []


def test_screen_entry_alerts_cannot_be_created_by_hand(db):
    from api.marketdata import usertools
    with pytest.raises(ValueError):
        usertools.create_alert("ana", "AAPL", "screen_entry", 0)


def test_bank_revenue_and_ebit_fallbacks():
    facts = make_facts()
    g = facts["facts"]["us-gaap"]
    rev = g.pop("Revenues")
    g.pop("GrossProfit")
    g.pop("OperatingIncomeLoss")
    g["InterestIncomeExpenseNet"] = rev
    g["NoninterestIncome"] = _flow([10e6] * 10)
    g["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"] = _flow([20e6] * 10)
    f = fs.fundamentals(facts, today=TODAY)
    assert f["revenue"] == pytest.approx(sum(100e6 * 1.025 ** i for i in range(6, 10)) + 40e6)
    assert f["ebit"] == pytest.approx(80e6 + 4e6)                         # pretax + interest expense


def test_pre_revenue_company_is_kept():
    facts = make_facts()
    for k in ("Revenues", "GrossProfit"):
        facts["facts"]["us-gaap"].pop(k)
    f = fs.fundamentals(facts, today=TODAY)
    assert f is not None and f["revenue"] is None and f["operating_margin"] is None and f["roe"] is not None


# ── Foreign filers: IFRS tags, reporting currency, 20-F annual reports ────────────────────────────────────────────────
def _ifrs_facts(ccy="JPY", with_halves=False):
    """An IFRS filer reporting annually on 20-F (fiscal year to March), optionally with half-year 6-K figures."""
    def flow(vals_by_year, half=None):
        pts = []
        for y, v in vals_by_year.items():
            pts.append({"start": f"{y - 1}-04-01", "end": f"{y}-03-31", "val": v, "accn": f"f{y}", "form": "20-F", "filed": f"{y}-06-25"})
        for (s, e, v) in (half or []):
            pts.append({"start": s, "end": e, "val": v, "accn": f"h{e}", "form": "6-K", "filed": e[:4] + "-11-10"})
        return {"units": {ccy: pts}}

    def inst(v):
        return {"units": {ccy: [{"end": f"{y}-03-31", "val": v * (1 + 0.05 * (y - 2024)), "accn": f"f{y}", "form": "20-F",
                                 "filed": f"{y}-06-25"} for y in (2024, 2025, 2026)]}}
    rev = {2024: 1000.0, 2025: 1100.0, 2026: 1210.0}
    halves = [("2025-04-01", "2025-09-30", 600.0), ("2026-04-01", "2026-09-30", 700.0)] if with_halves else None
    src = {
        "Revenue": flow(rev, halves),
        "GrossProfit": flow({y: v * 0.5 for y, v in rev.items()}),
        "ProfitLossFromOperatingActivities": flow({y: v * 0.2 for y, v in rev.items()}),
        "ProfitLossAttributableToOwnersOfParent": flow({y: v * 0.1 for y, v in rev.items()}),
        "CashFlowsFromUsedInOperatingActivities": flow({y: v * 0.15 for y, v in rev.items()}),
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": flow({y: v * 0.05 for y, v in rev.items()}),
        "Assets": inst(2000.0), "EquityAttributableToOwnersOfParent": inst(1000.0), "CashAndCashEquivalents": inst(100.0),
        "LongtermBorrowings": inst(300.0), "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": inst(50.0),
        "Borrowings": inst(999999.0),                           # total borrowings must NOT be added on top
        "CurrentAssets": inst(600.0), "CurrentLiabilities": inst(400.0),
    }
    dei = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"end": "2026-03-31", "val": 100.0, "accn": "f2026", "form": "20-F", "filed": "2026-06-25"}]}}}
    return {"entityName": "Kaigai KK", "facts": {"ifrs-full": src, "dei": dei}}


def test_ifrs_filer_is_normalised():
    facts = _ifrs_facts()
    n, info = fs.normalize_facts(facts)
    assert info == {"currency": "JPY", "namespace": "ifrs-full", "foreign": True}
    assert {p["form"] for p in n["facts"]["us-gaap"]["Revenues"]["units"]["USD"]} == {"10-K"}
    f = fs.fundamentals(facts, today=date(2026, 8, 1))
    assert f["currency"] == "JPY" and f["foreign"] and f["basis"] == "fiscal year" and f["period_end"] == "2026-03-31"
    assert f["revenue"] == 1210.0 and f["revenue_growth"] == pytest.approx(0.1)        # in yen, not converted
    assert f["operating_margin"] == pytest.approx(0.2) and f["net_margin"] == pytest.approx(0.1)
    assert f["debt"] == pytest.approx((300 + 50) * 1.1)                                  # long + current, not total
    assert f["piotroski"] is not None


def test_us_gaap_usd_filer_untouched():
    facts = make_facts()
    n, info = fs.normalize_facts(facts)
    assert n is facts and info["currency"] == "USD" and not info["foreign"]


def test_ifrs_candidate_tags_are_merged_not_frozen():
    facts = _ifrs_facts()
    src = facts["facts"]["ifrs-full"]
    # the company stopped using "Revenue" after 2024 and switched to the contracts-with-customers tag
    later = [p for p in src["Revenue"]["units"]["JPY"] if p["end"] > "2024-03-31"]
    src["Revenue"]["units"]["JPY"] = [p for p in src["Revenue"]["units"]["JPY"] if p["end"] <= "2024-03-31"]
    src["RevenueFromContractsWithCustomers"] = {"units": {"JPY": later}}
    f = fs.fundamentals(facts, today=date(2026, 8, 1))
    assert f["period_end"] == "2026-03-31" and f["revenue"] == 1210.0


def test_half_year_reports_give_trailing_figures():
    se = __import__("api.providers.sec_edgar", fromlist=["x"])
    facts, _ = fs.normalize_facts(_ifrs_facts(with_halves=True))
    rows, _ = fs._series(se, facts, se.DURATION["revenue"])
    last = rows[-1]
    assert last["end"] == "2026-09-30"
    assert last["val"] == pytest.approx(700 + 1210 - 600)                                 # H1 + last year − prior H1


def test_ifrs_bank_revenue_is_net_interest_plus_fees():
    facts = _ifrs_facts(ccy="USD")
    src = facts["facts"]["ifrs-full"]
    rev = src.pop("Revenue")
    src["RevenueFromInterest"] = rev
    src["InterestExpense"] = {"units": {"USD": [{**p, "val": p["val"] * 0.4} for p in rev["units"]["USD"]]}}
    src["FeeAndCommissionIncomeExpense"] = {"units": {"USD": [{**p, "val": 100.0} for p in rev["units"]["USD"]]}}
    f = fs.fundamentals(facts, today=date(2026, 8, 1))
    assert f["revenue"] == pytest.approx(1210 * 0.6 + 100)
    assert f["interest_coverage"] is None                                                  # depositors' interest isn't debt cost


def test_foreign_valuation_uses_fx_and_listing_shares():
    f = fs.fundamentals(_ifrs_facts(), today=date(2026, 8, 1))
    pm = fs.price_metrics(f, 20.0, None, None, "Health Care", fx=150.0, listing_shares=50.0)   # 1 ADR = 2 shares
    assert pm["market_cap"] == pytest.approx(1000.0)
    assert pm["pe"] == pytest.approx(1000.0 / (121.0 / 150.0))
    no_adr = fs.price_metrics(f, 20.0, None, None, "Health Care", fx=150.0)
    assert no_adr["market_cap"] is None and "ADR" in no_adr["note"]
    no_fx = fs.price_metrics(f, 20.0, None, None, "Health Care", fx=None, listing_shares=50.0)
    assert no_fx["pe"] is None and "JPY" in no_fx["note"]
    silly = fs.price_metrics(f, 20.0, None, None, "Health Care", fx=150.0, listing_shares=1e9)   # implausible ratio
    assert silly["market_cap"] is None


def test_revenue_summed_from_components_when_no_total():
    facts = _ifrs_facts(ccy="USD")
    src = facts["facts"]["ifrs-full"]
    rev = src.pop("Revenue")["units"]["USD"]
    src["RevenueFromSaleOfGoods"] = {"units": {"USD": [{**p, "val": p["val"] * 0.9} for p in rev]}}
    src["RevenueFromRoyalties"] = {"units": {"USD": [{**p, "val": p["val"] * 0.1} for p in rev]}}
    f = fs.fundamentals(facts, today=date(2026, 8, 1))
    assert f["revenue"] == pytest.approx(1210.0) and f["revenue_growth"] == pytest.approx(0.1)


def test_ads_listing_of_a_10k_filer_based_abroad():
    f = fs.fundamentals(make_facts(), today=TODAY)                   # 1bn ordinary shares on the cover page
    pm = fs.price_metrics(f, 260.0, None, None, "Health Care", listing_shares=1e9 / 13, listing_required=False)
    assert pm["market_cap"] == pytest.approx(260.0 * 1e9 / 13)        # 1 ADS = 13 ordinary shares
    assert "13" in pm["ads_note"]
    same = fs.price_metrics(f, 20.0, None, None, "Health Care", listing_shares=1.02e9, listing_required=False)
    assert same["market_cap"] == pytest.approx(20.0 * 1e9) and "ads_note" not in same   # ordinary listing: filing count kept
    unknown = fs.price_metrics(f, 20.0, None, None, "Health Care", listing_required=False)
    assert unknown["market_cap"] == pytest.approx(20.0 * 1e9)


def test_company_record_flags_companies_based_abroad():
    assert fs._company_rec({"sic": "2834", "addresses": {"business": {"isForeignLocation": 1}}})["foreign_loc"]
    assert fs._company_rec({"sic": "2834", "stateOfIncorporation": "E9", "addresses": {}})["foreign_loc"]
    assert not fs._company_rec({"sic": "3571", "stateOfIncorporation": "CA", "addresses": {"business": {"stateOrCountry": "CA"}}})["foreign_loc"]


# ── Factor profile ────────────────────────────────────────────────────────────────────────────────────────────────────
def _factor_rows():
    rows = []
    for i in range(10):
        r = {k: None for k in fs.METRIC_KEYS}
        r.update(symbol=f"S{i}", sector="Industrials", earnings_yield=i / 100, ev_ebit=30 - i, pb=5 - i * 0.3,
                 roic=i / 20, volatility=0.5 - i * 0.03)
        rows.append(r)
    fs.add_percentiles(rows)
    fs.add_factor_scores(rows)
    return {r["symbol"]: r for r in rows}


def test_factor_scores_flip_lower_is_more_and_need_two_components():
    rows = _factor_rows()
    assert rows["S9"]["factor_value"] == 100 and rows["S0"]["factor_value"] == 0         # cheapest on all three
    assert rows["S9"]["factor_low_vol"] == 100                                             # lowest volatility
    assert rows["S9"]["factor_quality"] is None                                            # only ROIC known: 1 of 2 needed
    assert rows["S5"]["factor_growth"] is None and rows["S5"]["factor_momentum"] is None


def test_factor_evidence_verdicts(monkeypatch):
    from api.quant import alphalab
    runs = {"sp500": {"universe_label": "S&P 500", "as_of": "2026-12-02", "start": "2014-01",
                      "signals": [{"id": "value", "name": "Value", "ic_mean": 0.02, "ic_t": 2.1},
                                  {"id": "profitability", "name": "Profitability", "ic_mean": 0.01, "ic_t": 1.3},
                                  {"id": "momentum", "name": "Momentum", "ic_mean": -0.001, "ic_t": -0.03}]},
            "sp1000": None}
    monkeypatch.setattr(alphalab, "saved_result", lambda uni="sp500": runs[uni])
    ev = fs.factor_evidence()["factors"]
    assert ev["factor_value"]["verdict"] == "supported"
    assert ev["factor_quality"]["verdict"] == "weak"
    assert ev["factor_momentum"]["verdict"] == "no evidence"
    assert ev["factor_low_vol"]["tests"][0]["verdict"] == "not tested"                     # signal missing from the run


def test_profile_lookup(monkeypatch):
    rows = list(_factor_rows().values())
    monkeypatch.setattr(fs, "load_table", lambda: {"rows": rows, "built_at": "b", "price_date": "d"})
    monkeypatch.setattr(fs, "factor_evidence", lambda: {"factors": {f["key"]: {"verdict": "not tested", "tests": []} for f in fs.FACTORS}, "note": ""})
    p = fs.profile("s9")
    assert p["symbol"] == "S9" and p["peers"] == 10
    value = next(f for f in p["factors"] if f["key"] == "factor_value")
    assert value["score"] == 100 and {c["metric"] for c in value["components"]} >= {"earnings_yield", "ev_ebit"}
    assert fs.profile("NOPE")["available"] is False
