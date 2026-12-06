"""Worldwide event feeds: earnings-calendar and history parsing, EPS surprises, the reporting calendar, and price
reactions to reports whose date was recorded in advance. A scratch snapshot database and synthetic prices; no network."""
from datetime import date

import pytest

from api.marketdata import consensus_snapshots as cs
from api.marketdata import world_events as we
from api.tests.test_consensus_snapshots import STOCKS, result

TS = lambda d: int(date.fromisoformat(d).strftime("%s")) + 43200          # noon UTC on that day


def earn(next_day="2026-12-20", q="2026-09-30", act=65.28, est=56.38, hist_beats=(1, 1, 0, 1)):
    r = result()
    hist = [{"quarter": {"raw": TS(q)}, "epsActual": {"raw": act if i == 3 else (2.0 if b else 1.0)},
             "epsEstimate": {"raw": est if i == 3 else 1.5}, "surprisePercent": {"raw": (act - est) / est if i == 3 else 0.1}}
            for i, b in enumerate(hist_beats)]
    r["calendarEvents"] = {"earnings": {"earningsDate": [TS(next_day)] if next_day else []}}
    r["earningsHistory"] = {"history": hist}
    return r


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "MIN_INTERVAL", 0)
    return tmp_path / "c.sqlite"


def test_parse_earnings():
    e = cs.parse_earnings(earn())
    assert e["next_date"] == "2026-12-20" and e["last_quarter"] == "2026-09-30"
    assert e["eps_actual"] == 65.28 and e["surprise"] == pytest.approx((65.28 - 56.38) / 56.38)
    assert e["beats_4"] == 3 and e["quarters"] == 4
    assert cs.parse_earnings({}) is None
    assert cs.parse_earnings({"calendarEvents": {"earnings": {"earningsDate": []}}, "earningsHistory": {"history": []}}) is None


def test_surprises_and_calendar(db):
    stocks = [STOCKS[0], STOCKS[1], {**STOCKS[0], "symbol": "OLD.T"}, {**STOCKS[0], "symbol": "ZERO.T"}]
    data = {"7203.T": earn(act=65.28, est=56.38), "SAP.DE": earn(next_day="2026-12-09", act=1.5, est=1.83),
            "OLD.T": earn(q="2026-03-31", act=2.0, est=1.0), "ZERO.T": earn(act=0.5, est=0.001)}
    cs.run(today=date(2026, 12, 7), stocks=stocks, db=db, fetcher=lambda s: data[s])
    s = we.surprises(today=date(2026, 12, 7), db=db)
    assert [r["symbol"] for r in s["beats"]] == ["7203.T"] and [r["symbol"] for r in s["misses"]] == ["SAP.DE"]
    assert s["count"] == 2 and s["beat_share"] == 0.5                      # an old quarter and a near-zero estimate left out
    assert s["excluded_large"] == ["ZERO.T"]
    assert we.surprises(region="Europe", today=date(2026, 12, 7), db=db)["count"] == 1
    c = we.calendar(days=14, today=date(2026, 12, 7), db=db)
    assert [r["symbol"] for r in c["rows"]][:2] == ["SAP.DE", "7203.T"] and c["rows"][0]["eps_estimate"] == 2.5   # 0q consensus
    assert we.calendar(days=5, today=date(2026, 12, 7), db=db)["count"] == 1
    with pytest.raises(LookupError):
        we.surprises(db=db.parent / "empty.sqlite")


def test_reaction_window():
    days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"]
    stock = list(zip(days, [100, 100, 110, 112, 115]))
    bench = list(zip([d for d in days if d != "2026-12-04"], [1000, 1000, 1010, 1020]))   # index shut on the 4th
    r = we.reaction(stock, bench, "2026-12-03")
    assert r["reaction_day"] == "2026-12-03" and r["window_complete"]
    assert r["excess_return"] == pytest.approx(0.12 - 0.01)                # 100 → 112 vs 1000 → 1010 (carried over)
    assert r["drift_since"] == pytest.approx(115 / 112 - 1 - (1020 / 1010 - 1), abs=1e-4)
    assert we.reaction(stock, bench, "2026-11-01") is None                  # no session before the report


def test_reactions_need_dates_known_in_advance(db, monkeypatch):
    from api.marketdata import security
    monkeypatch.setattr(security, "home_benchmark", lambda s: "^N225")
    stocks = [STOCKS[0], {**STOCKS[0], "symbol": "LATE.T"}]
    cs.run(today=date(2026, 12, 1), stocks=stocks[:1], db=db, fetcher=lambda s: earn(next_day="2026-12-03"))
    cs.run(today=date(2026, 12, 5), stocks=stocks, db=db, fetcher=lambda s: earn(next_day="2026-12-03"))  # LATE.T first seen after
    days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"]
    prices = {"7203.T": list(zip(days, [100, 100, 110, 112, 115])), "^N225": list(zip(days, [1000] * 5)),
              "LATE.T": list(zip(days, [10] * 5))}
    r = we.reactions(today=date(2026, 12, 8), db=db, prices=prices)
    assert r["count"] == 1 and r["up"][0]["symbol"] == "7203.T" and r["up"][0]["excess_return"] == pytest.approx(0.12)
    assert r["up"][0]["benchmark"] == "^N225"
    empty = we.reactions(today=date(2026, 12, 2), db=db, prices=prices)
    assert empty["count"] == 0 and "recorded" in empty["note"]


def test_build_rejects_unknown_kind():
    with pytest.raises(ValueError):
        we.build("gossip")
