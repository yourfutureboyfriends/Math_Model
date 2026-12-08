"""
QUARANTINED legacy Alpaca brokerage code (moved from api/brokerage/ on 2026-11-14; see docs/TRADING_CAPABILITY_AUDIT.md).

Why it is quarantined, not used:
  * its router (`/brokerage/*`) was never mounted by api/main.py or any other entrypoint;
  * without credentials it silently switched to a MOCK client that fabricated fills at invented prices;
  * the mock filled market orders instantly and left limit orders "pending" forever; requested limit prices could be
    reported as the order's price; sides were free strings; `Strategy` enum options had no implementation;
  * no client order id, no reconciliation, no ledger link — fills never reached the platform's books;
  * the real client chose paper vs live from a flag, not from a verified environment.

The supported path is api/oms (AlpacaPaperAdapter for broker paper; LocalSimulator for explicit simulation).
Importing this package raises, so nothing can mount it by accident.
"""
raise ImportError("api.brokerage._legacy_alpaca is quarantined — use api.oms (see docs/TRADING_CAPABILITY_AUDIT.md)")
