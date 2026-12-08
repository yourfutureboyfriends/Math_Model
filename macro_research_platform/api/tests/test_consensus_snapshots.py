"""Daily consensus snapshots (CONS): parsing Yahoo's consensus, storing a day per stock, reruns filling gaps, coverage by
country, revisions on Yahoo's and our own history, the share-basis guard, and the stop on repeated failures.
A fake fetcher and a scratch database; no network."""
from datetime import date

import pytest

from api.marketdata import consensus_snapshots as cs


def result(eps=10.0, eps_7d=10.0, eps_30d=9.0, n=12, end="2027-03-31", target=120.0, ccy="JPY"):
    trend = lambda period, e: {"period": period, "endDate": end, "earningsEstimate": {
        "avg": {"raw": e}, "low": e * 0.9, "high": e * 1.1, "numberOfAnalysts": n, "yearAgoEps": 8.0, "earningsCurrency": ccy},
        "revenueEstimate": {"avg": 1e12, "numberOfAnalysts": n - 1},
        "epsTrend": {"7daysAgo": eps_7d, "30daysAgo": eps_30d, "60daysAgo": 8.5, "90daysAgo": 8.0},
        "epsRevisions": {"upLast7days": 1, "upLast30days": 4, "downLast7Days": 0, "downLast30days": 1}}
    return {"earningsTrend": {"trend": [trend("0q", eps / 4), trend("+1q", eps / 4), trend("0y", eps), trend("+1y", eps * 1.1),
                                        {"period": "+5y", "growth": 0.1}]},
            "financialData": {"financialCurrency": ccy, "currentPrice": 100.0, "targetMeanPrice": target, "targetMedianPrice": target,
                              "targetHighPrice": 150.0, "targetLowPrice": 90.0, "recommendationMean": 1.8, "numberOfAnalystOpinions": n,
                              "returnOnEquity": 0.15, "operatingMargins": 0.2, "debtToEquity": 45.0, "freeCashflow": 5e10,
                              "revenueGrowth": 0.08},
            "recommendationTrend": {"trend": [{"period": "0m", "strongBuy": 3, "buy": 5, "hold": 3, "sell": 1, "strongSell": 0},
                                              {"period": "-1m", "strongBuy": 9}]},
            "summaryDetail": {"previousClose": 100.0, "marketCap": 1e12, "fiftyDayAverage": 95.0, "twoHundredDayAverage": 80.0,
                              "fiftyTwoWeekHigh": 110.0, "fiftyTwoWeekLow": 70.0, "beta": 0.9, "currency": ccy},
            "defaultKeyStatistics": {"sharesOutstanding": 1e10, "floatShares": 9e9, "heldPercentInstitutions": 0.4,
                                     "heldPercentInsiders": 0.05, "52WeekChange": 0.25}}


STOCKS = [{"symbol": "7203.T", "name": "Toyota", "country": "JP", "region": "Asia-Pacific", "market_class": "Developed", "sector": "Autos", "currency": "JPY"},
          {"symbol": "SAP.DE", "name": "SAP", "country": "DE", "region": "Europe", "market_class": "Developed", "sector": "Tech", "currency": "EUR"},
          {"symbol": "NOEST.XX", "name": "Uncovered", "country": "EE", "region": "Europe", "market_class": "Frontier", "sector": None, "currency": "EUR"}]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "MIN_INTERVAL", 0)
    monkeypatch.setattr(cs.time, "sleep", lambda s: None)
    return tmp_path / "cons.sqlite"


def test_parse_keeps_four_periods_targets_and_ratings():
    est, tgt = cs.parse(result())
    assert [r["period"] for r in est] == ["0q", "+1q", "0y", "+1y"]           # +5y growth row ignored
    fy = est[2]
    assert fy["eps_avg"] == 10.0 and fy["eps_low"] == 9.0 and fy["eps_n"] == 12 and fy["currency"] == "JPY"
    assert fy["eps_30d"] == 9.0 and fy["up_30d"] == 4 and fy["down_7d"] == 0 and fy["rev_avg"] == 1e12
    assert tgt["target_mean"] == 120.0 and tgt["strong_buy"] == 3 and tgt["rec_mean"] == 1.8
    assert cs.parse({}) == ([], None)


