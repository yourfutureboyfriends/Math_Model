"""Official meeting schedules (api/cb_schedules.py): each page's decision days, and the next-decision fill-in."""
from api import cb_schedules as C

ECB = """<dl><dt>16/12/2026</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1)</dd>
<dt>17/12/2026</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</dd>
<dt>17/12/2026</dt><dd>Press conference following the Governing Council meeting of the ECB in Frankfurt</dd>
<dt>24/02/2027</dt><dd>Governing Council of the ECB: non-monetary policy meeting (virtual)</dd>
<dt>11/10/2028</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt</dd>
<dt>12/10/2028</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</dd></dl>"""
BOE = """<h2>2026 confirmed dates</h2><p>Thursday 5 February</p><p>February MPC Summary and minutes</p><p>and</p>
<p>Thursday 17 December</p><p>Next due: 17 December 2026</p><h2>2027 confirmed dates</h2><p>Thursday 4 February</p>
<h2>2028 provisional dates</h2><p>Thursday 3 February</p>"""
BOJ = """<table><caption>Table : 2026</caption><tr><th>Date of MPM</th></tr>
<tr><td>Jan. 22 (Thurs.), 23 (Fri.) [PDF 171KB]</td><td>x</td></tr><tr><td>Dec. 17 (Thurs.), 18 (Fri.)</td><td>-</td></tr></table>
<table><caption>Table : 2027</caption><tr><td>Mar. 17
  (Wed.), 18 (Thurs.)</td></tr><tr><td>Mar. 31 (Wed.), Apr. 1 (Thurs.)</td></tr></table>"""


def test_each_banks_page_gives_its_decision_days():
    assert C.parse_ecb(ECB) == ["2026-12-17", "2028-10-12"]       # not day 1, the press conference or non-monetary
    assert C.parse_boe(BOE) == ["2026-02-05", "2026-12-17", "2027-02-04"]   # confirmed only
    assert C.parse_boj(BOJ) == ["2026-01-23", "2026-12-18", "2027-03-18", "2027-04-01"]


def test_next_decision_and_an_unreadable_page(monkeypatch):
    monkeypatch.setattr(C, "_cache", {})
    assert C.next_decision("Bank of Japan", "2026-12-06", fetch=lambda u: BOJ) == "2026-12-18"
    monkeypatch.setattr(C, "_cache", {})

    def down(url):
        raise ConnectionError("offline")
    assert C.next_decision("ECB", "2026-12-06", fetch=down) is None
    assert C.decision_dates("Bank of Canada") == []                 # not read (its page refuses automated requests)


def test_the_calendar_fills_the_date_from_the_schedule(monkeypatch):
    from api.handlers import cb_decisions
    from api.marketdata import econ
    monkeypatch.setattr(econ, "calendar", lambda *a, **k: {"events": []})
    monkeypatch.setattr(C, "next_decision", lambda bank, today=None, fetch=None: {"ECB": "2026-12-17"}.get(bank))
    rows = {r["bank"]: r for r in cb_decisions.next_decisions()["banks"]}
    assert rows["ECB"]["date"] == "2026-12-17" and rows["ECB"]["date_source"] == "the bank's published meeting schedule"
    assert rows["Bank of England"]["date"] is None and "weekly feed" in rows["Bank of England"]["note"]
