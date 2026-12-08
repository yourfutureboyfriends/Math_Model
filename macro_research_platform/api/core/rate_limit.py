"""
Per-client rate limits for unauthenticated API traffic (token buckets, in-process).

  anonymous reads/writes   RATE_LIMIT_ANON_PER_MIN (default 600) per client IP
  POST /api/auth/login     RATE_LIMIT_LOGIN_PER_MIN (default 20) per client IP, signed in or not
                           (the account lockout in api/core/accounts.py still applies per account)

Signed-in users are not limited here. A refused request gets 429 with Retry-After. RATE_LIMIT_DISABLED=1 turns it off
(tests that hammer endpoints). The client is the socket peer; X-Forwarded-For is trusted only with
RATE_LIMIT_TRUST_PROXY=1, so a client cannot pick its own bucket.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Dict, Tuple

from fastapi import Request
from api.core.json_safe import SafeJSONResponse as JSONResponse

_lock = threading.Lock()
_buckets: Dict[Tuple[str, str], Tuple[float, float]] = {}      # (scope, client) -> (tokens, last refill)


def _limit(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def client_of(request: Request) -> str:
    if os.getenv("RATE_LIMIT_TRUST_PROXY") == "1":
        parts = [p.strip() for p in (request.headers.get("x-forwarded-for") or "").split(",") if p.strip()]
        if parts:
            # Rightmost hops are appended by trusted reverse proxies; leftmost values are client-spoofable
            try:
                hops = max(1, int(os.getenv("RATE_LIMIT_TRUSTED_HOPS", "1")))
            except ValueError:
                hops = 1
            return parts[-min(hops, len(parts))]
    return request.client.host if request.client else "unknown"


def take(scope: str, client: str, per_min: int, now: float | None = None) -> float:
    """Take one token; returns 0 when allowed, else the seconds until a token is available."""
    now = time.monotonic() if now is None else now
    rate = per_min / 60.0
    with _lock:
        if len(_buckets) > 50_000:                       # bound memory even under rotating-IP single requests
            for k, _ in sorted(_buckets.items(), key=lambda kv: kv[1][1])[:25_000]:
                _buckets.pop(k, None)
        tokens, last = _buckets.get((scope, client), (float(per_min), now))
        tokens = min(float(per_min), tokens + (now - last) * rate)
        if tokens >= 1.0:
            _buckets[(scope, client)] = (tokens - 1.0, now)
            return 0.0
        _buckets[(scope, client)] = (tokens, now)
        return (1.0 - tokens) / rate


def reset() -> None:
    with _lock:
        _buckets.clear()


async def rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if os.getenv("RATE_LIMIT_DISABLED") == "1" or not path.startswith("/api/") or request.method == "OPTIONS":
        return await call_next(request)
    client = client_of(request)
    wait = 0.0
    if path == "/api/auth/login" and request.method == "POST":
        wait = take("login", client, _limit("RATE_LIMIT_LOGIN_PER_MIN", 20))
    elif not getattr(request.state, "user", None):
        wait = take("anon", client, _limit("RATE_LIMIT_ANON_PER_MIN", 600))
    if wait > 0:
        return JSONResponse({"detail": "Too many requests — slow down", "retry_after_s": round(wait, 1)},
                            status_code=429, headers={"Retry-After": str(max(1, int(wait + 0.999)))})
    return await call_next(request)
