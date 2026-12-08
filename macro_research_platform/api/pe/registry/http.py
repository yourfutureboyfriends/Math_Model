"""Shared, polite HTTP access for registry providers.

Per provider: a token-bucket rate limit (below each source's documented or observed limit), a request timeout, bounded
retries for transient failures on reads (429 / 5xx / timeout, honouring a short Retry-After), and one stable error
vocabulary so the UI can tell apart: a refusal (credentials / plan), a rate limit, an outage, a timeout, a malformed
answer, "not found" and "no results". Successes and failures update a small persisted health record per provider.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import threading
import time
from typing import Any, Dict, Optional

from api.pe.registry.base import RegistryError, now_iso

USER_AGENT = "MacroResearchPlatform/1.0 (company research; read-only)"
TIMEOUT = (5, 20)
_RETRY_DELAYS = (1.0, 3.0)


class Bucket:
    def __init__(self, rate_per_s: float, burst: int = 2):
        self.rate, self.capacity = rate_per_s, float(burst)
        self.tokens, self.at = float(burst), time.monotonic()
        self.lock = threading.Lock()

    def take(self, max_wait: float = 8.0) -> None:
        """Wait for a token (at most max_wait seconds); refuse locally rather than exceed the provider's limit."""
        deadline = time.monotonic() + max_wait
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.at) * self.rate)
                self.at = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate
            if time.monotonic() + wait > deadline:
                raise RegistryError("Local rate limit for this provider reached; try again shortly.", "rate_limited",
                                    retryable=True, status=429)
            time.sleep(min(wait, 1.0))


_buckets: Dict[str, Bucket] = {}


def bucket(provider: str, rate_per_s: float) -> Bucket:
    if provider not in _buckets:
        _buckets[provider] = Bucket(rate_per_s)
    return _buckets[provider]


# ── health (persisted, tiny) ────────────────────────────────────────────────────────────────────────────────────────
def _health_db():
    import sqlite3
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=5)
    c.execute("CREATE TABLE IF NOT EXISTS registry_provider_health (provider TEXT PRIMARY KEY, last_success TEXT, "
              "last_failure TEXT, last_error_code TEXT, last_error TEXT, consecutive_failures INTEGER NOT NULL DEFAULT 0)")
    return c


def record(provider: str, ok: bool, code: Optional[str] = None, message: Optional[str] = None) -> None:
    try:
        from api.workflows.telemetry import count
        count(f"provider.registry.{provider}.{'ok' if ok else (code or 'error')}")
        c = _health_db()
        try:
            if ok:
                c.execute("INSERT INTO registry_provider_health(provider,last_success,consecutive_failures) VALUES(?,?,0) "
                          "ON CONFLICT(provider) DO UPDATE SET last_success=excluded.last_success, consecutive_failures=0",
                          (provider, now_iso()))
            else:
                c.execute("INSERT INTO registry_provider_health(provider,last_failure,last_error_code,last_error,consecutive_failures) "
                          "VALUES(?,?,?,?,1) ON CONFLICT(provider) DO UPDATE SET last_failure=excluded.last_failure, "
                          "last_error_code=excluded.last_error_code, last_error=excluded.last_error, "
                          "consecutive_failures=consecutive_failures+1", (provider, now_iso(), code, (message or "")[:300]))
            c.commit()
        finally:
            c.close()
    except Exception:                                               # noqa: BLE001 — health must never break a search
        pass


def health() -> Dict[str, Dict[str, Any]]:
    try:
        c = _health_db()
        try:
            cols = ("provider", "last_success", "last_failure", "last_error_code", "last_error", "consecutive_failures")
            return {r[0]: dict(zip(cols, r)) for r in c.execute(f"SELECT {','.join(cols)} FROM registry_provider_health")}
        finally:
            c.close()
    except Exception:                                               # noqa: BLE001
        return {}


def request(provider: str, method: str, url: str, *, rate: float, params: Optional[Dict[str, Any]] = None,
            json_body: Any = None, auth=None, not_found_ok: bool = False, read: Optional[bool] = None) -> Any:
    """One provider call with rate limit, timeout, bounded retries (reads only; a search sent as POST passes
    read=True) and the shared error vocabulary."""
    read = (method == "GET") if read is None else read
    import requests
    attempts = len(_RETRY_DELAYS) + 1
    for attempt in range(attempts):
        bucket(provider, rate).take()
        try:
            r = requests.request(method, url, params=params, json=json_body, auth=auth, timeout=TIMEOUT,
                                 headers={"Accept": "application/json", "User-Agent": USER_AGENT})
        except requests.Timeout:
            err = RegistryError(f"{provider}: no answer in time.", "timeout", retryable=True, status=504)
        except requests.RequestException as e:
            err = RegistryError(f"{provider}: unreachable ({type(e).__name__}).", "unreachable", retryable=True, status=503)
        else:
            if r.status_code == 404:
                if not_found_ok:
                    record(provider, True)
                    return None
                record(provider, True)                              # the provider answered: it is up
                raise LookupError("Not found in this register.")
            if r.status_code in (401, 403):
                err = RegistryError(f"{provider} refused the request ({r.status_code}): credentials or plan do not allow it.",
                                    "refused", retryable=False, status=424)
            elif r.status_code == 429:
                err = RegistryError(f"{provider} rate limit reached; try again shortly.", "rate_limited", retryable=True, status=429)
                ra = r.headers.get("Retry-After")
                if ra and ra.isdigit() and int(ra) <= 10 and attempt + 1 < attempts:
                    time.sleep(int(ra))
                    continue
            elif r.status_code == 400:
                record(provider, True)
                raise ValueError(f"{provider} rejected the search criteria.")
            elif r.status_code >= 500 or r.status_code != 200:
                err = RegistryError(f"{provider} error (HTTP {r.status_code}).", "unavailable", retryable=True, status=503)
            else:
                try:
                    body = r.json()
                except ValueError:
                    err = RegistryError(f"{provider} returned a malformed response.", "malformed_response", retryable=False, status=502)
                else:
                    record(provider, True)
                    return body
        if not err.retryable or not read or attempt + 1 >= attempts:
            record(provider, False, err.code, str(err))
            raise err
        time.sleep(_RETRY_DELAYS[attempt])
    raise RegistryError(f"{provider}: retries exhausted.", "unavailable", retryable=True, status=503)


def dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)
