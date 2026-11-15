"""IBKR link per fund (api/brokerage/ibkr.py) — read-only: status, broker snapshot, broker reconciliation, and a
one-time import of the broker's positions into the fund's book. No order routing."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.core import web

router = APIRouter(tags=["broker"])


def _cap(request: Request, cap: str) -> Dict[str, Any]:
    return web.require(request, cap)

async def _snapshot(fund: str, source: str) -> Dict[str, Any]:
    from api.brokerage import ibkr
    try:
        return await asyncio.wait_for(asyncio.to_thread(ibkr.broker_snapshot, fund, source), timeout=120)
    except asyncio.TimeoutError:
        raise HTTPException(504, "IBKR did not answer in time — try again")
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(409, str(e))
    except Exception as e:                                                     # noqa: BLE001 — network / format
        raise HTTPException(502, f"IBKR request failed: {type(e).__name__}: {str(e)[:200]}")


@router.get("/api/v1/broker/ibkr")
async def ibkr_status(request: Request):
    """What is configured for this fund and whether the local gateway is signed in (no secrets returned)."""
    from api import funds
    from api.brokerage import ibkr
    _cap(request, "view_book")
    fid = funds.current()
    return {**ibkr.config(fid), "gateway": await asyncio.to_thread(ibkr.gateway_status, fid)}


@router.get("/api/v1/broker/ibkr/snapshot")
async def ibkr_snapshot(request: Request, source: str = Query("auto", pattern="^(auto|flex|gateway)$")):
    """The broker's view of the fund's IBKR account — positions and cash — from the live gateway when signed in, else
    the latest Flex statement.
    """
    from api import funds
    _cap(request, "view_book")
    return await _snapshot(funds.current(), source)


@router.post("/api/v1/broker/ibkr/reconcile")
async def ibkr_reconcile(request: Request, source: str = Query("auto", pattern="^(auto|flex|gateway)$")):
    """Platform positions vs the broker's, recorded with the fund's reconciliations; breaks open an incident (and halt
    execution when the fund's governance is on)."""
    from api import funds, governance as gov, portfolio_store
    from api.brokerage import ibkr
    u = _cap(request, "reconcile")
    snap = await _snapshot(funds.current(), source)
    mine = await asyncio.to_thread(portfolio_store.list_positions, None)
    rec = ibkr.reconcile_positions(mine, snap["positions"], snap.get("account_id"))

    def store():
        gov.init_db()
        from api.portfolio_store import _conn
        with _conn() as c:
            cur = c.execute("INSERT INTO gov_reconciliations (ts, ok, checked, breaks, notes, run_by) VALUES (?,?,?,?,?,?)",
                            (datetime.now(timezone.utc).isoformat(timespec="seconds"), 1 if rec["ok"] else 0, len(rec["rows"]),
                             json.dumps(rec["breaks"]), f"broker reconciliation — IBKR {snap['source']}, account {snap.get('account_id')}",
                             u["username"]))
            c.commit()
            rid = cur.lastrowid
        if not rec["ok"]:
            desc = f"IBKR reconciliation #{rid}: {len(rec['breaks'])} break(s) " + ", ".join(b["ticker"] for b in rec["breaks"][:6])
            if gov.settings()["enabled"]:
                gov.start_halt("reconciliation", desc, u["username"])
            else:
                gov.open_incident("broker_reconciliation", desc, u["username"], "medium")
        return rid
    rid = await asyncio.to_thread(store)
    return {"id": rid, **rec, "source": snap["source"], "account_id": snap.get("account_id"), "cash": snap.get("cash")}


class ImportIn(BaseModel):
    """Import options: the book to replace, an explicit confirmation, or a stage-only preview."""
    book: str = Field("IBKR", max_length=60)
    confirm: bool = False
    stage_only: bool = False


@router.post("/api/v1/broker/ibkr/import")
async def ibkr_import(body: ImportIn, request: Request, source: str = Query("auto", pattern="^(auto|flex|gateway)$")):
    """Replace the fund's `book` with the broker's positions (onboarding / re-base).

    The complete snapshot is STAGED and validated first (api/brokerage/ibkr.stage_import): incomplete snapshots,
    rows without contract id / currency, non-importable asset classes and unresolvable price units are refused and
    nothing changes. Then the book is replaced in ONE transaction (old rows deleted + new rows inserted, or neither),
    with the staged snapshot stored in `broker_imports` and the change audit-logged. Missing cost basis stays unknown.
    `stage_only=true` returns the validation without changing anything."""
    from api import audit_store, funds
    from api.brokerage import ibkr
    u = _cap(request, "execute_orders")
    if not body.confirm and not body.stage_only:
        raise HTTPException(400, "set confirm=true — this replaces the book's positions with the broker's "
                                 "(or stage_only=true to preview)")
    snap = await _snapshot(funds.current(), source)

    def price(t):
        from api.marketdata import core
        return (core.quote(t) or {}).get("price")
    staged = await asyncio.to_thread(ibkr.stage_import, snap, price)
    if body.stage_only:
        return {"staged": staged, "book": body.book, "applied": False}
    if not staged["ok"]:
        raise HTTPException(409, {"message": "broker snapshot refused — the book was not changed",
                                  "reasons": staged["problems"]})

    def run():
        from datetime import date
        from api.portfolio_store import _conn, init_db
        init_db()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with _conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS broker_imports (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, "
                      "broker TEXT, account_id TEXT, source TEXT, book TEXT, user TEXT, rows INTEGER, replaced INTEGER, "
                      "snapshot TEXT, staged TEXT)")
            c.execute("BEGIN IMMEDIATE")
            try:
                before = [dict(r) for r in c.execute("SELECT * FROM positions WHERE book = ?", (body.book,))]
                c.execute("DELETE FROM positions WHERE book = ?", (body.book,))
                for r in staged["rows"]:
                    c.execute("INSERT INTO positions (symbol, asset_class, quantity, avg_cost, entry_date, book, created_at, "
                              "updated_at, entry_date_assumed, cost_basis_known, broker_contract_id, broker_account, "
                              "contract_exchange, contract_currency, price_unit) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (r["symbol"], r["asset_class"], r["quantity"], r["avg_cost"], date.today().isoformat(),
                               body.book, now, now, 1, r["cost_basis_known"], r["broker_contract_id"], r["broker_account"],
                               r["contract_exchange"], r["contract_currency"], r["price_unit"]))
                cur = c.execute("INSERT INTO broker_imports (ts, broker, account_id, source, book, user, rows, replaced, "
                                "snapshot, staged) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (now, "IBKR", snap.get("account_id"), snap["source"], body.book, u["username"],
                                 len(staged["rows"]), len(before), json.dumps(snap, default=str), json.dumps(staged)))
                c.commit()
            except Exception:
                c.rollback()
                raise
        audit_store.add_decision("broker_import", f"Book '{body.book}' set to IBKR {snap['source']} positions of account "
                                                  f"{snap.get('account_id')}: {len(staged['rows'])} position(s) "
                                                  f"(replaced {len(before)}; import #{cur.lastrowid})",
                                 user=u["username"], target=f"book:{body.book}",
                                 before_state=[{k: p.get(k) for k in ('symbol', 'quantity', 'avg_cost')} for p in before],
                                 after_state=staged["rows"])
        return cur.lastrowid
    iid = await asyncio.to_thread(run)
    try:
        from api import positions as _positions
        _positions._bust()
    except Exception:                                                          # noqa: BLE001 — cache optional
        pass
    return {"imported": len(staged["rows"]), "book": body.book, "positions": staged["rows"], "notes": staged["notes"],
            "source": snap["source"], "account_id": snap.get("account_id"), "import_id": iid}