def test_run_records_a_day_and_rerun_only_fills_gaps(db):
    calls, sap = [], {"n": 0}

    def fetcher(sym):
        calls.append(sym)
        if sym == "SAP.DE":
            sap["n"] += 1
            if sap["n"] <= 2:
                raise RuntimeError("timeout")                               # fails both tries on the first run
        return None if sym == "NOEST.XX" else result()
    r = cs.run(today=date(2026, 12, 7), stocks=STOCKS, db=db, fetcher=fetcher)
    assert r["date"] == "2026-12-07" and r["with_estimates"] == 1 and r["failed"] == 1
    assert r["by_country"]["JP"] == {"universe": 1, "with_estimates": 1, "with_targets": 1}
    calls.clear()
    r = cs.run(today=date(2026, 12, 7), stocks=STOCKS, db=db, fetcher=fetcher)
    assert "7203.T" not in calls and "SAP.DE" in calls                         # Toyota already recorded today
    assert r["with_estimates"] == 2 and r["failed"] == 0
    o = cs.overview(db=db)
    assert o["days_recorded"] == 1 and o["latest"]["with_estimates"] == 2
    jp = next(c for c in o["countries"] if c["country"] == "JP")
    assert jp["share"] == 1.0 and jp["avg_analysts"] == 12 and jp["region"] == "Asia-Pacific"
    assert next(c for c in o["countries"] if c["country"] == "EE")["with_estimates"] == 0


def test_run_stops_when_the_source_keeps_refusing(db, monkeypatch):
    monkeypatch.setattr(cs, "MAX_CONSECUTIVE_FAILS", 2)
    monkeypatch.setattr(cs, "WORKERS", 1)
    many = [{**STOCKS[0], "symbol": f"S{i}.T"} for i in range(10)]
    seen = []

    def refuse(sym):
        seen.append(sym)
        raise RuntimeError("429")
    r = cs.run(today=date(2026, 12, 7), stocks=many, db=db, fetcher=refuse)
    assert r["note"] and "Stopped early" in r["note"] and len(set(seen)) == 2
    assert cs.status()["state"] == "error"


def test_revisions_yahoo_basis_and_share_basis_guard(db):
    stocks = STOCKS[:2] + [{**STOCKS[0], "symbol": "RELIANCE.NS", "country": "IN"}]
    data = {"7203.T": result(eps=10.0, eps_7d=10.0, eps_30d=9.0), "SAP.DE": result(eps=5.0, eps_7d=5.0, eps_30d=5.5, ccy="EUR"),
            "RELIANCE.NS": result(eps=68.7, eps_7d=36.1, eps_30d=33.3, ccy="INR")}      # trend on the pre-bonus share basis
    cs.run(today=date(2026, 12, 7), stocks=stocks, db=db, fetcher=lambda s: data[s])
    r = cs.revisions(db=db)
    assert [x["symbol"] for x in r["up"]] == ["7203.T", "SAP.DE"]
    assert r["up"][0]["change"] == pytest.approx(1 / 9, abs=1e-4) and r["down"][0]["symbol"] == "SAP.DE"
    assert r["up"][0]["unconfirmed"] is False                               # 4 analysts revised up
    assert r["excluded_inconsistent"] == ["RELIANCE.NS"]
    assert r["excluded_large"] == []
    assert {b["country"]: b["breadth"] for b in r["breadth"]} == {"JP": 1.0, "DE": -1.0}
    assert cs.revisions(db=db, region="Europe")["count"] == 1
    with pytest.raises(LookupError, match="history starts"):
        cs.revisions(db=db, basis="own_30d")
    with pytest.raises(ValueError):
        cs.revisions(db=db, period="5y")


def test_revisions_on_our_own_history_compare_like_periods(db):
    one = STOCKS[:1]
    cs.run(today=date(2026, 11, 2), stocks=one, db=db, fetcher=lambda s: result(eps=9.0))
    cs.run(today=date(2026, 12, 7), stocks=one, db=db, fetcher=lambda s: result(eps=9.9, eps_7d=9.9))
    r = cs.revisions(db=db, basis="own_30d")
    assert r["compare_date"] == "2026-11-02" and r["up"][0]["change"] == pytest.approx(0.1)
    # the fiscal year rolled over between snapshots: not comparable
    cs.run(today=date(2026, 12, 8), stocks=one, db=db, fetcher=lambda s: result(eps=12.0, eps_7d=12.0, end="2028-03-31"))
    assert cs.revisions(db=db, basis="own_30d")["count"] == 0


def test_history_for_one_stock(db):
    cs.run(today=date(2026, 12, 7), stocks=STOCKS[:1], db=db, fetcher=lambda s: result())
    cs.run(today=date(2026, 12, 8), stocks=STOCKS[:1], db=db, fetcher=lambda s: result(eps=10.5, eps_7d=10.4))
    h = cs.history("7203.t", db=db)
    assert h["name"] == "Toyota" and h["days"] == 2
    assert [x["eps_avg"] for x in h["estimates"]["0y"]] == [10.0, 10.5]
    with pytest.raises(LookupError):
        cs.history("ZZZ", db=db)


