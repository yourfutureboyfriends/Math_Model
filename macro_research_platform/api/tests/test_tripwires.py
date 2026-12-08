"""KPI tripwires: field alerts on a company's reported figures (fund:SYMBOL:metric) — validation, readable values and
alert text, firing when a new filing moves the figure, the new-filing tripwire, and the stock panel's suggestions.
A synthetic fundamental table and a scratch database; no network."""
import json

import pytest

from api.marketdata import field_alerts as fa
from api.marketdata import fundamental_screen as fs
from api.marketdata import tripwires
from api.marketdata import usertools


def table(gross=0.44, nd=1.0, filed="2026-11-01", period="2026-09-30"):
    return {"built_at": "b", "rows": [{"symbol": "ACME", "cik": 1, "name": "Acme", "sector": "Industrials",
                                       "gross_margin": gross, "operating_margin": 0.2, "revenue_growth": 0.08,
                                       "fcf_margin": 0.1, "net_debt_to_ebitda": nd, "interest_coverage": 12.0,
                                       "share_change_1y": 0.01, "piotroski": 7, "filed": filed, "period_end": period,
                                       "pct": {"gross_margin": 70}}]}


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "app.db")
    import api.core.app_db as app_db
    monkeypatch.setattr(app_db, "app_db_path", lambda: path)
    monkeypatch.setattr(usertools, "_ready", False)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("ALERT_SMTP_HOST", raising=False)
    state = {"t": table(), "world": {}, "cons": {}}
    monkeypatch.setattr(fs, "load_table", lambda: state["t"])
    monkeypatch.setattr(fa, "_world_row", lambda sym: state["world"].get(sym))         # no live snapshot in tests
    monkeypatch.setattr(fa, "_cons_point", lambda sym, period: state["cons"].get((sym, period)))
    return state


def test_fund_fields_validate_label_and_format(db):
    assert fa.valid_field("fund:ACME:gross_margin")
    assert not fa.valid_field("fund:ACME:nonsense") and not fa.valid_field("fund:ZZZZ:gross_margin")
    assert not fa.valid_field("fund:acme:gross_margin")
    assert fa.field_label("fund:ACME:gross_margin") == "ACME gross margin"
    assert fa.field_label("fund:ACME:net_debt_to_ebitda") == "ACME net debt / EBITDA"
    assert fa.field_label("fund:ACME:roic") == "ACME ROIC" and fa.field_label("fund:ACME:pe") == "ACME P/E"
    assert fa.field_type("fund:ACME:filed") == "text" and fa.field_type("fund:ACME:pe") == "number"
    assert fa.value("fund:ACME:gross_margin") == 0.44
    assert fa.format_value("fund:ACME:gross_margin", 0.441) == "44.1%"
    assert fa.format_value("fund:ACME:net_debt_to_ebitda", 3.24) == "3.2×"
    assert fa.format_value("fund:ACME:market_cap", 2.5e9) == "$2.5B"
    assert fa.context("fund:ACME:gross_margin") == " — figures to 2026-09-30, filed 2026-11-01"
    assert fa.context("macro.vix") == ""


def test_tripwire_fires_when_a_new_filing_crosses_it(db):
    a = usertools.create_alert("ana", "fund:ACME:gross_margin", "field_below", 0.42)
    assert a["value_text"] == "42.0%" and a["symbol"] == "fund:ACME:gross_margin"
    assert usertools.check_alerts()["triggered"] == 0
    db["t"] = table(gross=0.415, filed="2026-12-05", period="2026-11-30")       # the next 10-Q lands
    assert usertools.check_alerts()["triggered"] == 1
    hit = usertools.triggered_unseen("ana")[0]
    assert hit["triggered_text"] == "ACME gross margin fell to 41.5% (below 42.0%) — figures to 2026-11-30, filed 2026-12-05"


def test_already_crossed_tripwire_is_refused_in_plain_units(db):
    with pytest.raises(ValueError, match="already 44.0%"):
        usertools.create_alert("ana", "fund:ACME:gross_margin", "field_below", 0.5)
    with pytest.raises(ValueError, match="fund:SYMBOL:metric"):
        usertools.create_alert("ana", "fund:ACME:made_up", "field_below", 0.5)


def test_new_filing_tripwire(db):
    usertools.create_alert("ana", "fund:ACME:filed", "field_changes", 0)
    assert usertools.check_alerts()["triggered"] == 0
    db["t"] = table(filed="2026-12-05")
    assert usertools.check_alerts()["triggered"] == 1
    assert "ACME new periodic filing changed: 2026-11-01 → 2026-12-05" in usertools.triggered_unseen("ana")[0]["triggered_text"]


