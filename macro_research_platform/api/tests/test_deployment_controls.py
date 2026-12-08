import asyncio
import base64
import hashlib
from pathlib import Path

from cryptography.fernet import Fernet
from starlette.requests import Request


def test_compose_services_require_secrets():
    import yaml
    compose = yaml.safe_load((Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text())
    services = [s["environment"] for s in compose["services"].values()
                if any(v.startswith("JWT_SECRET=") for v in s.get("environment", []))]
    assert services
    for env in services:
        for name in ("JWT_SECRET", "MFA_ENCRYPTION_KEY"):
            assert any(v.startswith(name + "=${" + name + ":?") for v in env)


def test_migrate_enrolled_and_pending_secrets(tmp_path, monkeypatch):
    from api.core import accounts, auth, mfa
    from api import config
    monkeypatch.setattr(auth, "get_db_path", lambda: str(tmp_path / "accounts.db"))
    accounts.migrate()
    mfa.migrate()
    legacy = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"totp:old").digest()))
    with mfa._conn() as c:
        user = c.execute("SELECT username FROM users LIMIT 1").fetchone()[0]
        c.execute("UPDATE users SET totp_secret=?, totp_pending=? WHERE username=?",
                  (legacy.encrypt(b"enrolled").decode(), legacy.encrypt(b"pending").decode(), user))
    assert mfa.migrate_legacy_secrets("old") == 2
    monkeypatch.setattr(config, "JWT_SECRET", "rotated")
    assert mfa.migrate_legacy_secrets("unused") == 0
    row = mfa._user(user)
    assert [mfa._dec(row[k]) for k in ("totp_secret", "totp_pending")] == ["enrolled", "pending"]


def test_unexpected_error_hides_exception_and_returns_request_id():
    from api.main import global_exception_handler
    request = Request({"type": "http", "state": {"request_id": "test-request-id"}})
    response = asyncio.run(global_exception_handler(request, RuntimeError("private-details")))
    assert response.status_code == 500
    assert b"private-details" not in response.body
    assert response.headers["X-Request-ID"] == "test-request-id"


def test_database_url_and_worker_count(monkeypatch):
    import pytest
    from api import config
    from api.core.app_db import app_db_path
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://host/db")
    with pytest.raises(ValueError, match="SQLite"):
        app_db_path()
    assert '"--workers", "1"' in (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()


def test_fund_membership_is_explicit():
    from api.funds import can_open
    user = {"role": "pm", "username": "alice"}
    assert not can_open(user, {"members": []})
    assert can_open(user, {"members": ["alice"]})
    assert can_open({"role": "admin"}, {"members": []})


def test_realtime_transports_refuse_invalid_token():
    from fastapi.testclient import TestClient
    from api.main import app, connect
    with TestClient(app).websocket_connect("/ws/prices") as socket:
        socket.send_json({"token": "invalid"})
        assert socket.receive()["code"] == 1008
    assert asyncio.run(connect("fixture", {}, {"token": "invalid"})) is False


def test_cors_denies_unlisted_origin():
    from fastapi.testclient import TestClient
    from api.main import app
    response = TestClient(app).options("/api/auth/me", headers={
        "Origin": "http://localhost:64821", "Access-Control-Request-Method": "GET"})
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_concurrent_chain_and_worm_export(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock
    from api import audit_store, portfolio_store
    monkeypatch.setattr(portfolio_store, "_db_path", lambda: str(tmp_path / "fund.db"))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda i: audit_store.add_decision("test", str(i)), range(12)))
    assert audit_store.verify_chain()["verified"] == 12
    monkeypatch.setenv("AUDIT_WORM_BUCKET", "test-archive")
    monkeypatch.setenv("AUDIT_WORM_RETENTION_DAYS", "10")
    client = Mock()
    client.put_object.return_value = {"VersionId": "fixture"}
    assert audit_store.archive_verified_entries(client)["count"] == 12
    assert client.put_object.call_args.kwargs["ObjectLockMode"] == "COMPLIANCE"
    assert audit_store.archive_verified_entries(client)["count"] == 0
    with portfolio_store._conn() as conn:
        conn.execute("DROP TRIGGER decision_log_no_update")
        conn.execute("UPDATE decision_log SET rationale='changed' WHERE id=3")
    assert audit_store.verify_chain() == {"valid": False, "first_invalid_id": 3, "verified": 2}


def test_linux_requires_docker_unless_explicitly_overridden(monkeypatch):
    import pytest
    from api.quant import sandbox
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    monkeypatch.setattr(sandbox, "docker_status", lambda: {"docker": False})
    monkeypatch.delenv("ALLOW_UNSAFE_LOCAL_SANDBOX", raising=False)
    with pytest.raises(RuntimeError, match="Docker"):
        sandbox._execution_backend()
    monkeypatch.setenv("ALLOW_UNSAFE_LOCAL_SANDBOX", "1")
    assert not sandbox._execution_backend()["docker"]


def test_liquidity_cost_uses_account_currency(monkeypatch):
    import pytest
    from api import fund_store, portfolio_store
    from api.handlers import portfolio_analytics as analytics
    monkeypatch.setattr(fund_store, "get_settings", lambda: {"base_currency": "GBP"})
    monkeypatch.setattr(portfolio_store, "list_positions", lambda book: [{"symbol": "ABC.L", "quantity": 5}])
    monkeypatch.setattr(analytics, "_usd_per_unit", lambda symbol: ("GBp", None))
    bars = {str(100+i): {"h": 110+i, "l": 95+i, "c": 100+i, "v": 10000} for i in range(30)}
    monkeypatch.setattr(analytics, "_bars", lambda *args: bars)
    result = analytics.liquidity(var_1d=10)
    assert result["gross_market_value"] == pytest.approx(6.45)
    assert result["currency"] == "GBP"
    assert result["lvar"]["lvar"] == pytest.approx(10 + result["exit_cost_stressed_total"], abs=.01)


def test_encrypted_backup_round_trip(tmp_path, monkeypatch):
    import sqlite3
    from api import backup
    from database import db
    source = tmp_path / "macro_platform.db"
    with sqlite3.connect(source) as c:
        c.execute("CREATE TABLE evidence (value INTEGER)")
        c.execute("INSERT INTO evidence VALUES (42)")
    monkeypatch.setattr(db, "DB_PATH", source)
    monkeypatch.setattr(backup, "RECORDS", ())
    key = Fernet.generate_key()
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", key.decode())
    monkeypatch.setenv("BACKUP_ENCRYPTED_COPY_DIR", str(tmp_path / "offsite"))
    result = backup.run_backup(tmp_path / "backups")
    assert result["ok"], result["errors"]
    encrypted = tmp_path / "offsite" / result["day"] / "macro_platform.db.fernet"
    restored = tmp_path / "restored.db"
    restored.write_bytes(Fernet(key).decrypt(encrypted.read_bytes()))
    with sqlite3.connect(restored) as c:
        assert c.execute("SELECT value FROM evidence").fetchone() == (42,)


def test_audit_failure_propagates(monkeypatch):
    import pytest
    from api import audit_store, governance
    from api.core import web
    def unavailable(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(audit_store, "add_decision", unavailable)
    with pytest.raises(OSError):
        web.audit("user", "edit", "changed")
    with pytest.raises(OSError):
        governance._audit("edit", "changed", "user", "fund")
