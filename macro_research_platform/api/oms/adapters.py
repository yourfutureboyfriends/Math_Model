"""
Execution adapters behind the order management system.

  LocalSimulator       explicit local simulation: orders are evaluated against the last daily close moved by the
                       fund's modelled half-spread + impact. Market / limit / stop / stop-limit; brackets are managed
                       by the application (OCO children), never presented as broker-hosted protection.
  AlpacaPaperAdapter   Alpaca's PAPER Trading API only (host hard-coded to paper-api.alpaca.markets). Submits with a
                       stable client_order_id, looks orders up by that id before any retry, cancels by broker id.
                       Brackets are not implemented for it (disabled with a reason).
  (IBKR)               no execution adapter: the IBKR link is read-only (api/brokerage/ibkr.py).

An adapter never decides application state; it returns BrokerReports (raw status + normalised state + executions or
cumulative quantities) and raises:
  Unavailable  before anything was sent (credentials / connectivity / verification) — safe to retry later
  Refused      the broker definitively refused the order (HTTP 4xx) — terminal `rejected`
  Uncertain    the request may have reached the broker (timeout / reset / 5xx) — `submission_unknown`
"""
from __future__ import annotations

from api.oms.ticket import ALGO_LIMIT_TYPES

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from api.oms import states as S

PAPER_URL = "https://paper-api.alpaca.markets"


class AdapterError(Exception):
    """Base class of adapter outcomes."""


class Unavailable(AdapterError):
    """The adapter can't be used (nothing was sent)."""


class Refused(AdapterError):
    """The broker definitively refused the order."""


class Uncertain(AdapterError):
    """The submission may or may not have reached the broker."""


@dataclass
class ExecReport:
    """One execution (fill) as the broker or simulator reported it."""
    exec_id: str
    quantity: float                     # unsigned
    price: float
    ts: str
    fees: Optional[float] = None        # None = not reported
    taxes: Optional[float] = None
    fee_source: str = "not_reported"    # broker | modelled | not_reported
    reference_price: Optional[float] = None
    est_cost_bps: Optional[float] = None
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BrokerReport:
    """A broker's view of one order at one moment."""
    raw_status: str
    state: str
    broker_order_id: Optional[str] = None
    executions: List[ExecReport] = field(default_factory=list)
    cum_qty: Optional[float] = None     # adapters that only report cumulative quantity / average price
    avg_price: Optional[float] = None
    reason: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)
    updates: Dict[str, Any] = field(default_factory=dict)   # order fields the adapter updates (e.g. stop triggered)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── local simulation ─────────────────────────────────────────────────────────
