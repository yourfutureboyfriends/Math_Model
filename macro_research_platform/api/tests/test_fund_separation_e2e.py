"""End-to-end fund separation: the same people work in two funds over HTTP (the X-Fund header the app sends). Everything
written in one fund — positions, orders and the blotter, pitches and post-mortems, the restricted list, earnings calls,
team notes, baskets, documents, the audit log, Excel keys — is invisible from the other, in both directions; and a
person who isn't a member of a fund is refused on every one of those reads and writes."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

USERS = ("pm", "analyst", "risk")
PITCH = {"thesis": "Margins recover as input costs fall back.", "horizon_years": 1,
         "scenarios": {"bear": {"value": 80, "probability": 0.2}, "base": {"value": 120, "probability": 0.5},
                       "bull": {"value": 150, "probability": 0.3}},
         "kill_criteria": [{"type": "price_below", "level": 70, "description": "below 70"}]}
# every fund-scoped read, with how to pull the records out of its answer
READS = {
    "positions": ("/api/v1/portfolio/positions", lambda j: [p["symbol"] for p in j["positions"]]),
    "orders": ("/api/v1/orders", lambda j: [o["symbol"] for o in j["orders"]]),
    "pitches": ("/api/v1/pitches", lambda j: [p["symbol"] for p in j["pitches"]]),
    "restricted": ("/api/v1/compliance/lists", lambda j: [e["symbol"] for e in j["entries"]]),
    "earnings_calls": ("/api/v1/earnings-preview/calls", lambda j: [p["symbol"] for p in j["previews"]]),
    "post_mortems_due": ("/api/v1/post-mortems", lambda j: [d["symbol"] for d in j["due"]]),
    "team_notes": ("/api/v1/team/notes?target=desk", lambda j: [n["text"] for n in (j.get("notes") or j.get("threads") or [])]),
    "baskets": ("/api/v1/baskets", lambda j: [b["name"] for b in j["baskets"]]),
    "documents": ("/api/v1/fund-docs", lambda j: [d["name"] for d in j["documents"]]),
    "audit": ("/api/v1/audit/decisions", lambda j: [str(d) for d in j["decisions"]]),
}
# personal, not fund data: your own Excel keys in every fund, each labelled with its fund (so you can revoke any of them)
PERSONAL = {"excel_keys": ("/api/v1/xl-keys", lambda j: [k["name"] for k in j["keys"]])}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    import api.config as cfg
    import api.core.auth as auth
    from api import execution, funds
    from api.calculations import fx_accounting
    from api.core import accounts
    from api.handlers import market_handler, portfolio_analytics
    from api.oms import quotes
    from api.routers import fund as fund_router
    main_db = str(tmp_path / "main.db")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{main_db}")
    monkeypatch.setattr(cfg, "DATABASE_URL", f"sqlite:///{main_db}")
    monkeypatch.setattr(auth, "get_db_path", lambda: main_db)
    monkeypatch.setattr(funds, "FUNDS_DIR", tmp_path / "funds")
    from api import earnings_preview, post_mortems, restricted_list
    for m in (earnings_preview, post_mortems, restricted_list):
        m._ready.clear()
    accounts.invalidate_cache()
    accounts.migrate()
    accounts.create_user("outsider", "analyst", "Outsider")
    for u in USERS + ("outsider",):
        accounts.set_password(u, f"Sep-{u}-Pass-2026!x")

    async def pretrade(*a, **k):
        return {"decision": "PASS", "reasons": []}

    async def closes(sym):
        return [99.0, 100.0]
    monkeypatch.setattr(fund_router, "_run_pretrade", pretrade)
    monkeypatch.setattr(fund_router, "_last_bar_date", lambda s: None)
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)
    monkeypatch.setattr(portfolio_analytics, "_usd_per_unit", lambda s: ("USD", 1.0))
    monkeypatch.setattr(execution, "modelled_cost_bps", lambda s, q: {"half_spread_bps": 2.0, "impact_bps": 0.0,
                                                                     "tax_buy_bps": 0.0, "tax_sell_bps": 0.0})
    monkeypatch.setattr(fx_accounting, "fill_rates", lambda s, b: ("USD", 1.0, 1.0))
    monkeypatch.setattr(quotes, "live_quote", lambda s: quotes.classify_quote({"price": 100.0, "quote_time": time.time() - 2,
                                                                               "delay_minutes": 0}))
    from api.marketdata import security
    from api import holdings_calendar, pitch_scorecard
    next_report = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 20 * 86400))
    monkeypatch.setattr(security, "earnings", lambda s: {"symbol": s, "upcoming": [{"date": next_report, "eps_estimate": 2.0}],
                                                         "history": [], "estimates": {}, "source": "test"})
    monkeypatch.setattr(security, "history", lambda s, p, i: {"rows": []})
    monkeypatch.setattr(holdings_calendar, "earnings_move", lambda s, d: {"move": None, "basis": "test"})
    monkeypatch.setattr(pitch_scorecard, "score_one", lambda p, today=None: {"measurable": False, "reason": "test"})
    from api.main import app

    def client(user, fund=None):
        c = TestClient(app)
        c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user(user))}"
        if fund:
            c.headers["X-Fund"] = fund
        return c
    r = client("pm").post("/api/v1/funds", json={"id": "bifs", "name": "BIFS", "members": list(USERS), "base_currency": "GBP",
                                                  "capital": 250000})
    assert r.status_code == 200, r.text
    yield client, next_report
    accounts.invalidate_cache()
    for m in (earnings_preview, post_mortems, restricted_list):
        m._ready.clear()


def _write_everything(client, fund, tag, symbol, report_date):
    """One record of every kind in `fund`, each carrying `tag` or `symbol` so it can be told apart."""
    c = {u: client(u, fund) for u in USERS}
    ok = lambda r: (r.status_code == 200) or pytest.fail(f"{fund}: {r.request.method} {r.request.url.path} → {r.status_code} {r.text[:300]}")
    ok(c["pm"].post("/api/v1/portfolio/positions", json={"symbol": symbol, "quantity": 10, "avg_cost": 100}))
    ok(c["analyst"].post("/api/v1/orders", json={"symbol": symbol, "side": "BUY", "quantity": 5, "book": "Macro"}))
    p = c["analyst"].post("/api/v1/pitches", json={"symbol": symbol, "title": f"{tag} pitch", "body": PITCH})
    ok(p)
    pid = p.json()["id"]
    ok(c["analyst"].post(f"/api/v1/pitches/{pid}/submit"))
    ok(c["pm"].post(f"/api/v1/pitches/{pid}/decision", json={"decision": "approve", "notes": tag}))
    ok(c["pm"].post(f"/api/v1/pitches/{pid}/close"))
    ok(c["risk"].post("/api/v1/compliance/lists", json={"list": "restricted", "symbol": symbol, "reason": f"{tag} MNPI"}))
    ok(c["analyst"].post("/api/v1/earnings-preview", json={"symbol": symbol, "report_date": report_date, "view": "inline",
                                                          "plan": "hold"}))
    ok(c["analyst"].post("/api/v1/team/notes", json={"target": "desk", "text": f"{tag} note"}))
    ok(c["analyst"].post("/api/v1/baskets", json={"name": f"{tag} basket", "definition": {"members": [{"symbol": symbol}]}}))
    ok(c["analyst"].post("/api/v1/fund-docs", files={"file": (f"{tag}.txt", f"{tag} memo about {symbol}".encode(), "text/plain")}))
    ok(c["analyst"].post("/api/v1/xl-keys", json={"name": f"{tag} key"}))
    return c


def _seen(c, what):
    path, pick = READS[what]
    r = c.get(path)
    assert r.status_code == 200, f"{what}: {r.status_code} {r.text[:200]}"
    return pick(r.json())


def test_every_store_is_kept_apart_in_both_directions(world):
    client, report = world
    _write_everything(client, None, "MORIAH", "MSFT", report)
    _write_everything(client, "bifs", "BIFS", "AZN.L", report)
    for fund, own, other in ((None, ("MORIAH", "MSFT"), ("BIFS", "AZN.L")), ("bifs", ("BIFS", "AZN.L"), ("MORIAH", "MSFT"))):
        name = fund or "main"
        for what in READS:
            reader = client("risk" if what == "restricted" else "analyst", fund)
            got = " | ".join(map(str, _seen(reader, what)))
            if what == "audit":
                got = " | ".join(map(str, _seen(client("pm", fund), what)))
            assert any(x in got for x in own), f"{name}: its own {what} missing ({got[:200]})"
            assert not any(x in got for x in other), f"{name}: sees the other fund's {what}: {got[:300]}"
    # Excel keys are personal: each person sees their own (labelled with the fund), never a colleague's
    keys = client("analyst").get("/api/v1/xl-keys").json()["keys"]
    assert {(k["name"], k["fund"]) for k in keys} == {("MORIAH key", "main"), ("BIFS key", "bifs")}
    assert client("pm").get("/api/v1/xl-keys").json()["keys"] == []
    # the restricted list stops a name only in the fund that listed it
    assert client("analyst").get("/api/v1/compliance/check?symbol=AZN.L").json()["restricted"] is False
    assert client("analyst", "bifs").get("/api/v1/compliance/check?symbol=AZN.L").json()["restricted"] is True
    assert client("analyst", "bifs").get("/api/v1/compliance/check?symbol=MSFT").json()["restricted"] is False
    # settings stay apart
    assert client("pm").get("/api/v1/fund/settings").json()["base_currency"] == "USD"
    assert client("pm", "bifs").get("/api/v1/fund/settings").json()["base_currency"] == "GBP"


def test_excel_keys_read_only_their_own_fund(world):
    client, _ = world
    client("pm").post("/api/v1/portfolio/positions", json={"symbol": "MSFT", "quantity": 10, "avg_cost": 100})
    client("pm", "bifs").post("/api/v1/portfolio/positions", json={"symbol": "AZN.L", "quantity": 7, "avg_cost": 100})
    k_main = client("analyst").post("/api/v1/xl-keys", json={"name": "main"}).json()["key"]
    k_bifs = client("analyst", "bifs").post("/api/v1/xl-keys", json={"name": "bifs"}).json()["key"]
    raw = TestClient(__import__("api.main", fromlist=["app"]).app)

    def held(key, fund_header=None):
        h = {"X-MT-Key": key}
        if fund_header:
            h["X-Fund"] = fund_header                         # a header can't move a key to another fund
        r = raw.get("/api/xl/v1/positions", headers=h)
        assert r.status_code == 200, r.text
        return str(r.json())
    assert "MSFT" in held(k_main) and "AZN.L" not in held(k_main)
    assert "AZN.L" in held(k_bifs) and "MSFT" not in held(k_bifs)
    assert "AZN.L" not in held(k_main, "bifs")


def test_a_non_member_is_refused_everywhere(world):
    client, report = world
    pm = client("pm")
    assert pm.post("/api/v1/funds", json={"id": "corp-b", "name": "Corporation B", "members": ["pm"]}).status_code == 200
    out = client("outsider", "corp-b")
    for what, (path, _) in {**READS, **PERSONAL}.items():
        assert out.get(path).status_code == 403, f"{what} readable by a non-member"
    writes = [("/api/v1/portfolio/positions", {"symbol": "X", "quantity": 1, "avg_cost": 1}),
              ("/api/v1/orders", {"symbol": "X", "side": "BUY", "quantity": 1, "book": "Macro"}),
              ("/api/v1/pitches", {"symbol": "X", "body": PITCH}),
              ("/api/v1/compliance/lists", {"list": "restricted", "symbol": "X", "reason": "x"}),
              ("/api/v1/earnings-preview", {"symbol": "X", "report_date": report, "view": "inline", "plan": "hold"}),
              ("/api/v1/team/notes", {"target": "desk", "text": "x"}),
              ("/api/v1/xl-keys", {"name": "x"})]
    for path, body in writes:
        assert out.post(path, json=body).status_code == 403, f"{path} writable by a non-member"
    assert client("outsider", "nope").get("/api/v1/portfolio/positions").status_code == 404
    assert "corp-b" not in {f["id"] for f in client("outsider").get("/api/v1/funds").json()["funds"]}
    # signed out, a fund header gives nothing
    anon = TestClient(__import__("api.main", fromlist=["app"]).app)
    assert anon.get("/api/v1/portfolio/positions", headers={"X-Fund": "corp-b"}).status_code == 401


def test_fund_events_go_to_that_funds_own_audit_log(world):
    """Creating a private fund, changing its members or its logo is recorded in that fund's log — not in the fund the
    administrator happened to be working in, whose members must not learn a private fund's name or member list."""
    client, _ = world
    pm = client("pm")
    assert pm.post("/api/v1/funds", json={"id": "corp-b", "name": "Corporation B", "members": ["pm"]}).status_code == 200
    from api.core import accounts
    accounts.create_user("boss", "admin", "Boss")
    accounts.set_password("boss", "Sep-boss-Pass-2026!x")
    admin = client("boss")
    assert admin.put("/api/v1/funds/corp-b", json={"members": ["pm", "risk"]}).status_code == 200
    main_log = str(pm.get("/api/v1/audit/decisions").json()["decisions"])
    assert "corp-b" not in main_log and "Corporation B" not in main_log
    own = pm.get("/api/v1/audit/decisions", headers={"X-Fund": "corp-b"}).json()["decisions"]
    acts = {d["action"]: d for d in own}
    assert {"fund_created", "fund_updated"} <= set(acts)
    assert acts["fund_updated"]["before_state"]["members"] == ["pm"] and acts["fund_updated"]["after_state"]["members"] == ["pm", "risk"]
