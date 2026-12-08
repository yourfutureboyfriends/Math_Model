"""Read-only attribution for the paper trade idea named in a pre-release CPI decision."""
from datetime import datetime

from api import funds
from api.oms import service
from api.portfolio_store import _conn


def validate_idea(fund, idea):
    if funds.current() != fund:
        raise ValueError("Fund context mismatch")
    service.init_db()
    with _conn() as db:
        if not db.execute("SELECT 1 FROM pm_trade_ideas WHERE id=?", (idea,)).fetchone():
            raise ValueError("Trade idea unavailable in this fund")
        if db.execute("SELECT 1 FROM oms_orders WHERE idea_id=?", (idea,)).fetchone():
            raise ValueError("Link the idea before its first order")
        if db.execute("SELECT 1 FROM trades WHERE idea_id=?", (idea,)).fetchone():
            raise ValueError("Trade idea already has fills")


def paper_result(fund, idea, recorded_at):
    if funds.current() != fund:
        raise ValueError("Fund context mismatch")
    service.init_db()
    with _conn() as db:
        rows = db.execute("""
            SELECT o.created_at, o.execution_mode, o.symbol, o.book, o.account, e.kind, e.fees, e.taxes,
                   t.id AS trade_id, t.ts, t.side, t.quantity, t.price, t.currency,
                   EXISTS(SELECT 1 FROM trades reversal WHERE reversal.reversal_of=t.id) AS reversed
            FROM oms_orders o LEFT JOIN oms_executions e ON e.order_id=o.id
            LEFT JOIN trades t ON t.id=e.trade_id
            WHERE o.idea_id=? OR o.parent_id IN (SELECT id FROM oms_orders WHERE idea_id=?)
            ORDER BY t.id
        """, (idea, idea)).fetchall()
    result = dict(idea_id=idea, fills=0, net_pnl=None, currency=None, status="Awaiting paper fills")
    cash = quantity = costs = 0.
    instruments = set()
    for row in rows:
        if row["execution_mode"] not in ("local_simulation", "broker_paper"):
            return dict(result, status="Contains a non-paper order")
        if datetime.fromisoformat(row["created_at"]) < datetime.fromisoformat(recorded_at):
            return dict(result, status="Order predates recorded decision")
        if row["kind"] is None:
            continue
        if row["kind"] != "fill" or row["reversed"] or row["trade_id"] is None:
            return dict(result, status="Fill reconciliation required")
        cutoff = datetime.fromisoformat(recorded_at)
        if row["execution_mode"] == "local_simulation":
            # Simulator fill timestamps have second precision. Its order creation
            # timestamp above independently establishes the prospective sequence.
            cutoff = cutoff.replace(microsecond=0)
        if datetime.fromisoformat(row["ts"]) < cutoff:
            return dict(result, status="Fill predates recorded decision")
        instruments.add((row["book"], row["account"], row["symbol"], row["currency"]))
        if len(instruments) != 1 or not row["currency"]:
            return dict(result, status="Unresolved currency or instrument")
        result["currency"] = row["currency"]
        result["fills"] += 1
        signed = row["quantity"] if row["side"] == "BUY" else -row["quantity"]
        quantity += signed
        cash -= signed * row["price"]
        if row["fees"] is None or row["taxes"] is None:
            return dict(result, status="Execution costs incomplete")
        costs += row["fees"] + row["taxes"]
    if result["fills"]:
        result.update(position=quantity, costs=costs, status="Open paper position")
        if abs(quantity) < 1e-9:
            result.update(status="Closed paper position", net_pnl=cash-costs)
    return result