def test_zero_from_zero_analysts_is_no_estimate(db):
    r = result()
    for tr in r["earningsTrend"]["trend"]:
        if "earningsEstimate" in tr:
            tr["earningsEstimate"].update(avg=None, numberOfAnalysts=0)
            tr["revenueEstimate"].update(avg=0, numberOfAnalysts=0)
    est, _ = cs.parse(r)
    assert est == []
    out = cs.run(today=date(2026, 12, 7), stocks=STOCKS[:1], db=db, fetcher=lambda s: {"earningsTrend": r["earningsTrend"]})
    assert out["with_estimates"] == 0 and out["fetched"] == 1             # read, recorded as uncovered
    calls = []
    cs.run(today=date(2026, 12, 7), stocks=STOCKS[:1], db=db, fetcher=lambda s: calls.append(s) or None)
    assert calls == []                                                    # not asked again the same day


def test_implausible_revisions_are_set_aside(db):
    stocks = [{**STOCKS[0], "symbol": "SKYD"}, STOCKS[0]]
    data = {"SKYD": result(eps=6.0, eps_7d=6.0, eps_30d=1.0), "7203.T": result()}       # +500% in 30 days
    cs.run(today=date(2026, 12, 7), stocks=stocks, db=db, fetcher=lambda s: data[s])
    r = cs.revisions(db=db)
    assert [x["symbol"] for x in r["up"]] == ["7203.T"] and r["excluded_large"] == ["SKYD"]


def test_stats_recorded_for_every_market(db):
    st = cs.parse_stats(result())
    assert st["held_institutions"] == 0.4 and st["change_52w"] == 0.25 and st["avg_200d"] == 80.0 and st["shares_short"] is None
    assert cs.parse_stats({}) is None
    cs.run(today=date(2026, 12, 7), stocks=STOCKS[:1], db=db, fetcher=lambda s: result())
    c = cs._conn(db)
    row = dict(c.execute("SELECT * FROM stats WHERE symbol = '7203.T'").fetchone())
    assert row["date"] == "2026-12-07" and row["float_shares"] == 9e9 and row["currency"] == "JPY"


def test_fundamentals_recorded(db):
    fu = cs.parse_fundamentals(result())
    assert fu["roe"] == 0.15 and fu["debt_to_equity"] == 0.45 and fu["fin_currency"] == "JPY" and fu["free_cashflow"] == 5e10
    assert cs.parse_fundamentals({}) is None
    cs.run(today=date(2026, 12, 7), stocks=STOCKS[:1], db=db, fetcher=lambda s: result())
    row = dict(cs._conn(db).execute("SELECT * FROM fundamentals WHERE symbol = '7203.T'").fetchone())
    assert row["operating_margin"] == 0.2 and row["revenue_growth"] == 0.08


def test_sector_from_profile_and_kept_across_runs(db):
    r = result()
    r["summaryProfile"] = {"sector": "Consumer Cyclical", "industry": "Auto Manufacturers"}
    assert cs.parse_profile(r) == {"sector": "Consumer Discretionary", "industry": "Auto Manufacturers"}
    no_sector = [{**STOCKS[0], "sector": None}]
    cs.run(today=date(2026, 12, 7), stocks=no_sector, db=db, fetcher=lambda s: r)
    row = cs._conn(db).execute("SELECT sector, industry FROM stocks WHERE symbol = '7203.T'").fetchone()
    assert tuple(row) == ("Consumer Discretionary", "Auto Manufacturers")
    cs.run(today=date(2026, 12, 8), stocks=no_sector, db=db, fetcher=lambda s: result())   # universe still has no sector
    assert cs._conn(db).execute("SELECT sector FROM stocks WHERE symbol = '7203.T'").fetchone()[0] == "Consumer Discretionary"


def test_fill_profiles(db):
    cs.run(today=date(2026, 12, 7), stocks=[{**STOCKS[1], "sector": None}], db=db, fetcher=lambda s: result())
    n = cs.fill_profiles(db=db, fetcher=lambda s: {"summaryProfile": {"sector": "Technology", "industry": "Software"}})
    assert n == 1 and cs._conn(db).execute("SELECT sector FROM stocks WHERE symbol = 'SAP.DE'").fetchone()[0] == "Information Technology"