class LocalSimulator:
    """Explicit local simulation. `price_fn(symbol) -> (close, bar_date)`; `cost_fn(symbol, signed_qty) -> dict`
    (the pre-trade cost model: half_spread_bps, impact_bps, tax_buy_bps, tax_sell_bps); `commission_bps` the fund's."""
    name, mode, paper = "local_simulator", "local_simulation", True

    def __init__(self, price_fn: Optional[Callable[[str], Tuple[Optional[float], Optional[str]]]] = None,
                 cost_fn: Optional[Callable[[str, float], Dict[str, float]]] = None,
                 commission_bps: Optional[float] = None):
        self.price_fn = price_fn or _daily_close
        self.cost_fn = cost_fn
        self.commission_bps = commission_bps

    def capabilities(self) -> Dict[str, Any]:
        return {"adapter": self.name, "mode": self.mode, "order_types": ["market", "limit", "stop", "stop_limit"],
                "time_in_force": ["day", "gtc"], "sessions": ["regular"], "bracket": "application",
                "cancel": True, "lookup_by_client_id": True, "partial_fills": False, "fees": "modelled",
                "notes": ["Evaluated against the last daily close plus the modelled half-spread and impact — no "
                          "intraday path, no queue position, no depth.",
                          "Stops trigger when the close crosses the stop and then fill at the modelled price: a stop "
                          "does not guarantee its stop price.",
                          "'day' orders are live for the first daily bar after submission and expire unfilled after it."]}

    def verify(self) -> Dict[str, Any]:
        return {"ok": True, "account": "LOCAL-SIM", "environment": "local_simulation", "paper": True}

    def asset_rules(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        from api.oms.instruments import simulation_rules
        return simulation_rules(rec)

    def submit(self, order: Dict[str, Any]) -> BrokerReport:
        rep = self._evaluate(order, first=True)
        rep.broker_order_id = rep.broker_order_id or f"SIM-{order['client_order_id']}"
        return rep

    def lookup(self, order: Dict[str, Any]) -> Optional[BrokerReport]:
        if not order.get("broker_order_id"):
            return None                                     # never reached the simulator: authoritative "not found"
        if order["state"] in S.TERMINAL:
            return BrokerReport(order.get("broker_status") or order["state"], order["state"], order["broker_order_id"])
        if order["state"] == S.CANCEL_PENDING:
            return BrokerReport("canceled", S.CANCELLED, order["broker_order_id"], reason="cancelled in simulator")
        return self._evaluate(order, first=False)

    def cancel(self, order: Dict[str, Any]) -> Optional[BrokerReport]:
        # the simulator confirms immediately (no fill can race it): report cancel_pending → lookup confirms
        return BrokerReport("pending_cancel", S.CANCEL_PENDING, order.get("broker_order_id"))

    # — evaluation —
    def _evaluate(self, order: Dict[str, Any], first: bool) -> BrokerReport:
        sym, side = order["symbol"], order["side"]
        sign = 1 if side == "BUY" else -1
        remaining = float(order["quantity"]) - float(order.get("filled_qty") or 0)
        oid = order.get("broker_order_id") or f"SIM-{order['client_order_id']}"
        close, bar_date = self.price_fn(sym)
        if not close or close <= 0:
            if first:
                raise Unavailable(f"no reference price for {sym}: the simulator can't evaluate the order")
            return BrokerReport("accepted", S.ACK, oid, reason="no reference price")
        last_seen = order.get("sim_last_bar")
        updates: Dict[str, Any] = {"sim_last_bar": bar_date}
        # A day order is live for the first daily bar after submission; when a further bar arrives unfilled it expires.
        if (not first and (order.get("tif") or "day") == "day" and last_seen and bar_date and bar_date > last_seen
                and remaining > 1e-9 and (order.get("role") or "entry") == "entry"):
            if order.get("sim_day_used"):
                return BrokerReport("expired", S.EXPIRED, oid, reason=f"day order not filled before the {bar_date} bar",
                                    updates=updates)
            updates["sim_day_used"] = 1
        if remaining <= 1e-9:
            return BrokerReport("filled", S.FILLED, oid, updates=updates)
        m = (self.cost_fn or _cost_model)(sym, sign * remaining)
        cost_bps = float(m.get("half_spread_bps") or 0) + float(m.get("impact_bps") or 0)
        px = float(close) * (1 + sign * max(cost_bps, 0.0) / 1e4)
        ot = order.get("order_type") or "market"
        lim, stop = order.get("limit_price"), order.get("stop_price")
        triggered = bool(order.get("stop_triggered"))
        if ot in ("stop", "stop_limit") and not triggered:
            hit = close >= stop if sign > 0 else close <= stop
            if not hit:
                return BrokerReport("accepted", S.ACK, oid, reason=f"stop {stop:g} not triggered (close {close:g})",
                                    updates=updates)
            triggered = True
            updates["stop_triggered"] = 1
        if ot in ("limit", "stop_limit"):
            marketable = px <= lim if sign > 0 else px >= lim
            if not marketable:
                return BrokerReport("accepted", S.ACK, oid,
                                    reason=f"limit {lim:g} not marketable (modelled {px:.4f})", updates=updates)
        tax_bps = float((m.get("tax_buy_bps") if sign > 0 else m.get("tax_sell_bps")) or 0)
        notional = remaining * px
        comm_bps = self.commission_bps if self.commission_bps is not None else _fund_commission_bps()
        commission = notional * max(comm_bps, 0.0) / 1e4
        taxes = notional * max(tax_bps, 0.0) / 1e4
        n = int(order.get("exec_count") or 0) + 1
        ex = ExecReport(exec_id=f"{oid}-E{n}", quantity=remaining, price=px, ts=_now(), fees=round(commission, 6),
                        taxes=round(taxes, 6), fee_source="modelled", reference_price=float(close),
                        est_cost_bps=round(cost_bps, 2),
                        raw={"close": close, "bar": bar_date, "cost_bps": cost_bps, "order_type": ot})
        return BrokerReport("filled", S.FILLED, oid, executions=[ex], updates=updates,
                            reason=f"close {close:g} ({bar_date}) + {cost_bps:.1f} bp modelled spread/impact")


def _daily_close(symbol: str) -> Tuple[Optional[float], Optional[str]]:
    try:
        from api.market_bars import bars
        b = bars(symbol, "1d", "1mo")["bars"]
        return (float(b[-1]["c"]), str(b[-1]["t"])[:10]) if b else (None, None)
    except Exception:                                                          # noqa: BLE001 — no data
        return None, None


def _cost_model(symbol: str, signed_qty: float) -> Dict[str, float]:
    from api import execution
    return execution.modelled_cost_bps(symbol, signed_qty)


def _fund_commission_bps() -> float:
    try:
        from api import fund_store
        return float(fund_store.get_settings().get("cost_bps") or 0)
    except Exception:                                                          # noqa: BLE001
        return 0.0


# ── Alpaca paper ─────────────────────────────────────────────────────────────
class AlpacaPaperAdapter:
    """Alpaca PAPER trading. Credentials from ALPACA_API_KEY / ALPACA_SECRET_KEY; the host can't be changed."""
    name, mode, paper = "alpaca_paper", "broker_paper", True

    def __init__(self, session=None, key: Optional[str] = None, secret: Optional[str] = None):
        self.key = key if key is not None else os.getenv("ALPACA_API_KEY", "")
        self.secret = secret if secret is not None else os.getenv("ALPACA_SECRET_KEY", "")
        self._session = session

    @property
    def s(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def _h(self) -> Dict[str, str]:
        return {"APCA-API-KEY-ID": self.key, "APCA-API-SECRET-KEY": self.secret}

    def capabilities(self) -> Dict[str, Any]:
        return {"adapter": self.name, "mode": self.mode, "order_types": ["market", "limit", "stop", "stop_limit", *ALGO_LIMIT_TYPES],
                "time_in_force": ["day", "gtc"], "sessions": ["regular"], "bracket": None,
                "bracket_reason": "not implemented for the Alpaca paper adapter (no verified broker-paper trial)",
                "cancel": True, "lookup_by_client_id": True, "partial_fills": True, "fees": "not reported per order",
                "notes": ["Executions are derived from the order's cumulative filled quantity and average price "
                          "(id = broker order id + cumulative quantity), not from per-fill activity records.",
                          "Unverified against the live paper service in this build: no broker-paper trial has been "
                          "authorised."]}

    def verify(self) -> Dict[str, Any]:
        if not (self.key and self.secret):
            raise Unavailable("ALPACA_API_KEY / ALPACA_SECRET_KEY are not set — broker paper trading is unavailable "
                              "(no fallback to simulation)")
        import requests
        try:
            r = self.s.get(f"{PAPER_URL}/v2/account", headers=self._h(), timeout=10)
        except requests.RequestException as e:
            raise Unavailable(f"Alpaca paper API unreachable: {type(e).__name__}")
        if r.status_code in (401, 403):
            raise Unavailable("Alpaca paper API refused the credentials (are they paper keys?)")
        if r.status_code >= 300:
            raise Unavailable(f"Alpaca paper account check failed: HTTP {r.status_code}")
        a = r.json()
        if str(a.get("status", "")).upper() != "ACTIVE":
            raise Unavailable(f"Alpaca paper account status is {a.get('status')}")
        pinned = (os.getenv("ALPACA_PAPER_ACCOUNT") or "").strip()
        acct = a.get("account_number") or a.get("id")
        if pinned and acct != pinned:
            raise Unavailable(f"the credentials reach account {acct}, not the pinned ALPACA_PAPER_ACCOUNT {pinned}")
        return {"ok": True, "account": a.get("account_number") or a.get("id"), "environment": PAPER_URL,
                "paper": True, "currency": a.get("currency"), "buying_power": a.get("buying_power"),
                "buying_power_source": "broker (Alpaca paper account)"}

    def asset_rules(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        """Tradability and increments from Alpaca's asset record (GET /v2/assets/{symbol}): `tradable`, `fractionable`,
        `min_order_size`, `min_trade_increment`, `price_increment` when present; US equity price increments otherwise
        follow Reg NMS Rule 612. Orders are whole shares here (fractional orders are not implemented in this adapter).
        Any failure → available = False with the reason (the order is refused, never validated by a guess)."""
        import requests
        if not (self.key and self.secret):
            return {"available": False, "reason": "broker credentials not set: Alpaca asset metadata unavailable"}
        try:
            r = self.s.get(f"{PAPER_URL}/v2/assets/{rec['symbol']}", headers=self._h(), timeout=10)
        except requests.RequestException as e:
            return {"available": False, "reason": f"Alpaca asset lookup failed: {type(e).__name__}"}
        if r.status_code == 404:
            return {"available": False, "reason": f"Alpaca has no asset {rec['symbol']}"}
        if r.status_code >= 300:
            return {"available": False, "reason": f"Alpaca asset lookup failed: HTTP {r.status_code}"}
        a = r.json()

        def f(x):
            try:
                return float(x) if x not in (None, "") else None
            except (TypeError, ValueError):
                return None
        if (a.get("class") or "us_equity") != "us_equity":
            return {"available": False, "reason": f"asset class {a.get('class')} is not supported by this adapter"}
        if str(a.get("exchange") or "").upper() == "OTC":
            return {"available": False, "reason": f"{rec['symbol']} trades OTC: not an NMS "
                                                  "stock, so the Rule 612 increments implemented here don't apply"}
        return {"available": True, "source": "Alpaca asset record + Reg NMS Rule 612", "tradable": bool(a.get("tradable")),
                "status": a.get("status"), "fractionable": bool(a.get("fractionable")), "quantity_increment": 1.0,
                "min_quantity": max(1.0, f(a.get("min_order_size")) or 1.0), "price_increment": f(a.get("price_increment")),
                "tick_rule": "rule_612", "exchange": a.get("exchange"), "shortable": a.get("shortable"),
                "easy_to_borrow": a.get("easy_to_borrow"),
                "notes": ["whole shares only (fractional orders not implemented)"]}

    def submit(self, order: Dict[str, Any]) -> BrokerReport:
        import requests
        body = {"symbol": order["symbol"], "qty": f"{float(order['quantity']):g}", "side": order["side"].lower(),
                "type": order.get("order_type") or "market", "time_in_force": order.get("tif") or "day",
                "client_order_id": order["client_order_id"]}
        if body["type"] in ALGO_LIMIT_TYPES:
            from api.oms.ticket import errors
            problems = errors(order, self.capabilities())
            if problems:
                raise Refused(", ".join(problems))
            body["advanced_instructions"] = {"algorithm": body["type"].upper()}
            body["order_class"] = "simple"
            body["type"] = "limit"
        if order.get("limit_price") is not None:
            body["limit_price"] = f"{float(order['limit_price']):g}"
        if order.get("stop_price") is not None:
            body["stop_price"] = f"{float(order['stop_price']):g}"
        try:
            r = self.s.post(f"{PAPER_URL}/v2/orders", json=body, headers=self._h(), timeout=10)
        except requests.ConnectTimeout as e:                     # TCP connect failed: nothing was sent
            raise Unavailable(f"Alpaca paper API unreachable: {type(e).__name__}")
        except requests.RequestException as e:                   # read timeout / reset: may have been accepted
            raise Uncertain(f"{type(e).__name__} after sending")
        if r.status_code >= 500:
            raise Uncertain(f"HTTP {r.status_code} from the broker")
        if r.status_code == 422 and "client_order_id" in r.text.lower():
            raise Uncertain("the broker already has this client order id — reconciling")
        if r.status_code >= 300:
            raise Refused(f"HTTP {r.status_code}: {r.text[:200]}")
        return self._report(r.json())

    def lookup(self, order: Dict[str, Any]) -> Optional[BrokerReport]:
        import requests
        try:
            if order.get("broker_order_id"):
                r = self.s.get(f"{PAPER_URL}/v2/orders/{order['broker_order_id']}", headers=self._h(), timeout=10)
            else:
                r = self.s.get(f"{PAPER_URL}/v2/orders:by_client_order_id", headers=self._h(), timeout=10,
                               params={"client_order_id": order["client_order_id"]})
        except requests.RequestException as e:
            raise Unavailable(f"lookup failed: {type(e).__name__}")
        if r.status_code == 404:
            return None
        if r.status_code >= 300:
            raise Unavailable(f"lookup failed: HTTP {r.status_code}")
        return self._report(r.json())

    def cancel(self, order: Dict[str, Any]) -> Optional[BrokerReport]:
        import requests
        if not order.get("broker_order_id"):
            raise Unavailable("no broker order id yet: reconcile first")
        try:
            r = self.s.delete(f"{PAPER_URL}/v2/orders/{order['broker_order_id']}", headers=self._h(), timeout=10)
        except requests.RequestException as e:
            raise Uncertain(f"cancel request {type(e).__name__}")
        if r.status_code in (200, 204):
            return BrokerReport("pending_cancel", S.CANCEL_PENDING, order["broker_order_id"])
        if r.status_code == 422:
            raise Refused("the broker says the order is no longer cancelable (filled or done)")
        raise Unavailable(f"cancel failed: HTTP {r.status_code}")

    @staticmethod
    def _report(o: Dict[str, Any]) -> BrokerReport:
        def f(x):
            try:
                return float(x) if x not in (None, "") else None
            except (TypeError, ValueError):
                return None
        st = str(o.get("status") or "")
        return BrokerReport(st, S.from_alpaca(st), o.get("id"), cum_qty=f(o.get("filled_qty")) or 0.0,
                            avg_price=f(o.get("filled_avg_price")), raw={k: o.get(k) for k in (
                                "id", "client_order_id", "status", "filled_qty", "filled_avg_price", "submitted_at",
                                "filled_at", "canceled_at", "expired_at", "updated_at", "type", "limit_price",
                                "stop_price", "time_in_force")})