# ── contract mapping for older ticker-only positions ─────────────────────────
@router.get("/api/v1/broker/ibkr/mapping")
async def ibkr_mapping(request: Request, source: str = Query("auto", pattern="^(auto|flex|gateway)$")):
    """Positions without a broker contract id, each with the account's contracts it could be (proposed / ambiguous /
    conflict / no candidate). Read-only: nothing is mapped until an explicit, validated apply."""
    from api import funds, portfolio_store
    from api.brokerage import ibkr
    _cap(request, "view_book")
    snap = await _snapshot(funds.current(), source)
    mine = await asyncio.to_thread(portfolio_store.list_positions, None)
    rows = await asyncio.to_thread(ibkr.propose_mappings, mine, snap["positions"], snap.get("account_id"))
    return {"account_id": snap.get("account_id"), "source": snap["source"], "rows": rows,
            "unresolved": sum(1 for r in rows if r["status"] != "proposed")}


class MappingIn(BaseModel):
    """Explicit position → contract selections, applied only when every one validates against a fresh snapshot."""
    selections: list = Field(default_factory=list)
    confirm: bool = False


@router.post("/api/v1/broker/ibkr/mapping/apply")
async def ibkr_mapping_apply(body: MappingIn, request: Request, source: str = Query("auto", pattern="^(auto|flex|gateway)$")):
    """Record broker contract identity on ticker-only positions. Every selection is re-validated against a fresh
    snapshot; one invalid selection refuses the whole set and nothing changes. Quantities and costs are never touched —
    only identity columns — in one transaction, audit-logged."""
    from api import audit_store, funds, portfolio_store
    from api.brokerage import ibkr
    u = _cap(request, "reconcile")
    if not body.confirm:
        raise HTTPException(400, "set confirm=true to record these contract mappings")
    snap = await _snapshot(funds.current(), source)
    mine = await asyncio.to_thread(portfolio_store.list_positions, None)
    v = await asyncio.to_thread(ibkr.validate_mapping, list(body.selections), mine, snap["positions"], snap.get("account_id"))
    if not v["ok"]:
        raise HTTPException(409, {"message": "mapping refused — nothing changed", "reasons": v["problems"] or ["no selections"]})

    def run():
        from api.portfolio_store import _conn
        with _conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                for r in v["rows"]:
                    cur = c.execute("UPDATE positions SET broker_contract_id = ?, broker_account = ?, contract_exchange = ?, "
                                    "contract_currency = ?, price_unit = ?, updated_at = ? WHERE id = ? AND "
                                    "(broker_contract_id IS NULL OR broker_contract_id = '')",
                                    (r["conid"], r["broker_account"], r["contract_exchange"], r["contract_currency"],
                                     r["price_unit"], datetime.now(timezone.utc).isoformat(timespec="seconds"), r["position_id"]))
                    if cur.rowcount != 1:
                        raise ValueError(f"position {r['position_id']} changed while mapping")
                c.commit()
            except Exception:
                c.rollback()
                raise
        audit_store.add_decision("broker_contract_mapping", f"Mapped {len(v['rows'])} position(s) to IBKR contracts of account "
                                 f"{snap.get('account_id')}", user=u["username"], target="positions", after_state=v["rows"])
    try:
        await asyncio.to_thread(run)
    except ValueError as e:
        raise HTTPException(409, str(e))
    try:
        from api import positions as _positions
        _positions._bust()
    except Exception:                                                          # noqa: BLE001 — cache optional
        pass
    return {"mapped": v["rows"], "account_id": snap.get("account_id")}
