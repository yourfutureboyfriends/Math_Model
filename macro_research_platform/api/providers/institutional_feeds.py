"""
Institutional Data Provider Interfaces & Registry (Phase 2).

Defines clean, provider-agnostic protocols for the five institutional multi-asset data domains that
free public feeds (Yahoo Finance, scraped HTML, revised FRED) cannot supply at hedge-fund fidelity:

  1. FuturesCurveProvider        — roll-adjusted continuous contracts, full contract term-structure curves,
                                   contract multipliers, tick tables, and exchange initial/maintenance margins
                                   (Databento, CME/ICE, CSI Data, Bloomberg).
  2. FXForwardProvider           — traded FX spot, forward points, NDFs, and cross-currency basis
                                   (Bloomberg, Refinitiv, WM/Refinitiv).
  3. OptionSurfaceProvider       — historical listed option chains, implied vol surfaces, and swaption cubes
                                   (OptionMetrics, ORATS, SpiderRock, OPRA).
  4. SurvivorshipFreeEquityProvider — point-in-time index constituents, corporate actions, and delisting returns
                                   (CRSP, Compustat, Norgate, Sharadar).
  5. MacroPITProvider            — point-in-time macro release vintages + market survey consensus expectations
                                   (Macrobond, Haver, Bloomberg ECO, ALFRED).

Fail-closed contract: when no licensed provider is registered for a domain, calls return an explicit
`{"available": False, "status": "unconfigured", ...}` payload or raise `FeedUnavailableError`.
This module NEVER fabricates prices, forward points, option chains, or historical vintages.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, Sequence, runtime_checkable


class FeedUnavailableError(RuntimeError):
    """Raised when a required institutional data provider is not configured or unavailable."""


@runtime_checkable
class FuturesCurveProvider(Protocol):
    name: str
    def continuous_series(self, root: str, start: str, end: str, adjust: str = "panama") -> Dict[str, Any]: ...
    def term_structure(self, root: str, as_of: str) -> Dict[str, Any]: ...
    def contract_spec(self, root: str) -> Dict[str, Any]: ...


@runtime_checkable
class FXForwardProvider(Protocol):
    name: str
    def forward_curve(self, base: str, quote: str, as_of: str, tenors: Sequence[str] = ("1M", "3M", "6M", "1Y")) -> Dict[str, Any]: ...
    def historical_forwards(self, base: str, quote: str, tenor: str, start: str, end: str) -> Dict[str, Any]: ...


@runtime_checkable
class OptionSurfaceProvider(Protocol):
    name: str
    def option_chain(self, underlying: str, as_of: str) -> Dict[str, Any]: ...
    def vol_surface(self, underlying: str, as_of: str) -> Dict[str, Any]: ...


@runtime_checkable
class SurvivorshipFreeEquityProvider(Protocol):
    name: str
    def constituents(self, index_id: str, as_of: str) -> List[str]: ...
    def delisting_returns(self, symbols: Sequence[str]) -> Dict[str, Dict[str, Any]]: ...


@runtime_checkable
class MacroPITProvider(Protocol):
    name: str
    def vintage_series(self, series_id: str, as_of: str) -> Dict[str, Any]: ...
    def consensus_history(self, series_id: str, start: str, end: str) -> Dict[str, Any]: ...


DOMAINS = (
    "futures_curve",
    "fx_forward",
    "option_surface",
    "survivorship_free_equity",
    "macro_pit",
)

_REGISTRY: Dict[str, Any] = {}


def register_provider(domain: str, provider: Any) -> None:
    """Register a licensed provider implementation for one of `DOMAINS`."""
    if domain not in DOMAINS:
        raise ValueError(f"Unknown institutional data domain: {domain!r}. Expected one of {DOMAINS}")
    _REGISTRY[domain] = provider


def unregister_provider(domain: str) -> None:
    _REGISTRY.pop(domain, None)


def get_provider(domain: str, *, required: bool = False) -> Optional[Any]:
    """Return the registered provider for `domain`, or raise `FeedUnavailableError` when `required=True`."""
    if domain not in DOMAINS:
        raise ValueError(f"Unknown institutional data domain: {domain!r}")
    p = _REGISTRY.get(domain)
    if p is None and required:
        raise FeedUnavailableError(
            f"Institutional feed '{domain}' is not configured. Register a licensed provider via "
            f"api.providers.institutional_feeds.register_provider('{domain}', adapter)."
        )
    return p


def status() -> Dict[str, Any]:
    """Audit-ready readiness status of every institutional data domain."""
    domains = {}
    for d in DOMAINS:
        p = _REGISTRY.get(d)
        domains[d] = {
            "configured": p is not None,
            "provider": getattr(p, "name", type(p).__name__) if p is not None else None,
            "tier": getattr(p, "tier", "licensed") if p is not None else None,
            "status": "configured" if p is not None else "unconfigured",
        }
    return {
        "configured_count": sum(1 for v in domains.values() if v["configured"]),
        "total_domains": len(DOMAINS),
        "domains": domains,
    }


def fetch_or_unavailable(domain: str, method: str, *args: Any, **kwargs: Any) -> Dict[str, Any]:
    """Invoke `method` on the registered provider for `domain`, failing closed with a structured
    unavailable record when no provider is configured (never fabricating data)."""
    p = get_provider(domain)
    if p is None:
        return {
            "available": False,
            "status": "unconfigured",
            "domain": domain,
            "method": method,
            "reason": f"No licensed provider configured for '{domain}'; synthetic fallback refused.",
        }
    fn = getattr(p, method)
    res = fn(*args, **kwargs)
    return {"available": True, "status": "ok", "domain": domain,
            "provider": getattr(p, "name", type(p).__name__), "data": res}
