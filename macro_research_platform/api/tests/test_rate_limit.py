"""Per-client rate limits for anonymous traffic and the login route (api/core/rate_limit.py)."""
from api.core import rate_limit as rl


def test_bucket_refills_over_time():
    rl.reset()
    assert rl.take("t", "c", 2, now=0.0) == 0 and rl.take("t", "c", 2, now=0.0) == 0
    wait = rl.take("t", "c", 2, now=0.0)
    assert 29 < wait <= 30                               # 2/min: one token every 30 s
    assert rl.take("t", "c", 2, now=31.0) == 0
    assert rl.take("t", "other", 2, now=0.0) == 0        # buckets are per client


def test_login_and_anonymous_limits_over_http(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api.core import accounts
    from api.main import app
    monkeypatch.setattr(auth, "get_db_path", lambda: str(tmp_path / "u.db"))
    accounts.invalidate_cache()
    accounts.migrate()
    rl.reset()
    monkeypatch.setenv("RATE_LIMIT_DISABLED", "0")
    monkeypatch.setenv("RATE_LIMIT_LOGIN_PER_MIN", "2")
    monkeypatch.setenv("RATE_LIMIT_ANON_PER_MIN", "3")
    c = TestClient(app)
    codes = [c.post("/api/auth/login", data={"username": "nobody", "password": "x"}).status_code for _ in range(3)]
    assert codes[-1] == 429 and 429 not in codes[:2]
    r = None
    for _ in range(4):
        r = c.get("/api/port-info")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    rl.reset()
    accounts.invalidate_cache()
