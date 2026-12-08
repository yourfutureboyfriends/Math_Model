#!/usr/bin/env python3
"""
Live Smoke-Test CLI for All Free Official Institutional Public-Data Feeds.

Run outside the offline test sandbox to verify real-time upstream reachability & schema parsing
across all zero-license government, central bank, SDR, and exchange endpoints:
    ../.venv/bin/python scripts/verify_live_official_feeds.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    if os.environ.get("MACRO_TEST_OFFLINE") == "1":
        print("MACRO_TEST_OFFLINE=1 is set; skipping live network probes.")
        return 0

    from api.providers import official_rates_credit_feeds as deep
    from api.providers import free_institutional_adapters as free
    from api import cot

    checks = [
        ("US Treasury Daily Par Curve", lambda: deep.fetch_us_treasury_curve(real=False)),
        ("US Treasury Daily TIPS Real Curve", lambda: deep.fetch_us_treasury_curve(real=True)),
        ("US Fiscal Data ZN Deliverable Basket", lambda: deep.fetch_treasury_deliverable_basket("ZN")),
        ("DTCC SDR OTC Rates Swap Curve (USD)", lambda: deep.fetch_dtcc_rates_swap_curve(currency="USD")),
        ("DTCC SDR OTC Credit CDS Tape", deep.fetch_dtcc_credit_cds_tape),
        ("ECB AAA Eurozone Yield Curve & ESTR", deep.fetch_ecb_aaa_curve),
        ("Japan MOF Daily JGB Curve", deep.fetch_japan_mof_jgb_curve),
        ("Bank of Canada Valet Bond Curve", deep.fetch_canada_boc_curve),
        ("RBA Table F2 Australian Bond Curve", deep.fetch_australia_rba_curve),
        ("OFR Short-Term Funding & Repo Stress", deep.fetch_ofr_funding_and_dealer_stress),
        ("CBOE Cross-Asset Vol & Skew Surface", deep.fetch_cboe_cross_asset_vol_surface),
        ("NY Fed SOFR Reference Rates", lambda: free.FreeFXForwardAdapter().fetch_nyfed_rates("secured", "sofr", 5)),
        ("BIS Central Bank Policy Rates", lambda: {"available": bool(free.FreeFXForwardAdapter().fetch_bis_series("WS_CBPOL")), "source": "BIS_SDMX_v2"}),
        ("CFTC 28-Contract Institutional COT", cot.fetch_cot_institutional),
    ]

    ok_count = 0
    print(f"{'Feed':<42} {'Status':<8} {'As Of / Detail'}")
    print("-" * 82)
    for name, fn in checks:
        try:
            res = fn()
            ok = bool(res.get("available", True) and not res.get("error"))
            if ok:
                ok_count += 1
            detail = (res.get("as_of") or res.get("source") or "ok") if ok else (res.get("error") or res.get("errors") or "unavailable")
            print(f"{name:<42} {'OK' if ok else 'FAIL':<8} {detail}")
        except Exception as e:
            print(f"{name:<42} {'ERR':<8} {type(e).__name__}: {e}")
    print("-" * 82)
    print(f"Summary: {ok_count}/{len(checks)} official public feeds reachable.")
    return 0 if ok_count > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
