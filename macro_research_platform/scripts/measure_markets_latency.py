"""Repeatable latency probe for the Markets pages that were slow on first visit (FSRC, TRA, WPE, EXTH).

Measures, separately:
  * API time  — wall time of GET on the local backend (localhost, so ~all of it is server processing), with the
                response's own cache flags (`stale`, `stale_age_s`) recorded so warm, stale-served and cold builds are
                told apart;
  * upstream  — with --upstream, ONE direct call per provider (a Yahoo fund lookup, the Benzinga movers snapshot), so
                provider latency is not mistaken for application slowness.
Browser rendering is measured separately in the browser (Performance API), not here.

Polite by design: a few samples per run with a pause between them, no cache flushing, no parallel bursts. Append the
JSON lines to a log and run it on several days (and once just after a backend restart) to build a cold/warm picture:

    .venv/bin/python macro_research_platform/scripts/measure_markets_latency.py --samples 3 \
        --log macro_research_platform/data/latency_markets.jsonl
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PAGES = {
    "FSRC": "/api/v1/mkt/fsrc",
    "TRA": "/api/v1/mkt/tra?set=assets",
    "WPE": "/api/v1/mkt/wpe",
    "EXTH": "/api/v1/mkt/exth?session=PRE_MARKET&min_cap=500000000",
}


def _get(base: str, path: str, timeout: float) -> dict:
    t0 = time.perf_counter()
    status, body, err = None, b"", None
    try:
        with urllib.request.urlopen(base + path, timeout=timeout) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body, err = e.code, e.read(), f"HTTP {e.code}"
    except Exception as e:                                          # noqa: BLE001 — record, do not retry
        err = f"{type(e).__name__}: {e}"
    ms = (time.perf_counter() - t0) * 1000
    stale = stale_age = detail = None
    try:
        j = json.loads(body or b"{}")
        if isinstance(j, dict):
            stale, stale_age, detail = j.get("stale"), j.get("stale_age_s"), j.get("detail")
    except ValueError:
        pass
    return {"status": status, "ms": round(ms, 1), "bytes": len(body), "stale": stale, "stale_age_s": stale_age,
            "error": err, "detail": (str(detail)[:160] if detail else None)}


def _upstream() -> dict:
    """One direct call per provider, timed, BYPASSING the app's cache (it neither reads nor writes the shared cache).
    The Benzinga key is read from the app's config and never printed."""
    out = {}
    sys.path.insert(0, ".")
    try:
        import yfinance as yf
        t0 = time.perf_counter()
        yf.Ticker("EWJ").info
        out["yahoo_fund_info_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    except Exception as e:                                          # noqa: BLE001
        out["yahoo_fund_info_error"] = f"{type(e).__name__}"[:160]
    try:
        import requests
        from api.providers import benzinga
        key = benzinga.api_key()
        if key:
            t0 = time.perf_counter()
            r = requests.get(f"{benzinga.BASE}/v1/market/movers", params={"maxResults": 100, "session": "PRE_MARKET", "token": key},
                             headers={"accept": "application/json"}, timeout=25)
            out["benzinga_movers_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            out["benzinga_movers_status"] = r.status_code
        else:
            out["benzinga_movers_error"] = "no key configured"
    except Exception as e:                                          # noqa: BLE001
        out["benzinga_movers_error"] = f"{type(e).__name__}"[:160]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--pause", type=float, default=2.0, help="seconds between samples")
    ap.add_argument("--timeout", type=float, default=200.0)
    ap.add_argument("--upstream", action="store_true", help="also time one direct call per provider")
    ap.add_argument("--log", help="append one JSON line per run to this file")
    a = ap.parse_args()
    run = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "base": a.base, "pages": {}}
    for code, path in PAGES.items():
        rows = []
        for i in range(a.samples):
            rows.append(_get(a.base, path, a.timeout))
            if i + 1 < a.samples:
                time.sleep(a.pause)
        ok = [r["ms"] for r in rows if r["status"] == 200]
        run["pages"][code] = {"path": path, "samples": rows, "n_ok": len(ok),
                              "first_ms": rows[0]["ms"], "median_ok_ms": statistics.median(ok) if ok else None}
        print(f"{code:5} first {rows[0]['ms']:>9.1f} ms  status {rows[0]['status']}  stale={rows[0]['stale']}  "
              f"median(ok, n={len(ok)}) {run['pages'][code]['median_ok_ms']}  "
              f"{rows[0]['error'] or ''} {rows[0]['detail'] or ''}")
    if a.upstream:
        run["upstream"] = _upstream()
        print("upstream", run["upstream"])
    if a.log:
        with open(a.log, "a") as f:
            f.write(json.dumps(run) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