def test_panel_lists_figures_suggestions_and_my_tripwires(db):
    p = tripwires.panel("acme", "ana")
    assert p["available"] and p["filed"] == "2026-11-01"
    gm = next(m for m in p["metrics"] if m["key"] == "gross_margin")
    assert gm["value_text"] == "44.0%" and gm["sector_pct"] == 70 and gm["unit"] == "pct"
    sug = {(s["metric"], s["kind"]): s for s in p["suggestions"]}
    assert sug[("gross_margin", "field_below")]["value"] == pytest.approx(0.42)
    assert ("revenue_growth", "field_below") in sug and ("net_debt_to_ebitda", "field_above") in sug
    assert ("filed", "field_changes") in sug
    usertools.create_alert("ana", "fund:ACME:gross_margin", "field_below", 0.42)
    usertools.create_alert("bob", "fund:ACME:piotroski", "field_below", 4)
    p = tripwires.panel("ACME", "ana")
    assert [t["metric"] for t in p["tripwires"]] == ["gross_margin"]           # only my own
    assert p["tripwires"][0]["current_text"] == "44.0%"
    assert ("gross_margin", "field_below") not in {(s["metric"], s["kind"]) for s in p["suggestions"]}
    assert tripwires.panel("ZZZZ", "ana")["available"] is False


def test_alert_listing_keeps_other_fields_working(db):
    usertools.create_alert("ana", "news", "news_mentions", 0)                     # a non-tripwire field alert
    rows = usertools.list_alerts("ana")
    assert rows[0]["value_text"] is None and json.dumps(rows)


WORLD = {"symbol": "7203.T", "name": "Toyota", "sector": "Consumer Discretionary", "date": "2026-12-06", "operating_margin": 0.075,
         "gross_margin": 0.17, "revenue_growth": 0.086, "debt_to_equity": 1.13, "current_ratio": 1.2, "buy_share": 0.79,
         "pct_sector": {"operating_margin": 32.0}}
EPS = {"date": "2026-12-06", "end_date": "2027-03-31", "eps_avg": 316.3, "eps_n": 18, "currency": "JPY"}


def test_world_and_consensus_tripwires(db):
    db["world"]["7203.T"] = WORLD
    db["cons"][("7203.T", "0y")] = EPS
    assert fa.fund_source("7203.T", "operating_margin") == "world" and fa.fund_source("7203.T", "eps_fy") == "cons"
    assert fa.fund_source("7203.T", "piotroski") is None                    # an SEC-only metric
    assert fa.fund_source("ACME", "gross_margin") == "sec"                  # US filers keep their SEC figures
    assert fa.field_label("fund:7203.T:operating_margin") == "7203.T operating margin"
    assert fa.field_label("fund:7203.T:eps_fy") == "7203.T consensus EPS, this fiscal year"
    assert fa.format_value("fund:7203.T:eps_fy", 316.3) == "316.3"
    assert "Yahoo figures recorded 2026-12-06" in fa.context("fund:7203.T:operating_margin")
    assert "18 analysts for the year to 2027-03-31" in fa.context("fund:7203.T:eps_fy")
    usertools.create_alert("ana", "fund:7203.T:eps_fy", "field_below", 300.0)
    usertools.create_alert("ana", "fund:7203.T:operating_margin", "field_below", 0.07)
    assert usertools.check_alerts()["triggered"] == 0
    db["cons"][("7203.T", "0y")] = {**EPS, "eps_avg": 295.0, "date": "2026-12-08"}     # analysts cut
    db["world"]["7203.T"] = {**WORLD, "operating_margin": 0.065}
    assert usertools.check_alerts()["triggered"] == 2
    texts = sorted(a["triggered_text"] for a in usertools.triggered_unseen("ana"))
    assert texts[0].startswith("7203.T consensus EPS, this fiscal year fell to 295 (below 300)")
    assert texts[1].startswith("7203.T operating margin fell to 6.5% (below 7.0%)")


def test_world_panel(db):
    db["world"]["7203.T"] = WORLD
    db["cons"][("7203.T", "0y")] = EPS
    p = tripwires.panel("7203.t", "ana")
    assert p["available"] and p["basis"]["source"] == "world" and "Yahoo figures recorded 2026-12-06" in p["basis"]["label"]
    keys = {m["key"] for m in p["metrics"]}
    assert {"operating_margin", "buy_share", "eps_fy"} <= keys and "piotroski" not in keys
    om = next(m for m in p["metrics"] if m["key"] == "operating_margin")
    assert om["value_text"] == "7.5%" and om["sector_pct"] == 32.0
    sug = {(s["metric"], s["kind"]): s["value"] for s in p["suggestions"]}
    assert sug[("operating_margin", "field_below")] == pytest.approx(0.055)
    assert sug[("eps_fy", "field_below")] == pytest.approx(316.3 * 0.95)
    assert ("current_ratio", "field_below") in sug and ("debt_to_equity", "field_above") not in sug   # already above 100%
