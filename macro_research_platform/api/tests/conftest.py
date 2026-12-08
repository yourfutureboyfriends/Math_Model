"""Unit tests run without live FRED by default.

A full run fires hundreds of FRED requests; FRED answers bursts with 429/403 and then
blocks the IP, which took the running platform's data offline. Tests that need FRED skip
without a key. Set MACRO_LIVE_FRED=1 to run them against the real API.
"""
import os
import tempfile

# Installed first, before anything imports a module that touches data/ at import time (api/tests/_data_guard.py).
from api.tests import _data_guard
_data_guard.install()
# ML research stores (jobs, published results, ledgers) resolve through ML_RESEARCH_ROOT at import: a throwaway
# folder unless a test or the caller sets one (the default is the live data/processed/factor_research).
os.environ.setdefault("ML_RESEARCH_ROOT", tempfile.mkdtemp(prefix="macro_test_ml_research_"))

if os.environ.get("MACRO_LIVE_FRED") != "1":
    os.environ["FRED_API_KEY"] = ""

# Tests sign their own tokens: give them a test-only secret instead of reading the platform's real JWT_SECRET from
# .env (a fresh checkout has no .env, and api/config.py refuses to start without a secret outside ENVIRONMENT=test).
# api/config.py loads .env with override=False, so this value wins in every environment.
from cryptography.fernet import Fernet
os.environ["MFA_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["JWT_SECRET"] = "test-only-jwt-secret-not-for-production"

# Tests never touch the running platform's database: every module resolves the app database through DATABASE_URL
# (api/core/app_db.py), so point it at a throwaway file before anything imports the config. (Deploys, stops and audit
# entries from test runs were landing in the live audit log.) MACRO_TEST_REAL_DB=1 opts out.
if os.environ.get("MACRO_TEST_REAL_DB") != "1":
    os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="macro_test_db_"), "app.db")


# MACRO_TEST_OFFLINE=1: refuse every outside connection (localhost still works), so the suite is fast and
# deterministic; tests marked `network` (they read live Yahoo / FRED / feeds) are skipped.
_OFFLINE = os.environ.get("MACRO_TEST_OFFLINE") == "1"
# The suite drives thousands of anonymous requests from one client: the per-IP limit (api/core/rate_limit.py) is
# off here and switched on by its own tests.
os.environ.setdefault("RATE_LIMIT_DISABLED", "1")
if _OFFLINE:
    # yfinance talks through libcurl (curl_cffi), which bypasses Python sockets: send all proxied traffic to a
    # closed local port so it fails at once too
    for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        os.environ[_k] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1,::1,testserver"
    import socket as _socket
    _orig_connect = _socket.socket.connect

    def _guarded_connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and host not in ("127.0.0.1", "::1", "localhost") and not host.startswith("/"):
            raise OSError(f"network disabled in offline test mode ({host})")
        return _orig_connect(self, address)
    _socket.socket.connect = _guarded_connect


import pytest


@pytest.fixture(scope="session", autouse=True)
def test_fund_membership():
    if os.environ.get("MACRO_TEST_REAL_DB") != "1":
        import json
        from api import funds
        from api.core.accounts import DEFAULT_PASSWORDS
        _orig_registry = funds._registry
        _seeded: set = set()

        def _test_registry():
            from api.core.app_db import app_db_path
            path = str(app_db_path())
            c = _orig_registry()
            if path not in _seeded:
                row = c.execute("SELECT members FROM funds WHERE id = ?", (funds.MAIN,)).fetchone()
                if row and (not row["members"] or row["members"] == "[]"):
                    c.execute("UPDATE funds SET members = ? WHERE id = ?",
                              (json.dumps(list(DEFAULT_PASSWORDS)), funds.MAIN))
                    c.commit()
                _seeded.add(path)
            return c

        funds._registry = _test_registry
        funds.update(funds.MAIN, members=list(DEFAULT_PASSWORDS))



def pytest_configure(config):
    config.addinivalue_line("markers", "network: reads live outside data (skipped with MACRO_TEST_OFFLINE=1)")


def pytest_collection_modifyitems(config, items):
    if _OFFLINE:
        skip = pytest.mark.skip(reason="needs the network (MACRO_TEST_OFFLINE=1)")
        for it in items:
            if "network" in it.keywords:
                it.add_marker(skip)


