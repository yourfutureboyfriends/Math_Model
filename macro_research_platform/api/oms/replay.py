"""
Historical bar replay — a separate simulated account and clock. Nothing here touches the fund's books, the order
management system's adapters or any broker.

Determinism: a session is (symbol, interval, adjustment basis, the bar set's hash, cost parameters, start cursor) plus
an append-only action log (step / order / cancel). Replaying the log over the same bars reproduces the same state;
`rebuild()` does exactly that and the stored state must match.

No look-ahead: `visible()` returns bars[0..cursor]; indicators and decisions get only those. Orders placed at cursor t
can first fill on bar t+1.

Fill model (documented, conservative):
  market        next bar's open ± half-spread ± slippage (bps)
  limit         buy fills if low ≤ limit: at min(open, limit) (a gap through the limit fills at the open); sell mirror
  stop          buy triggers if high ≥ stop: at max(open, stop) + slippage (a stop is not a price guarantee); sell mirror
  bracket       take-profit (limit) + stop-loss (stop) children, OCO, sized to the entry's fill
  same bar      when the stop and the target both lie inside one bar's range, the intrabar order is unknown: the STOP
                is assumed first (worst case) and the fill is flagged `ambiguous`
Fees: `fee_bps` of notional + `fee_per_order`. Spread: `half_spread_bps`. All three are explicit session parameters.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

POLICY = "stop-first when stop and target share a bar (ambiguous fills flagged)"


@dataclass
class Params:
    cash: float = 100_000.0
    half_spread_bps: float = 2.0
    slippage_bps: float = 1.0
    fee_bps: float = 0.5
    fee_per_order: float = 0.0


@dataclass
class ReplayOrder:
    id: int
    side: str
    quantity: float
    type: str = "market"
    limit: Optional[float] = None
    stop: Optional[float] = None
    placed_at: int = 0
    state: str = "working"
    parent: Optional[int] = None
    role: str = "entry"
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    fill_price: Optional[float] = None
    filled_at: Optional[int] = None
    ambiguous: bool = False
    note: str = ""


@dataclass
class State:
    cursor: int
    cash: float
    position: float = 0.0
    avg_cost: float = 0.0
    realized: float = 0.0
    fees: float = 0.0
    orders: List[ReplayOrder] = field(default_factory=list)
    fills: List[Dict[str, Any]] = field(default_factory=list)
    next_id: int = 1


def bars_hash(bars: List[Dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps([[b["t"], b["o"], b["h"], b["l"], b["c"]] for b in bars]).encode()).hexdigest()[:16]


class Replay:
    def __init__(self, bars: List[Dict[str, Any]], params: Params, start: int = 0):
        if not bars:
            raise ValueError("no bars")
        if not 0 <= start < len(bars):
            raise ValueError("start outside the bars")
        self.bars, self.p = bars, params
        self.s = State(cursor=start, cash=params.cash)
        self.log: List[Dict[str, Any]] = []

    # — the only view a decision gets —
    def visible(self) -> List[Dict[str, Any]]:
        return self.bars[: self.s.cursor + 1]

    def done(self) -> bool:
        return self.s.cursor >= len(self.bars) - 1

    # — actions —
    def place(self, side: str, quantity: float, type: str = "market", limit: Optional[float] = None,
              stop: Optional[float] = None, take_profit: Optional[float] = None,
              stop_loss: Optional[float] = None, _log: bool = True) -> ReplayOrder:
        side = side.upper()
        if side not in ("BUY", "SELL") or quantity <= 0:
            raise ValueError("side BUY/SELL and a positive quantity")
        if type not in ("market", "limit", "stop"):
            raise ValueError(f"replay supports market, limit and stop (not {type})")
        if type == "limit" and not limit or type == "stop" and not stop:
            raise ValueError(f"{type} order needs its price")
        o = ReplayOrder(self.s.next_id, side, float(quantity), type, limit, stop, self.s.cursor,
                        take_profit=take_profit, stop_loss=stop_loss)
        self.s.next_id += 1
        self.s.orders.append(o)
        if _log:
            self.log.append({"a": "place", "side": side, "quantity": quantity, "type": type, "limit": limit, "stop": stop,
                             "take_profit": take_profit, "stop_loss": stop_loss})
        return o

    def cancel(self, oid: int, _log: bool = True) -> None:
        for o in self.s.orders:
            if o.id == oid and o.state == "working":
                o.state = "cancelled"
        if _log:
            self.log.append({"a": "cancel", "id": oid})

    def step(self, n: int = 1, _log: bool = True) -> List[Dict[str, Any]]:
        out = []
        for _ in range(n):
            if self.done():
                break
            self.s.cursor += 1
            out += self._process(self.bars[self.s.cursor])
        if _log:
            self.log.append({"a": "step", "n": n})
        return out

    # — engine —
    def _process(self, bar: Dict[str, Any]) -> List[Dict[str, Any]]:
        fills = []
        working = [o for o in self.s.orders if o.state == "working" and o.placed_at < self.s.cursor]
        # exits of the same bracket on the same bar: evaluate together for the stop-first policy
        groups: Dict[Optional[int], List[ReplayOrder]] = {}
        for o in working:
            groups.setdefault(o.parent if o.role != "entry" else None, []).append(o)
        for o in groups.get(None, []):
            px, amb = self._trigger(o, bar)
            if px is not None:
                fills.append(self._fill(o, px, amb))
        for parent, kids in groups.items():
            if parent is None:
                continue
            hits = [(k, *self._trigger(k, bar)) for k in kids]
            hits = [(k, px) for k, px, _ in hits if px is not None]
            if not hits:
                continue
            amb = len(hits) > 1
            k, px = next(((k, px) for k, px in hits if k.role == "stop_loss"), hits[0])
            fills.append(self._fill(k, px, amb))
            for other in kids:
                if other is not k and other.state == "working":
                    other.state, other.note = "cancelled", "OCO sibling filled"
        return fills

    def _trigger(self, o: ReplayOrder, bar: Dict[str, Any]):
        sign = 1 if o.side == "BUY" else -1
        cost = (self.p.half_spread_bps + self.p.slippage_bps) / 1e4
        if o.type == "market":
            return bar["o"] * (1 + sign * cost), False
        if o.type == "limit":
            if o.side == "BUY" and bar["l"] <= o.limit:
                return min(bar["o"], o.limit), False
            if o.side == "SELL" and bar["h"] >= o.limit:
                return max(bar["o"], o.limit), False
            return None, False
        if o.side == "BUY" and bar["h"] >= o.stop:
            return max(bar["o"], o.stop) * (1 + cost), False
        if o.side == "SELL" and bar["l"] <= o.stop:
            return min(bar["o"], o.stop) * (1 - cost), False
        return None, False

    def _fill(self, o: ReplayOrder, px: float, ambiguous: bool) -> Dict[str, Any]:
        s = self.s
        q = o.quantity * (1 if o.side == "BUY" else -1)
        fee = abs(q * px) * self.p.fee_bps / 1e4 + self.p.fee_per_order
        realized = 0.0
        if s.position and (s.position > 0) != (q > 0):
            closing = min(abs(q), abs(s.position)) * (1 if s.position > 0 else -1)
            realized = closing * (px - s.avg_cost)
        new = s.position + q
        if new == 0:
            s.avg_cost = 0.0
        elif s.position == 0 or (s.position > 0) != (new > 0):
            s.avg_cost = px
        elif abs(new) > abs(s.position):
            s.avg_cost = (s.position * s.avg_cost + q * px) / new
        s.position, s.cash = new, s.cash - q * px - fee
        s.realized += realized
        s.fees += fee
        o.state, o.fill_price, o.filled_at, o.ambiguous = "filled", px, s.cursor, ambiguous
        if ambiguous:
            o.note = POLICY
        f = {"order": o.id, "role": o.role, "side": o.side, "quantity": o.quantity, "price": round(px, 6),
             "bar": self.bars[s.cursor]["t"], "fee": round(fee, 6), "ambiguous": ambiguous}
        s.fills.append(f)
        if o.role == "entry" and (o.take_profit or o.stop_loss):
            exit_side = "SELL" if o.side == "BUY" else "BUY"
            for role, typ, key in (("take_profit", "limit", "take_profit"), ("stop_loss", "stop", "stop_loss")):
                v = getattr(o, key)
                if v:
                    k = ReplayOrder(s.next_id, exit_side, o.quantity, typ, v if typ == "limit" else None,
                                    v if typ == "stop" else None, s.cursor, parent=o.id, role=role)
                    s.next_id += 1
                    s.orders.append(k)
        return f

    def snapshot(self) -> Dict[str, Any]:
        s = self.s
        last = self.bars[s.cursor]["c"]
        return {"cursor": s.cursor, "bar": self.bars[s.cursor], "cash": round(s.cash, 4), "position": s.position,
                "avg_cost": round(s.avg_cost, 6), "realized": round(s.realized, 4), "fees": round(s.fees, 4),
                "unrealized": round(s.position * (last - s.avg_cost), 4) if s.position else 0.0,
                "equity": round(s.cash + s.position * last, 4), "mark_basis": "bar close",
                "orders": [asdict(o) for o in s.orders], "fills": list(s.fills), "done": self.done(),
                "policy": POLICY, "account": "REPLAY (simulated; separate from the fund's books)"}


def rebuild(bars: List[Dict[str, Any]], params: Params, start: int, log: List[Dict[str, Any]]) -> Replay:
    """Replay an action log from scratch (determinism check / restore)."""
    r = Replay(bars, params, start)
    for a in log:
        if a["a"] == "step":
            r.step(a["n"], _log=False)
        elif a["a"] == "place":
            r.place(a["side"], a["quantity"], a["type"], a.get("limit"), a.get("stop"), a.get("take_profit"),
                    a.get("stop_loss"), _log=False)
        elif a["a"] == "cancel":
            r.cancel(a["id"], _log=False)
    r.log = list(log)
    return r


# ── persistence (the fund database, its own table) ───────────────────────────
def _db():
    from api.portfolio_store import _conn
    c = _conn()
    c.execute("CREATE TABLE IF NOT EXISTS replay_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, user TEXT, "
              "symbol TEXT, interval TEXT, adjusted INTEGER, bars_hash TEXT, start INTEGER, params TEXT, log TEXT, "
              "bars TEXT)")
    return c


def create(user: str, symbol: str, bars: List[Dict[str, Any]], interval: str, adjusted: bool, start: int,
           params: Params) -> Dict[str, Any]:
    from datetime import datetime, timezone
    r = Replay(bars, params, start)
    with _db() as c:
        cur = c.execute("INSERT INTO replay_sessions (created_at, user, symbol, interval, adjusted, bars_hash, start, params, "
                        "log, bars) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (datetime.now(timezone.utc).isoformat(timespec="seconds"), user, symbol, interval, int(adjusted),
                         bars_hash(bars), start, json.dumps(asdict(params)), "[]", json.dumps(bars)))
        c.commit()
        sid = cur.lastrowid
        row = c.execute("SELECT * FROM replay_sessions WHERE id = ?", (sid,)).fetchone()
    return view(sid, r, row)


def load(sid: int):
    with _db() as c:
        row = c.execute("SELECT * FROM replay_sessions WHERE id = ?", (sid,)).fetchone()
    if not row:
        raise KeyError("replay session not found")
    bars = json.loads(row["bars"])
    if bars_hash(bars) != row["bars_hash"]:
        raise ValueError("stored bars changed: the session is not reproducible")
    r = rebuild(bars, Params(**json.loads(row["params"])), row["start"], json.loads(row["log"]))
    return row, r


def act(sid: int, action: Dict[str, Any]) -> Dict[str, Any]:
    row, r = load(sid)
    if action["a"] == "step":
        r.step(int(action.get("n") or 1))
    elif action["a"] == "place":
        r.place(action["side"], float(action["quantity"]), action.get("type") or "market", action.get("limit"),
                action.get("stop"), action.get("take_profit"), action.get("stop_loss"))
    elif action["a"] == "cancel":
        r.cancel(int(action["id"]))
    else:
        raise ValueError("unknown action")
    with _db() as c:
        c.execute("UPDATE replay_sessions SET log = ? WHERE id = ?", (json.dumps(r.log), sid))
        c.commit()
    return view(sid, r, row)


def view(sid: int, r: Replay, row=None) -> Dict[str, Any]:
    meta = {"id": sid, "visible_bars": r.visible(), "total_bars": len(r.bars), "log_length": len(r.log)}
    if row is not None:
        meta |= {"symbol": row["symbol"], "interval": row["interval"], "adjusted": bool(row["adjusted"]),
                 "bars_hash": row["bars_hash"], "params": json.loads(row["params"])}
    return meta | {"state": r.snapshot()}
