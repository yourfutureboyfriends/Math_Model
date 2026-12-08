"""Every module that opens the application DB directly must open the same file."""
from pathlib import Path


def test_all_direct_sqlite_users_share_the_app_db():
    from api.core.app_db import app_db_path
    from api.performance import bootstrap, signal_tracker
    target = Path(app_db_path()).resolve()
    for p in (bootstrap.DB_PATH, signal_tracker.DB_PATH):   # (auth is patched to a temp DB by other tests; the legacy
        # Alpaca portfolio_sync that also opened it is quarantined in api/brokerage/_legacy_alpaca)
        assert Path(p).resolve() == target, p
