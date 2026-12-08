"""Catalyst calendar for the book (api/holdings_calendar.py): the event-only implied move from the expiries either side
of a report, money at stake, ex-dividend cash (a short pays), pitch catalysts in the window, macro events, ordering and
the holdings without an earnings date — offline."""
import math
from datetime import date, timedelta

import pytest

from api import holdings_calendar as hc

TODAY = date(2026, 11, 25)


def test_event_move_from_two_expiries():
    m = hc.event_move(0.40, 10, 0.60, 20)                              # σ²T: 0.36·20/365 − 0.16·10/365
    assert m["move"] == pytest.approx(math.sqrt((0.36 * 20 - 0.16 * 10) / 365)) and m["basis"].startswith("event only")
    to_exp = hc.event_move(None, None, 0.5, 30)
    assert to_exp["move"] == pytest.approx(0.5 * math.sqrt(30 / 365)) and "first expiry after" in to_exp["basis"]
    assert hc.event_move(0.9, 10, 0.3, 20)["basis"].startswith("to the first expiry")        # negative event variance
    assert hc.event_move(0.4, 10, None, None)["move"] is None


def test_earnings_move_picks_the_expiries_around_the_report(monkeypatch):
    # dates relative to today: expiries already past are skipped, so fixed dates expired on 4 Dec 2026 (§91)
    d = lambda n: (date.today() + timedelta(days=n)).isoformat()      # noqa: E731
    chains = {None: {"expirations": [d(-5), d(9), d(16), d(23)]},
              d(9): {"atm_iv": 0.45, "days": 9}, d(16): {"atm_iv": 0.70, "days": 16}}
    monkeypatch.setattr(hc, "_chain", lambda s, e=None: chains[e])
    m = hc.earnings_move("NVDA", d(14))
    assert m["expiries"] == [d(9), d(16)]
    assert m["move"] == pytest.approx(math.sqrt((0.49 * 16 - 0.2025 * 9) / 365))


def test_calendar_for_a_book(monkeypatch):
    from api.marketdata import corporate
    acts = {"NVDA": {"currency": "USD", "upcoming": [{"event": "Earnings", "date": "2026-12-09", "detail": "EPS est. 1.10"},
                                                     {"event": "Ex-dividend", "date": "2026-12-02"}], "dividends": [{"amount": 0.01}]},
            "INTC": {"currency": "USD", "upcoming": [{"event": "Ex-dividend", "date": "2026-12-05"}], "dividends": [{"amount": 0.125}]},
            "TLT": {"currency": "USD", "upcoming": [{"event": "Earnings", "date": "2027-03-01"}], "dividends": []}}
    monkeypatch.setattr(corporate, "actions", lambda s: acts[s])
    monkeypatch.setattr(hc, "earnings_move", lambda s, d: {"move": 0.08, "basis": "event only (expiries either side)"})
    monkeypatch.setattr(hc, "macro_events", lambda today, end: [{"date": "2026-12-09", "kind": "macro", "title": "FOMC decision", "position": None}])
    pos = [{"symbol": "NVDA", "quantity": 2000, "market_value": 360_000, "book": "Equity"},
           {"symbol": "INTC", "quantity": -5000, "market_value": -110_000, "book": "Equity"},
           {"symbol": "TLT", "quantity": 3000, "market_value": 264_000, "book": "Macro"}]
    pitches = [{"id": 7, "symbol": "NVDA", "status": "approved", "current": {"catalysts": [
        {"event": "GTC keynote", "expected_date": "2026-12-15", "date_confidence": "scheduled"},
        {"event": "Far away", "expected_date": "2027-06-01", "date_confidence": "estimated"}]}}]
    o = hc.build(pos, 10_000_000, 45, TODAY, pitches)
    kinds = [(e["date"], e["kind"]) for e in o["events"]]
    assert kinds == [("2026-12-02", "ex_dividend"), ("2026-12-05", "ex_dividend"), ("2026-12-09", "macro"), ("2026-12-09", "earnings"),
                     ("2026-12-15", "pitch_catalyst")]
    earn = next(e for e in o["events"] if e["kind"] == "earnings")
    assert earn["at_stake"] == pytest.approx(360_000 * 0.08) and earn["position"]["weight"] == pytest.approx(0.036)
    intc = next(e for e in o["events"] if e["title"].startswith("INTC"))
    assert intc["cash"] == pytest.approx(-625.0)                                         # the short pays the dividend
    assert o["no_earnings_date"] == ["INTC"] and o["at_stake_total"] == pytest.approx(28_800)
    assert o["biggest"][0]["title"] == "NVDA earnings"
    assert next(e for e in o["events"] if e["kind"] == "pitch_catalyst")["pitch_id"] == 7
