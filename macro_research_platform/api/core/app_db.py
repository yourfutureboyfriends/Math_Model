"""The application database file (users, positions, trades, NAV, signal performance...).

One resolver for every module that opens it directly with sqlite3, so none can drift onto
a different file (the brokerage sync and signal-performance modules once hard-coded a stale
copy at the project root). DATABASE_URL (sqlite:///...) overrides; relative paths resolve
next to the api package, then its parent.
"""
import os
import threading

_wal_lock = threading.Lock()
_wal_paths: set = set()


def app_db_path() -> str:
    """Absolute path of the main application database (accounts, the fund registry, shared research stores) from
    DATABASE_URL; relative paths are resolved against api/ and then the project root.
    """
    from api.config import DATABASE_URL
    url = DATABASE_URL or "sqlite:///macro_terminal.db"
    prefix = "sqlite+aiosqlite:///" if url.startswith("sqlite+aiosqlite:///") else "sqlite:///"
    if not url.startswith(prefix) or not url[len(prefix):]:
        raise ValueError("DATABASE_URL must specify a SQLite file using sqlite:///")
    path = url[len(prefix):]
    if os.path.isabs(path):
        return path
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))        # api/
    for base in (here, os.path.dirname(here)):
        candidate = os.path.normpath(os.path.join(base, path))
        if os.path.exists(candidate):
            return candidate
    return os.path.normpath(os.path.join(here, path))

def connect(path, *args, **kwargs):
    """Open a writable application store with a consistent reader/writer policy."""
    import sqlite3
    conn = sqlite3.connect(path, *args, **kwargs)
    try:
        conn.execute("PRAGMA busy_timeout=10000")
        from urllib.parse import parse_qs, urlsplit
        params = parse_qs(urlsplit(str(path)).query) if kwargs.get("uri") else {}
        if params.get("mode") != ["ro"] and params.get("immutable") != ["1"]:
            key = os.path.abspath(str(path))
            if key not in _wal_paths:
                with _wal_lock:
                    if key not in _wal_paths:
                        conn.execute("PRAGMA journal_mode=WAL")
                        _wal_paths.add(key)
    except Exception:
        conn.close()
        raise
    return conn
