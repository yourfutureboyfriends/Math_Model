"""Common interface for official company registries.

An adapter answers registry questions only: who is registered, under which legal form, with what status, filings,
control and charges. It never infers listing status, deal availability or financial performance. Unknown stays unknown.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional


class RegistryError(RuntimeError):
    """A registry request failed. `code` is stable for the UI; `retryable` says whether trying again can help."""

    def __init__(self, message: str, code: str, retryable: bool = False, status: int = 502):
        super().__init__(message)
        self.code, self.retryable, self.status = code, retryable, status


class MissingCredentials(RegistryError):
    def __init__(self, message: str):
        super().__init__(message, "missing_credentials", retryable=False, status=424)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TTLCache:
    """Small bounded in-process cache (public registry data only; never credentials)."""

    def __init__(self, max_items: int = 500):
        self._d: "OrderedDict[str, tuple]" = OrderedDict()
        self._lock = threading.Lock()
        self.max_items = max_items
        self.hits = self.misses = 0

    def get_or(self, key: str, ttl: float, fn: Callable[[], Any]) -> Any:
        with self._lock:
            hit = self._d.get(key)
            if hit and time.time() - hit[0] < ttl:
                self._d.move_to_end(key)
                self.hits += 1
                return hit[1]
            self.misses += 1
        val = fn()
        with self._lock:
            self._d[key] = (time.time(), val)
            self._d.move_to_end(key)
            while len(self._d) > self.max_items:
                self._d.popitem(last=False)
        return val

    def clear(self):
        with self._lock:
            self._d.clear()


class RegistryAdapter:
    """Interface every jurisdiction adapter implements."""
    jurisdiction: str = ""            # ISO 3166-1 alpha-2
    registry: str = ""                # stable registry id, part of the company identity
    name: str = ""

    def configured(self) -> bool: ...
    def setup(self) -> Dict[str, Any]: ...
    def search(self, filters: Dict[str, Any], start: int, size: int) -> Dict[str, Any]: ...
    def profile(self, number: str) -> Dict[str, Any]: ...


def identity_key(jurisdiction: str, registry: str, number: str) -> str:
    """Stable identity: jurisdiction + registry + registration number. Never a ticker."""
    return f"{jurisdiction.upper()}:{registry}:{number.strip().upper()}"


def evidence(value: Any, source: str, field: str, retrieved_at: str, url: Optional[str] = None) -> Dict[str, Any]:
    return {"value": value, "source": source, "field": field, "retrieved_at": retrieved_at, "url": url}


COVERAGE: List[Dict[str, Any]] = [
    {"jurisdiction": "GB", "name": "United Kingdom", "registry": "companies_house", "status": "adapter",
     "note": "Companies House public data API (England & Wales, Scotland, Northern Ireland). Needs a free API key."},
]
