"""
Institutional Macro Feature Bridge for ML & Neural Networks (Stage 1B).

Harvests our official zero-license institutional feeds into point-in-time, domain-grouped
ML features with strict missingness hygiene (never fabricating missing values):
  - funding_repo:      OFR Short-Term Funding Monitor + NY Fed Primary Dealer fails
  - vol_surface:       CBOE official VIX9D/VIX/VIX3M/VIX6M term slope, VVIX, SKEW, OVX/VIX, GVZ/VIX
  - otc_rates_credit:  DTCC CFTC Part 43 SOFR swap spreads, 2s10s slope, CDX IG & HY spreads
  - cot_positioning:   28-contract CFTC TFF + Disaggregated macro positioning breadth & extremes
  - global_sovereigns: G7/G10 official 10Y yields, US-DE & US-JP differentials, hedged spread dispersion

Snapshots are appended idempotently by ISO date to `data/processed/institutional_macro_features.json`
and exposed to `api/ml/terminal_inputs.py` on a strictly causal next-month publication schedule.
"""
from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "processed"
SNAPSHOT_FILE = DATA_DIR / "institutional_macro_features.json"

INSTITUTIONAL_FEATURE_GROUPS: Dict[str, str] = {
    # OFR Repo & Primary Dealer Funding Stress
    "ofr_sofr_effr_bps": "funding_repo",
    "ofr_gcf_triparty_bps": "funding_repo",
    "ofr_sofr_tgcr_bps": "funding_repo",
    "ofr_dealer_ust_fails_bn": "funding_repo",
    "ofr_stress_code": "funding_repo",
    # CBOE Multi-Asset Implied Vol & Tail Skew
    "cboe_vix_1m": "vol_surface",
    "cboe_vix_vix3m_ratio": "vol_surface",
    "cboe_vix3m_minus_vix": "vol_surface",
    "cboe_skew": "vol_surface",
    "cboe_vvix": "vol_surface",
    "cboe_ovx_vix_ratio": "vol_surface",
    "cboe_gvz_vix_ratio": "vol_surface",
    # DTCC OTC Swap & Credit CDS Tape
    "dtcc_usd_swap_2s10s_bps": "otc_rates_credit",
    "dtcc_usd_swap_10y_pct": "otc_rates_credit",
    "dtcc_cdx_ig_bps": "otc_rates_credit",
    "dtcc_cdx_hy_bps": "otc_rates_credit",
    "dtcc_cdx_hy_ig_ratio": "otc_rates_credit",
    # G7/G10 Sovereign Yield Differentials
    "g7_us_de_10y_bps": "global_sovereigns",
    "g7_us_jp_10y_bps": "global_sovereigns",
    "g7_10y_dispersion_bps": "global_sovereigns",
    # CFTC 28-Contract Institutional Positioning
    "cot_equity_lev_z": "cot_positioning",
    "cot_rates_lev_z": "cot_positioning",
    "cot_fx_usd_z": "cot_positioning",
    "cot_cmdty_mm_z": "cot_positioning",
}


