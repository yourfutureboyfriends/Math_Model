"""Per-book risk limits: each book's exposure as a fraction of the fund's NAV, evaluated next to the firm limits,
recorded in the limit history under their own keys, and part of the pre-trade decision; stored per fund."""
import pytest

from api.calculations.limits import (BOOK_METRICS, book_limit_sets, book_metrics, evaluate_limits, flatten_book_limits,
                                     merge_limits, pretrade_check)

POS = [{"symbol": "AAPL", "book": "Equity L/S", "market_value": 120_000}, {"symbol": "aapl", "book": "Equity L/S", "market_value": 30_000},
       {"symbol": "MSFT", "book": "Equity L/S", "market_value": -50_000}, {"symbol": "TLT", "book": "Macro", "market_value": 200_000},
       {"symbol": "XYZ", "book": "Macro", "market_value": None}]


def test_book_metrics_net_names_inside_a_book_and_use_fund_nav():
    m = book_metrics(POS, 1_000_000)
    assert m["Equity L/S"] == pytest.approx({"gross_exposure": 0.20, "net_exposure_abs": 0.10, "single_name": 0.15, "top5": 0.20})
    assert m["Macro"]["gross_exposure"] == pytest.approx(0.20)
    assert book_metrics(POS, 0)["Macro"] == {k: None for k in BOOK_METRICS}


def test_book_limits_evaluate_with_the_firm_and_flag_the_book():
    sets = book_limit_sets({"Equity L/S": {"single_name": {"soft": 0.10, "hard": 0.12}, "gross_exposure": {"soft": 0.5, "hard": 0.4}},
                            "Credit": {"gross_exposure": {"soft": 0.3, "hard": 0.5}}, "Macro": {"var95_1d": {"soft": 0.1, "hard": 0.2}}})
    assert sets["Equity L/S"]["gross_exposure"]["soft"] == 0.4                     # soft capped at hard
    assert "Macro" not in sets                                                       # VaR isn't a book limit
    bm, bl = flatten_book_limits(book_metrics(POS, 1_000_000), sets)
    assert bm["book:Credit:gross_exposure"] == 0.0                                  # a limited book with no positions
    ev = evaluate_limits(bm, bl)
    by = {r["metric"]: r for r in ev["limits"]}
    assert by["book:Equity L/S:single_name"]["status"] == "BREACH"
    assert by["book:Equity L/S:single_name"]["label"] == "Equity L/S · Largest single name"
    assert ev["overall"] == "BREACH"
    firm = evaluate_limits({**{"single_name": 0.15}, **bm}, {**merge_limits(None), **bl})
    assert {r["metric"] for r in firm["breaches"]} == {"book:Equity L/S:single_name"}   # 15% is a firm WARN, a book BREACH


def test_pretrade_blocks_a_trade_that_breaches_its_book_but_not_the_firm():
    sets = book_limit_sets({"Equity L/S": {"single_name": {"soft": 0.10, "hard": 0.12}}})
    b_m, bl = flatten_book_limits(book_metrics(POS[:3], 1_000_000), sets)
    after = POS[:3] + [{"symbol": "MSFT", "book": "Equity L/S", "market_value": -90_000}]   # MSFT short to 14%
    a_m, _ = flatten_book_limits(book_metrics(after, 1_000_000), sets)
    r = pretrade_check(b_m, a_m, bl)
    assert r["decision"] == "PASS"                                                  # AAPL 15% was already the largest
    after2 = POS[:3] + [{"symbol": "AAPL", "book": "Equity L/S", "market_value": 10_000}]
    r2 = pretrade_check(b_m, flatten_book_limits(book_metrics(after2, 1_000_000), sets)[0], bl)
    assert r2["decision"] == "BLOCK" and "Equity L/S · Largest single name" in r2["reasons"][0]


def test_book_limits_are_stored_per_fund(tmp_path, monkeypatch):
    from api import fund_store, funds
    paths = {"main": str(tmp_path / "main.db"), "bifs": str(tmp_path / "bifs.db")}
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: paths[fund_id or funds.current()])
    if hasattr(fund_store, "_ready"):
        fund_store._ready.clear()
    fund_store.set_book_limits("Macro", {"gross_exposure": {"soft": 0.5, "hard": 0.7}})
    assert fund_store.get_book_limits() == {"Macro": {"gross_exposure": {"soft": 0.5, "hard": 0.7}}}
    tok = funds.CURRENT.set("bifs")
    try:
        assert fund_store.get_book_limits() == {}
    finally:
        funds.CURRENT.reset(tok)
    fund_store.set_book_limits("Macro", {})
    assert fund_store.get_book_limits() == {}


def test_http_book_limits_need_the_risk_role_and_allow_slashes_in_book_names(tmp_path, monkeypatch):
    import secrets
    from fastapi.testclient import TestClient
    import api.core.app_db as app_db
    import api.core.auth as auth
    from api import funds
    from api.core import accounts
    db = str(tmp_path / "app.db")
    monkeypatch.setattr(app_db, "app_db_path", lambda: db)
    monkeypatch.setattr(auth, "get_db_path", lambda: db)
    monkeypatch.setattr(funds, "FUNDS_DIR", tmp_path / "funds")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: str(tmp_path / f"{fund_id or funds.current()}.db"))
    accounts.invalidate_cache(); accounts.migrate()
    pw = {u: "Book-" + secrets.token_urlsafe(16) for u in ("risk", "analyst")}
    for u, p in pw.items():
        accounts.set_password(u, p)
    accounts.invalidate_cache()
    from api.main import app
    with TestClient(app) as c:
        def h(u):
            r = c.post("/api/auth/login", data={"username": u, "password": pw[u]})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['access_token']}"}
        body = {"single_name": {"soft": 0.08, "hard": 0.1}}
        assert c.put("/api/v1/risk/book-limits/Equity%20L%2FS", json=body, headers=h("analyst")).status_code == 403
        r = c.put("/api/v1/risk/book-limits/Equity%20L%2FS", json=body, headers=h("risk"))
        assert r.status_code == 200, r.text
        assert r.json() == {"book": "Equity L/S", "limits": {"single_name": {"soft": 0.08, "hard": 0.1}}}
        assert c.put("/api/v1/risk/book-limits/Macro", json={"var95_1d": {"soft": 0.01, "hard": 0.02}}, headers=h("risk")).status_code == 400
        assert c.get("/api/v1/risk/book-limits", headers=h("analyst")).json()["limits"]["Equity L/S"]["single_name"]["hard"] == 0.1
    accounts.invalidate_cache()