@pytest.fixture(autouse=True, scope="session")
def _isolated_dashboard_snapshot(tmp_path_factory):
    """Dashboard builds during tests must not overwrite (or be served from) the running
    platform's on-disk snapshot."""
    from api.handlers import dashboard_handler as dh
    mp = pytest.MonkeyPatch()
    mp.setattr(dh, "_SNAPSHOT_DIR", tmp_path_factory.mktemp("dash_snapshot"))
    from api import data_freshness as dfr
    mp.setattr(dfr, "_FRESHNESS_SNAPSHOT", tmp_path_factory.mktemp("fresh_snapshot") / "freshness.json")
    from api.model import engine as me
    mp.setattr(me, "_SNAPSHOT_DIR", tmp_path_factory.mktemp("model_snapshot"))
    from api.marketdata import core as mcore                    # screens' saved copies (survive restarts)
    mp.setattr(mcore, "PERSIST_DIR", tmp_path_factory.mktemp("screen_cache"))
    # found by the live-data guard (api/tests/_data_guard.py, 1 Dec 2026): deploy/stop tests wrote and removed
    # paper-trader state files by deployment id (a collision with a live id would overwrite it), provider calls
    # counted against the real FMP daily budget, and the ML operations page opened every live backup database
    from api.quant import trader as qtrader
    mp.setattr(qtrader, "DISK", tmp_path_factory.mktemp("quant_trader"))
    from api.providers import fmp as _fmp
    _fmp_dir = tmp_path_factory.mktemp("fmp")
    mp.setattr(_fmp, "_DIR", _fmp_dir)
    mp.setattr(_fmp, "_USAGE", _fmp_dir / "usage.json")
    # api.ml.autonomous only: api.ml.institutional imports torch, whose OpenMP runtime crashes LightGBM in this
    # process (see pytest_collection_finish)
    from api.ml import autonomous as _auto
    mp.setattr(_auto, "ROOT", tmp_path_factory.mktemp("ml_autonomous").resolve())
    from api import backup as _bk                               # the platform's own records (daily backup)
    mp.setattr(_bk, "RECORDS_ROOT", tmp_path_factory.mktemp("records"))
    from api.models_ml import recession_ensemble as _ens         # the saved recession ensemble
    mp.setattr(_ens, "SAVED", tmp_path_factory.mktemp("ensemble") / "recession_ensemble.json")
    from api import job_runs as _job_runs
    mp.setattr(_job_runs, "STATE", tmp_path_factory.mktemp("job_runs") / "job_runs.json")
    from api.ml import backup as _mlbackup
    mp.setattr(_mlbackup, "DEFAULT_DEST", tmp_path_factory.mktemp("ml_backups"))
    from api.providers import crypto_live as cl                 # no live exchange prices over mocked quotes
    mp.setattr(cl, "price", lambda coin: {})
    mp.setattr(cl, "prices", lambda: {"coins": {}, "source": None})
    yield
    mp.undo()


def pytest_collection_finish(session):
    """`database` must be the project-root package. A test that puts api/ on sys.path makes
    `import database.db` resolve to a stale, gitignored api/database copy whose functions
    have different signatures — failures then depend on test order."""
    import sys
    from pathlib import Path
    api_dir = Path(__file__).resolve().parents[1]
    bad = [p for p in sys.path if p and Path(p).resolve() == api_dir]
    assert not bad, f"api/ is on sys.path ({bad}); insert the project root instead"
    import database.db as d
    assert Path(d.__file__).resolve().parent == api_dir.parent / "database", d.__file__

    # Collection imports every test module, so torch is already resident here if any test
    # uses it. torch's libiomp5.dylib and LightGBM's libomp.dylib export the same OpenMP
    # symbols; dyld resolves them by flat lookup, so fitting a LightGBM model once torch is
    # loaded segfaults the interpreter. Which test dies depends on what else has loaded, so
    # the crash looks unrelated to its cause and moves between runs. api/ml/institutional is
    # the only torch user and is opt-in, so the two groups run in separate processes.
    if "torch" in sys.modules and os.environ.get("MACRO_TEST_TORCH") != "1":
        pytest.exit(
            "torch was imported while collecting tests, and this process will also fit "
            "LightGBM models. Their OpenMP runtimes (libiomp5.dylib and libomp.dylib) clash "
            "and the process segfaults at an unrelated-looking test. Run the groups "
            "separately: `make test-backend` then `make test-torch`.",
            returncode=4,
        )


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    lines = _data_guard.summary_lines()
    report = os.environ.get("MACRO_TEST_DATA_GUARD_REPORT")
    if report:
        import json
        with _data_guard.paused():
            with open(report, "w") as f:
                json.dump([{"op": op, "path": rel, "tests": sorted(t)} for (op, rel), t in _data_guard.attempts.items()], f, indent=1)
    if lines:
        terminalreporter.section("live data folder guard")
        for line in lines:
            terminalreporter.write_line(line)
