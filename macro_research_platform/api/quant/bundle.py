"""
Research bundles and reproduction checks for stored Code Lab results (docs/QUANT_UPGRADE_AUDIT.md Q8, Q9).

A bundle is everything needed to understand — and, when the data still matches, re-run — a stored result: code,
configuration (costs, parameters), hashes (code, configuration, data components), engine and cost-schema versions,
metrics, assumptions, the data request and data references, validation and the evidence category.

The platform does NOT store data snapshots. A reproduction check therefore re-loads the same request today and
compares component hashes:
  identical_inputs  every recorded input hashes the same today — re-running the code should reproduce the result
  inputs_changed    named components differ (data revised, re-downloaded, or the source changed) — the original
                    numbers cannot be reproduced from today's data
  cannot_verify     the result has no component hashes (older results), ran on real LEAN, or the data could not be
                    loaded — nothing is promised
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional

from api.quant import capabilities, evidence, store

BUNDLE_VERSION = "quant-bundle/1"


def _config_hash(prov: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({"costs": prov.get("costs"), "params": prov.get("params"),
                                      "universe": prov.get("universe"), "first": prov.get("data_first"),
                                      "account": prov.get("account_currency"), "holdout": prov.get("holdout")},
                                     sort_keys=True, default=str).encode()).hexdigest()[:16]


def bundle(owner: str, rid: int) -> Optional[Dict[str, Any]]:
    """The exportable research bundle of one stored result (None when not found)."""
    r = store.get_result(owner, rid)
    if not r:
        return None
    res = r.get("result") or {}
    prov = res.get("provenance") or {}
    code = r.get("code") or ""
    code_sha = hashlib.sha256(code.encode()).hexdigest()[:16] if code else None
    assumptions = {k: prov.get(k) for k in ("adjustment", "universe_selection", "cash_rate", "fx", "venue_taxes",
                                             "membership", "dropped_no_data", "bad_bars_removed", "unit_flip_bars_removed",
                                             "minor_unit_bars_rescaled", "option_expansion", "record_type", "holdout",
                                             "rf_known", "stale_symbols") if prov.get(k) is not None}
    return {"bundle_version": BUNDLE_VERSION, "result_id": r["id"], "label": r["label"], "stored_at": r["ts"],
            "content_hash": r.get("content_hash"),
            "evidence": evidence.describe(evidence.of_backtest(prov)),
            "engine": capabilities.engine_of(res), "engine_version": prov.get("engine_version"),
            "cost_schema_version": prov.get("cost_schema_version"),
            "code": code, "code_hash": {"recorded": prov.get("code_hash"), "of_stored_code": code_sha,
                                        "matches": bool(code_sha and prov.get("code_hash") == code_sha)},
            "configuration": {"costs": prov.get("costs"), "params": prov.get("params"),
                              "optimisation": (res.get("optimisation") or {}).get("chosen") if isinstance(res.get("optimisation"), dict) else None,
                              "hash": _config_hash(prov)},
            "data": {"request": prov.get("data_request"), "universe": prov.get("universe"),
                     "first": prov.get("data_first"), "last": prov.get("data_last"), "observations": len(res.get("dates") or []),
                     "account_currency": prov.get("account_currency"), "data_hash_legacy_close_only": prov.get("data_hash"),
                     "inputs": prov.get("data_inputs"),
                     "snapshot_stored": False,
                     "note": "Data references only: the platform does not store data snapshots or redistribute vendor data."},
            "metrics": res.get("metrics"), "costs": res.get("costs"), "validation": res.get("validation"),
            "capabilities": capabilities.for_result(res),
            "reproduction": "Re-run the code with the same configuration; use the reproduction check first — it states "
                            "whether today's data still hashes identically. Without a matching data snapshot the result "
                            "cannot be reproduced exactly."}


def reproduce_check(owner: str, rid: int, loader=None) -> Optional[Dict[str, Any]]:
    """Compare a stored result's input hashes with a fresh load of the same data request (no code is run).
    `loader(request) -> Data` is injectable for tests; default: codeserver.load_data."""
    r = store.get_result(owner, rid)
    if not r:
        return None
    res = r.get("result") or {}
    prov = res.get("provenance") or {}
    code = r.get("code") or ""
    code_ok = bool(code) and hashlib.sha256(code.encode()).hexdigest()[:16] == prov.get("code_hash")
    base = {"result_id": rid, "code_identical": code_ok, "engine_version": prov.get("engine_version"),
            "snapshot_stored": False}
    if capabilities.engine_of(res)["id"] == "lean":
        return {**base, "status": "cannot_verify", "reason": "Real-LEAN runs read LEAN-format data files built for the run; "
                                                            "their inputs are not hashed component by component."}
    old = prov.get("data_inputs")
    req = prov.get("data_request")
    if not old or not req:
        return {**base, "status": "cannot_verify", "reason": "This result has no component input hashes (it predates them, or came "
                                                            "from a path that does not record them), so unchanged inputs cannot "
                                                            "be confirmed."}
    try:
        if loader is None:
            from api.quant import codeserver
            fresh = codeserver.load_data(req["universe"], req["start"], req.get("end"), account=req.get("account") or "USD",
                                         options=req.get("options"), fundamentals=req.get("fundamentals"),
                                         allow_missing=True, limit=codeserver.codelab.LARGE_UNIVERSE_LIMIT)
        else:
            fresh = loader(req)
        new = dict(fresh.provenance.get("data_inputs") or {})
    except Exception as e:                                    # noqa: BLE001 — reported, never promised
        return {**base, "status": "cannot_verify", "reason": f"The data could not be re-loaded ({str(e)[:200]})."}
    keys = sorted(k for k in old if k not in ("scheme",) and not k.startswith("custom_") and k != "membership")
    changed = [k for k in keys if new.get(k) != old.get(k)]
    unchecked = sorted(k for k in old if k.startswith("custom_") or k == "membership")
    out = {**base, "scheme": old.get("scheme"), "compared": keys, "changed": changed, "not_rechecked": unchecked}
    if changed:
        out.update(status="inputs_changed",
                   reason="Today's data differs in: " + ", ".join(changed) + ". The data was revised, re-downloaded or the "
                          "source changed; re-running now would not reproduce the stored numbers.")
    else:
        out.update(status="identical_inputs",
                   reason="Every compared input hashes the same today" + (" (not re-checked: " + ", ".join(unchecked) + ")" if unchecked else "")
                          + ("; the stored code matches its recorded hash." if code_ok else "; the stored code copy does NOT match the recorded code hash."))
    return out
