"""The Excel connection: personal read-only keys (fingerprint only stored, five per person, revoke, removed members and
disabled people cut off, rate limit), the /api/xl data routes answering inside the key's fund, and the add-in's HTTPS
server (serves only the add-in's files, forwards only /api/xl with only the key header)."""
import http.server
import json
import secrets
import shutil
import ssl
import subprocess
import threading
import urllib.request

import pytest
from fastapi.testclient import TestClient

from api import funds, xl_keys


@pytest.fixture()
def fundset(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    import api.core.app_db as app_db
    import api.core.auth as auth
    from api.core import accounts
    monkeypatch.setattr(app_db, "app_db_path", lambda: db)
    monkeypatch.setattr(auth, "get_db_path", lambda: db)
    monkeypatch.setattr(funds, "FUNDS_DIR", tmp_path / "funds")
    xl_keys._ready.clear()
    xl_keys._hits.clear()
    accounts.invalidate_cache()
    accounts.migrate()
    funds.create("tbifs", "Test BIFS", "admin", members=["pm"])
    yield db
    xl_keys._ready.clear()
    accounts.invalidate_cache()


def test_keys_store_only_a_fingerprint_and_check_the_owner(fundset, monkeypatch):
    import sqlite3
    k = xl_keys.create("pm", "tbifs", "Mac Excel")
    assert k["key"].startswith("mt_") and len(k["key"]) > 40
    raw = sqlite3.connect(fundset).execute("SELECT * FROM xl_keys").fetchall()
    assert k["key"] not in json.dumps(raw)                                      # the key itself is never stored
    who = xl_keys.verify(k["key"])
    assert who["username"] == "pm" and who["fund"] == "tbifs"
    assert xl_keys.list_for("pm")[0]["last_used_at"]
    with pytest.raises(PermissionError, match="not valid"):
        xl_keys.verify("mt_" + "x" * 40)
    with pytest.raises(PermissionError, match="required"):
        xl_keys.verify(None)
    funds.update("tbifs", members=["someone_else"]) if hasattr(funds, "update") else monkeypatch.setattr(
        funds, "can_open", lambda u, f: False)
    with pytest.raises(PermissionError, match="no longer a member"):
        xl_keys.verify(k["key"])


def test_limits_revoke_and_rate(fundset, monkeypatch):
    ks = [xl_keys.create("pm", "main", f"k{i}") for i in range(5)]
    with pytest.raises(ValueError, match="5 active keys"):
        xl_keys.create("pm", "main", "one more")
    xl_keys.revoke("pm", ks[0]["id"])
    with pytest.raises(PermissionError):
        xl_keys.verify(ks[0]["key"])
    with pytest.raises(LookupError):
        xl_keys.revoke("analyst", ks[1]["id"])                                  # only the owner revokes
    monkeypatch.setattr(xl_keys, "RATE_PER_MIN", 3)
    for _ in range(3):
        xl_keys.verify(ks[1]["key"])
    with pytest.raises(OverflowError):
        xl_keys.verify(ks[1]["key"])


@pytest.fixture()
def client(fundset, monkeypatch):
    from api.core import accounts
    pw = {"pm": "Xl-" + secrets.token_urlsafe(16)}
    accounts.set_password("pm", pw["pm"])
    accounts.invalidate_cache()
    from api.main import app
    with TestClient(app) as c:
        yield c, pw


def test_http_keys_and_data_in_the_keys_fund(client, monkeypatch):
    c, pw = client
    tok = c.post("/api/auth/login", data={"username": "pm", "password": pw["pm"]}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}", "X-Fund": "tbifs"}
    assert c.post("/api/v1/xl-keys", json={"name": "x"}).status_code == 401
    k = c.post("/api/v1/xl-keys", json={"name": "Mac"}, headers=h).json()
    assert k["fund"] == "tbifs" and c.get("/api/v1/xl-keys", headers=h).json()["keys"][0]["name"] == "Mac"
    from api.marketdata import workbench
    monkeypatch.setattr(workbench, "data_grid", lambda syms, flds: {"rows": [{"symbol": s, "price": 100.0 + i, "pe": None} for i, s in enumerate(syms)], "source": "Yahoo"})
    assert c.get("/api/xl/v1/field?symbols=AAPL").status_code == 401
    r = c.get("/api/xl/v1/field?symbols=aapl,msft&fields=price,pe", headers={"X-MT-Key": k["key"]}).json()
    assert r["values"] == [["symbol", "price", "pe"], ["AAPL", 100.0, None], ["MSFT", 101.0, None]]
    assert c.get("/api/xl/v1/field?symbols=AAPL&fields=nonsense", headers={"X-MT-Key": k["key"]}).status_code == 400
    from api import portfolio_store
    from api.routers import book
    seen = []
    monkeypatch.setattr(portfolio_store, "list_positions", lambda b=None: seen.append(funds.current()) or [{"symbol": "XOM"}])

    async def enrich(raw):
        return {"positions": [{"symbol": "XOM", "book": "Macro", "quantity": 10, "market_value": 1580.0}], "currency": "USD"}
    monkeypatch.setattr(book, "_enrich_positions", enrich)
    p = c.get("/api/xl/v1/positions", headers={"X-MT-Key": k["key"]}).json()
    assert seen == ["tbifs"] and p["values"][1][0] == "XOM" and p["values"][1][6] == 1580.0   # the key's fund, not main
    from api.handlers import macro_inputs

    class DS:
        dates, values = ["2019-12-01", "2020-01-01", "2020-02-01"], [1.0, None, 3.0]
    monkeypatch.setattr(macro_inputs, "_fetch_fred_history_sync", lambda sid, days: DS)
    s = c.get("/api/xl/v1/series?id=cpiaucsl&start=2020-01-01", headers={"X-MT-Key": k["key"]}).json()
    assert s["values"] == [["date", "CPIAUCSL"], ["2020-02-01", 3.0]]
    assert c.delete(f"/api/v1/xl-keys/{k['id']}", headers=h).status_code == 200
    assert c.get("/api/xl/v1/field?symbols=AAPL", headers={"X-MT-Key": k["key"]}).status_code == 401


@pytest.mark.skipif(not shutil.which("openssl"), reason="openssl not installed")
def test_addin_server_serves_its_files_and_forwards_only_the_excel_api(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-days", "1",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True)
    got = {}

    class Backend(http.server.BaseHTTPRequestHandler):
        def do_GET(self):                                                     # noqa: N802
            got["path"], got["headers"] = self.path, dict(self.headers)
            body = json.dumps({"values": [["symbol"], ["SPY"]]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass
    be = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Backend)
    threading.Thread(target=be.serve_forever, daemon=True).start()
    monkeypatch.setenv("MT_XL_BACKEND", f"http://127.0.0.1:{be.server_port}")
    spec = importlib.util.spec_from_file_location("xlsrv", Path(__file__).resolve().parents[2] / "scripts" / "excel_addin_server.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    srv = mod.make_server(0, str(cert), str(key))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"https://127.0.0.1:{srv.server_address[1]}"
    ctx = ssl.create_default_context(cafile=str(cert))                          # verified: the test trusts its own certificate
    try:
        m = urllib.request.urlopen(base + "/manifest.xml", context=ctx).read().decode()
        assert "<Namespace resid=\"Functions.Namespace\"/>" in m
        req = urllib.request.Request(base + "/api/xl/v1/field?symbols=SPY", headers={"X-MT-Key": "mt_abc", "Cookie": "secret=1", "Authorization": "Bearer t"})
        assert json.loads(urllib.request.urlopen(req, context=ctx).read())["values"][1] == ["SPY"]
        assert got["path"] == "/api/xl/v1/field?symbols=SPY"
        sent = {k.lower() for k in got["headers"]}
        assert "x-mt-key" in sent and "cookie" not in sent and "authorization" not in sent
        for bad in ("/api/v1/portfolio/positions", "/../api/main.py", "/README.md"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + bad, context=ctx)
            assert e.value.code == 404
    finally:
        srv.shutdown(); be.shutdown()
