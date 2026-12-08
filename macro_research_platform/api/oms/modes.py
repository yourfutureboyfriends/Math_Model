"""
Execution modes, kept separate and always labelled:

  local_simulation   explicit local simulator (default). Never presented as broker activity.
  broker_paper       a broker's PAPER environment — Alpaca paper only in this build (EXECUTION_MODE=broker_paper, or the
                     legacy BROKER_ROUTING=alpaca_paper). Requires credentials AND a successful account check before
                     each submission. Missing credentials or a failed check make the mode UNAVAILABLE: orders are
                     refused, never silently simulated instead.
  read_only_live     live broker DATA (IBKR Flex / Client Portal, api/brokerage/ibkr.py): positions, cash and
                     reconciliation only. Not an execution mode.
  live               live execution: DISABLED in this build. Any configuration asking for it is refused.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, Optional

from api.oms.adapters import AlpacaPaperAdapter, LocalSimulator, Unavailable

MODES = ("local_simulation", "broker_paper")
LIVE_ENABLED = False

_override: Optional[Callable[[str], Any]] = None      # tests: deterministic fake adapters


def set_adapter_factory(fn: Optional[Callable[[str], Any]]) -> None:
    """Replace adapter construction (tests only); None restores the default."""
    global _override
    _override = fn


def configured_mode() -> str:
    """The fund's default execution mode from the environment (live requests are refused, not mapped)."""
    m = (os.getenv("EXECUTION_MODE") or "").strip().lower()
    if not m and os.getenv("BROKER_ROUTING", "").strip().lower() == "alpaca_paper":
        m = "broker_paper"
    if m in ("live", "broker_live", "alpaca_live"):
        return "live_refused"
    return m if m in MODES else "local_simulation"


def available_modes() -> tuple:
    """The selectable modes: local simulation, broker paper, and the test fixture broker only when OMS_FIXTURE_BROKER=1."""
    from api.oms import fixture
    return MODES + (("fixture_broker",) if fixture.enabled() else ())


def adapter_for(mode: str):
    """The adapter of `mode`. Raises Unavailable for live or unknown modes."""
    if _override is not None:
        return _override(mode)
    if mode == "fixture_broker":
        from api.oms import fixture
        if not fixture.enabled():
            raise Unavailable("the test fixture broker is not enabled on this server")
        return fixture.FixtureBroker()
    if mode == "local_simulation":
        return LocalSimulator()
    if mode == "broker_paper":
        return AlpacaPaperAdapter()
    if mode == "live_refused" or mode == "live":
        raise Unavailable("live execution is disabled in this build")
    raise Unavailable(f"unknown execution mode {mode!r}")


def status(verify: bool = False) -> Dict[str, Any]:
    """What can execute right now. `verify` runs the adapter's account/environment check (network for paper)."""
    mode = configured_mode()
    out: Dict[str, Any] = {"configured_mode": mode, "live_execution": "disabled", "modes": {}}
    for m in available_modes():
        row: Dict[str, Any] = {"mode": m}
        try:
            a = adapter_for(m)
            row["adapter"] = a.name
            row["capabilities"] = a.capabilities()
            if m in ("local_simulation", "fixture_broker") or verify:
                row["verification"] = a.verify()
                row["available"] = True
            else:
                creds = bool(os.getenv("ALPACA_API_KEY") and os.getenv("ALPACA_SECRET_KEY"))
                row["available"] = None if creds else False
                row["reason"] = ("credentials present; account not yet verified" if creds
                                 else "ALPACA_API_KEY / ALPACA_SECRET_KEY not set")
        except Unavailable as e:
            row["available"] = False
            row["reason"] = str(e)
        out["modes"][m] = row
    out["read_only_live"] = {"broker": "IBKR", "routes": ["/api/v1/broker/ibkr", "/api/v1/broker/ibkr/snapshot",
                                                        "/api/v1/broker/ibkr/reconcile"], "order_routing": False}
    if mode == "live_refused":
        out["warning"] = "EXECUTION_MODE asks for live execution, which is disabled: execution falls to no mode"
    return out