def _finite(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        v = float(val)
        return round(v, 6) if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def extract_features_from_payloads(
    *,
    ofr: Optional[Dict[str, Any]] = None,
    vol: Optional[Dict[str, Any]] = None,
    dtcc_rates: Optional[Dict[str, Any]] = None,
    dtcc_credits: Optional[Dict[str, Any]] = None,
    sovereigns: Optional[Dict[str, Any]] = None,
    cot_inst: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Pure transformation from official feed payloads into normalized ML feature dictionary."""
    feats: Dict[str, float] = {}
    domains_ok: List[str] = []

    if ofr and ofr.get("available"):
        domains_ok.append("funding_repo")
        sp = ofr.get("spreads_bps") or {}
        for k, src_k in (
            ("ofr_sofr_effr_bps", "sofr_minus_effr"),
            ("ofr_gcf_triparty_bps", "gcf_minus_triparty"),
            ("ofr_sofr_tgcr_bps", "sofr_minus_tgcr"),
        ):
            v = _finite(sp.get(src_k))
            if v is not None:
                feats[k] = v
        fails = _finite(((ofr.get("series") or {}).get("dealer_ust_fails_bn") or {}).get("value"))
        if fails is not None:
            feats["ofr_dealer_ust_fails_bn"] = fails
        regime_map = {"NORMAL": 0.0, "WATCH": 1.0, "STRESSED": 2.0}
        feats["ofr_stress_code"] = regime_map.get(str(ofr.get("stress_regime") or "NORMAL").upper(), 0.0)

    if vol and vol.get("available"):
        domains_ok.append("vol_surface")
        ts = vol.get("term_structure") or {}
        tv = vol.get("tail_and_vol_of_vol") or {}
        qs = vol.get("quotes") or {}
        for k, raw in (
            ("cboe_vix_1m", ts.get("vix_1m")),
            ("cboe_vix_vix3m_ratio", ts.get("vix_to_vix3m_ratio")),
            ("cboe_vix3m_minus_vix", ts.get("vix3m_minus_vix")),
            ("cboe_skew", tv.get("skew")),
            ("cboe_vvix", tv.get("vvix")),
        ):
            v = _finite(raw)
            if v is not None:
                feats[k] = v
        vix_c = _finite((qs.get("VIX") or {}).get("close"))
        ovx_c = _finite((qs.get("OVX") or {}).get("close"))
        gvz_c = _finite((qs.get("GVZ") or {}).get("close"))
        if vix_c and vix_c > 0:
            if ovx_c is not None:
                feats["cboe_ovx_vix_ratio"] = round(ovx_c / vix_c, 6)
            if gvz_c is not None:
                feats["cboe_gvz_vix_ratio"] = round(gvz_c / vix_c, 6)

    if (dtcc_rates and dtcc_rates.get("available")) or (dtcc_credits and dtcc_credits.get("available")):
        domains_ok.append("otc_rates_credit")
        if dtcc_rates and dtcc_rates.get("available"):
            pc = dtcc_rates.get("par_curve_decimal") or {}
            y2 = _finite(pc.get(2.0) if 2.0 in pc else pc.get("2.0"))
            y10 = _finite(pc.get(10.0) if 10.0 in pc else pc.get("10.0"))
            if y10 is not None:
                feats["dtcc_usd_swap_10y_pct"] = round(y10 * 100.0, 4)
            if y2 is not None and y10 is not None:
                feats["dtcc_usd_swap_2s10s_bps"] = round((y10 - y2) * 10_000.0, 2)
        if dtcc_credits and dtcc_credits.get("available"):
            ig = None
            hy = None
            for b in dtcc_credits.get("benchmarks") or []:
                u = str(b.get("underlier") or "").upper()
                sp_v = _finite(b.get("median_spread_bps"))
                if sp_v is None:
                    continue
                if "CDX" in u and "IG" in u and ig is None:
                    ig = sp_v
                elif "CDX" in u and "HY" in u and hy is None:
                    hy = sp_v
            if ig is not None:
                feats["dtcc_cdx_ig_bps"] = ig
            if hy is not None:
                feats["dtcc_cdx_hy_bps"] = hy
            if ig and hy and ig > 0:
                feats["dtcc_cdx_hy_ig_ratio"] = round(hy / ig, 4)

    if sovereigns and sovereigns.get("available"):
        domains_ok.append("global_sovereigns")
        by_ccy = {str(s.get("currency") or "").upper(): _finite(s.get("yield_10y_pct")) for s in sovereigns.get("sovereigns") or []}
        us10 = by_ccy.get("USD")
        eu10 = by_ccy.get("EUR")
        jp10 = by_ccy.get("JPY")
        if us10 is not None and eu10 is not None:
            feats["g7_us_de_10y_bps"] = round((us10 - eu10) * 100.0, 2)
        if us10 is not None and jp10 is not None:
            feats["g7_us_jp_10y_bps"] = round((us10 - jp10) * 100.0, 2)
        vals = [v for v in by_ccy.values() if v is not None]
        if len(vals) >= 2:
            mean_v = sum(vals) / len(vals)
            std_v = math.sqrt(sum((x - mean_v) ** 2 for x in vals) / len(vals))
            feats["g7_10y_dispersion_bps"] = round(std_v * 100.0, 2)

    if cot_inst and isinstance(cot_inst, dict):
        contracts = cot_inst.get("contracts") or cot_inst.get("rows") or []
        if isinstance(contracts, list) and contracts:
            domains_ok.append("cot_positioning")
            buckets: Dict[str, List[float]] = {"equity": [], "rates": [], "fx": [], "commodity": []}
            for row in contracts:
                grp = str(row.get("asset_class") or row.get("group") or "").lower()
                z = _finite(row.get("z_score") or row.get("lev_z") or row.get("net_z"))
                if z is None:
                    continue
                if "equit" in grp or "index" in grp:
                    buckets["equity"].append(z)
                elif "rate" in grp or "bond" in grp or "treas" in grp:
                    buckets["rates"].append(z)
                elif "fx" in grp or "curr" in grp:
                    buckets["fx"].append(z)
                elif "comm" in grp or "ener" in grp or "metal" in grp or "agri" in grp:
                    buckets["commodity"].append(z)
            for key, bname in (
                ("cot_equity_lev_z", "equity"),
                ("cot_rates_lev_z", "rates"),
                ("cot_fx_usd_z", "fx"),
                ("cot_cmdty_mm_z", "commodity"),
            ):
                if buckets[bname]:
                    feats[key] = round(sum(buckets[bname]) / len(buckets[bname]), 4)

    return {
        "available": bool(feats),
        "domains_ok": sorted(set(domains_ok)),
        "feature_count": len(feats),
        "features": feats,
    }


def collect_and_record_snapshot(
    *,
    as_of: Optional[str] = None,
    get: Optional[Callable] = None,
    snapshot_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fetch live official institutional feeds, extract ML features, and record a point-in-time dated snapshot."""
    from api.providers import free_institutional_adapters as free_inst, official_rates_credit_feeds as feeds

    ofr = feeds.fetch_ofr_funding_and_dealer_stress(get=get)
    vol = feeds.fetch_cboe_cross_asset_vol_surface(get=get)
    dtcc_r = feeds.fetch_dtcc_rates_swap_curve(currency="USD", get=get)
    dtcc_c = feeds.fetch_dtcc_credit_cds_tape(get=get)
    sovs = feeds.fetch_global_sovereign_curves(get=get)
    try:
        cot_inst = free_inst.fetch_cftc_institutional_cot(get=get)
    except Exception:
        cot_inst = None

    extracted = extract_features_from_payloads(
        ofr=ofr, vol=vol, dtcc_rates=dtcc_r, dtcc_credits=dtcc_c, sovereigns=sovs, cot_inst=cot_inst,
    )
    day = str(as_of or date.today().isoformat())[:10]
    extracted["as_of"] = day

    if extracted["available"]:
        import os, tempfile
        path = Path(snapshot_path or SNAPSHOT_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing: Dict[str, Dict[str, float]] = {}
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}
        # Strictly append/update only for `day` (never mutating past point-in-time dates)
        if day not in existing:
            existing[day] = extracted["features"]
        else:
            merged = dict(existing[day])
            merged.update(extracted["features"])
            existing[day] = merged
        payload = json.dumps(existing, indent=2, sort_keys=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".inst_feat_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        extracted["snapshot_path"] = str(path)
    return extracted
