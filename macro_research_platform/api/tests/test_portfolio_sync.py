"""Trade performance statistics must come from the columns they name.

get_trade_performance read a positional SELECT * and took column 5 as the trade size. In
order_history column 5 is `type`, a text column, so the sum raised TypeError and the
blanket handler returned {"error": ...} for every call that had trades to report -- it
could only ever succeed by finding nothing. The table is recreated here with the live
13-column layout, order included, so a positional read would break again.
"""
import sqlite3
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

# The legacy Alpaca PortfolioSync (and its order_history table) is quarantined in api/brokerage/_legacy_alpaca: it was never
# mounted and nothing else reads order_history. Kept for history; re-enable only if that code is revived.
pytest.skip("legacy Alpaca portfolio sync is quarantined (api/brokerage/_legacy_alpaca)", allow_module_level=True)

from api.brokerage._legacy_alpaca.portfolio_sync import PortfolioSync  # noqa: E402  (unreachable)

# The live schema of order_history in api/macro_terminal.db. Column order is the point.
ORDER_HISTORY_DDL = """
CREATE TABLE order_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT,
    order_id TEXT UNIQUE,
    symbol TEXT,
    side TEXT,
    type TEXT,
    qty REAL,
    filled_qty REAL,
    status TEXT,
    limit_price REAL,
    stop_price REAL,
    filled_price REAL,
    commission REAL DEFAULT 0.0
);
"""


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Point the sync at a scratch file; the real one is a 42MB application database."""
    import api.brokerage.portfolio_sync as ps

    path = tmp_path / "app.db"
    with sqlite3.connect(path) as conn:
        conn.execute(ORDER_HISTORY_DDL)
    monkeypatch.setattr(ps, "DB_PATH", path)
    yield path


def _add_order(db, symbol, qty, filled_qty, status="filled", when=None):
    ts = (when or datetime.now()).isoformat()
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO order_history (timestamp, order_id, symbol, side, type, qty,"
            " filled_qty, status) VALUES (?,?,?,?,?,?,?,?)",
            (ts, str(uuid4()), symbol, "buy", "market", qty, filled_qty, status))


def test_trade_performance_averages_the_executed_size(db):
    now = datetime.now()
    _add_order(db, "AAPL", 100, 100, when=now - timedelta(days=1))
    _add_order(db, "AAPL", 50, 60, when=now - timedelta(days=2))
    _add_order(db, "MSFT", 200, 200, when=now - timedelta(days=3))

    stats = PortfolioSync().get_trade_performance(days=30)

    assert "error" not in stats, stats
    assert stats["period_days"] == 30
    assert stats["total_trades"] == 3
    assert stats["avg_trade_size"] == round((100 + 60 + 200) / 3, 4), \
        "filled_qty is what executed; qty is only what was asked for"
    assert stats["most_traded_symbol"] == "AAPL"


def test_unfilled_orders_are_excluded(db):
    _add_order(db, "AAPL", 100, 0, status="open")
    _add_order(db, "MSFT", 10, 10, status="filled")

    stats = PortfolioSync().get_trade_performance(days=30)
    assert stats["total_trades"] == 1 and stats["most_traded_symbol"] == "MSFT"


def test_outside_the_window_is_excluded(db):
    _add_order(db, "AAPL", 10, 10, when=datetime.now() - timedelta(days=90))

    assert PortfolioSync().get_trade_performance(days=30) == {
        "message": "No trades in period"}


def test_no_trades_says_so_rather_than_reporting_zeros(db):
    assert PortfolioSync().get_trade_performance(days=30) == {
        "message": "No trades in period"}


def test_an_unrecorded_fill_falls_back_to_the_order_size(db):
    _add_order(db, "AAPL", 100, None)

    stats = PortfolioSync().get_trade_performance(days=30)
    assert stats["total_trades"] == 1
    assert stats["avg_trade_size"] == 100.0, "COALESCE(filled_qty, qty)"


def test_no_size_at_all_reports_none_not_zero(db):
    _add_order(db, "AAPL", None, None)

    stats = PortfolioSync().get_trade_performance(days=30)
    assert stats["total_trades"] == 1
    assert stats["avg_trade_size"] is None, "0 would read as trades of zero size"
