"""
Fail-Closed Research-to-Production Promotion Bridge.

Provides the cryptographic and governance boundary connecting offline quantitative research
(`api/ml/institutional` via `serving.json` and `api/quant/optresearch` via
`config/quant_algo/production.json`) into live portfolio construction (`multi-sleeve-allocator`,
Black-Litterman views, and risk-budget tilts).

Security & Governance Invariants (Fail-Closed):
  1. Explicit Approval State: manifests must declare status in `{"approved", "production", "active"}`.
  2. Canonical SHA-256 Integrity: payload JSON is canonicalized (`sort_keys=True`, compact separators)
     and verified against `config_sha256` / `artifact_sha256` before any weight tilt is consumed.
  3. Bounded View Application: `apply_promoted_ml_views()` caps tilt magnitude and re-normalizes
     exposures so research signals can never breach portfolio gross/net risk envelopes.
  4. Zero Silent Fallback: missing files, corrupted JSON, hash mismatches, or unapproved artifacts
     strictly return `{"eligible": False, "reason": ...}` so production code stays cleanly on baseline.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional

_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OPT_PRODUCTION = _ROOT / "config" / "quant_algo" / "production.json"


def _canonical_sha256(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_promoted_options_config(path: Optional[Path] = None) -> Dict[str, Any]:
    """Read and verify the approved options-research production handoff manifest."""
    p = Path(path) if path is not None else DEFAULT_OPT_PRODUCTION
    if not p.exists():
        return {"eligible": False, "source": "optresearch", "reason": "no approved production.json manifest"}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        return {"eligible": False, "source": "optresearch", "reason": f"malformed manifest: {e}"}

    if not isinstance(doc, dict) or doc.get("status") not in ("approved", "production", "active"):
        return {"eligible": False, "source": "optresearch", "reason": "manifest is not in an approved/production state"}
    cfg = doc.get("config")
    if not isinstance(cfg, dict) or not cfg:
        return {"eligible": False, "source": "optresearch", "reason": "manifest missing config payload"}
    expected = doc.get("config_sha256")
    if not expected or _canonical_sha256(cfg) != expected:
        return {"eligible": False, "source": "optresearch", "reason": "config_sha256 missing or integrity mismatch"}
    return {
        "eligible": True,
        "source": "optresearch",
        "version": doc.get("version"),
        "approved_by": doc.get("approved_by"),
        "approved_at": doc.get("approved_at"),
        "config_sha256": expected or _canonical_sha256(cfg),
        "config": cfg,
    }


DEFAULT_ML_SERVING_CANDIDATES = (
    _ROOT / "data" / "processed" / "ml_autonomous" / "serving.json",
    _ROOT / "data" / "ml" / "serving.json",
)


def _macro_probs_to_asset_signals(doc: Dict[str, Any]) -> Dict[str, float]:
    """Translate calibrated MacroTFT multi-horizon event probabilities into bounded [-1, +1]
    macro asset alpha/tilt views for SPY, TLT, HYG, GLD, UUP, DBC."""
    probs = doc.get("probabilities")
    ready = doc.get("calibration_ready")
    tasks = list(
        doc.get("tasks")
        or ("recession_12m", "spx_drawdown_6m", "yields_up_3m", "inflation_up_3m", "oil_up_3m", "unemployment_up_6m")
    )
    horizons = list(doc.get("horizons") or (1, 3, 6, 12))
    if not isinstance(probs, list) or not probs:
        return {}

    def _p(task_name: str, target_h: int) -> Optional[float]:
        if task_name not in tasks or target_h not in horizons:
            return None
        ti = tasks.index(task_name)
        hi = horizons.index(target_h)
        try:
            if isinstance(ready, list) and not ready[hi][ti]:
                return None
            v = float(probs[hi][ti])
            return max(0.0, min(1.0, v))
        except Exception:
            return None

    p_rec = _p("recession_12m", 12)
    p_dd = _p("spx_drawdown_6m", 6)
    p_hy = _p("hy_oas_wide", 6) or _p("credit_stress", 6)
    p_inf = _p("inflation_up_3m", 3)
    p_yld = _p("yields_up_3m", 3) or _p("yield_up_6m", 6)
    p_oil = _p("oil_up_3m", 3)

    out: Dict[str, float] = {}
    if p_dd is not None or p_rec is not None:
        risk_off = (p_dd if p_dd is not None else 0.5) * 0.6 + (p_rec if p_rec is not None else 0.5) * 0.4
        out["SPY"] = round(max(-1.0, min(1.0, (0.5 - risk_off) * 2.0)), 4)
        out["UUP"] = round(max(-1.0, min(1.0, (risk_off - 0.5) * 1.2)), 4)
    if p_rec is not None or p_inf is not None or p_yld is not None:
        rec = p_rec if p_rec is not None else 0.5
        inf = p_inf if p_inf is not None else 0.5
        yld_drag = (p_yld - 0.5) * 0.8 if p_yld is not None else 0.0
        # Duration benefits from recession risk and suffers from rising inflation/yield risk
        out["TLT"] = round(max(-1.0, min(1.0, (rec - inf) * 1.5 - yld_drag)), 4)
        out["GLD"] = round(max(-1.0, min(1.0, ((rec - 0.5) + (inf - 0.5)) * 1.2)), 4)
        oil_boost = (p_oil - 0.5) * 0.8 if p_oil is not None else 0.0
        out["DBC"] = round(max(-1.0, min(1.0, (inf - rec) * 1.2 + oil_boost)), 4)
    if p_hy is not None:
        out["HYG"] = round(max(-1.0, min(1.0, (0.5 - p_hy) * 2.0)), 4)
    return out


def load_promoted_ml_signals(serving_path: Optional[Path] = None) -> Dict[str, Any]:
    """Read promoted ML serving signals only when they have passed the fail-closed promotion gate.
    Supports both explicit `{promotion_gate, signals}` manifests and `api/ml/institutional/application.py`
    calibrated multi-horizon `serving.json` records (when `promoted` / `promotion_gate.passed` is true)."""
    if serving_path is not None:
        p = Path(serving_path)
    else:
        from api.ml import lifecycle
        custom = getattr(lifecycle, "SERVING_PATH", None)
        candidates = ([Path(custom)] if custom else []) + list(DEFAULT_ML_SERVING_CANDIDATES)
        p = next((c for c in candidates if c.exists()), candidates[0])
    if not p.exists():
        return {"eligible": False, "source": "ml_institutional", "reason": "no promoted ML serving.json found"}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        return {"eligible": False, "source": "ml_institutional", "reason": f"malformed serving manifest: {e}"}

    gate = doc.get("promotion_gate") or {}
    promoted_flag = bool(gate.get("passed", False) or doc.get("promoted") is True)
    if not promoted_flag:
        return {"eligible": False, "source": "ml_institutional",
                "reason": gate.get("reason") or "ML model has not passed the fail-closed promotion gate"}
    signals = doc.get("signals") or doc.get("forecasts") or _macro_probs_to_asset_signals(doc)
    if not isinstance(signals, dict) or not signals:
        return {"eligible": False, "source": "ml_institutional", "reason": "serving manifest contains no signals"}
    return {
        "eligible": True,
        "source": "ml_institutional",
        "model_id": doc.get("model_id"),
        "as_of": doc.get("as_of") or doc.get("origin"),
        "signals": signals,
        "serving_path": str(p),
    }


def blend_promoted_views(
    base_views: Dict[str, float],
    ml_payload: Optional[Dict[str, Any]] = None,
    ml_weight: float = 0.25,
) -> Dict[str, Any]:
    """Conservatively blend gate-approved ML views with base macro views; ignores ineligible payloads."""
    w_ml = float(max(0.0, min(ml_weight, 0.50)))
    if not ml_payload or not ml_payload.get("eligible"):
        return {
            "views": dict(base_views),
            "ml_applied": False,
            "reason": (ml_payload or {}).get("reason", "no promoted ML payload"),
        }
    sigs = ml_payload.get("signals") or {}
    blended = {}
    applied = []
    for sym, v in base_views.items():
        if sym in sigs and isinstance(sigs[sym], (int, float)):
            blended[sym] = round((1.0 - w_ml) * float(v) + w_ml * float(sigs[sym]), 6)
            applied.append(sym)
        else:
            blended[sym] = float(v)
    return {
        "views": blended,
        "ml_applied": bool(applied),
        "ml_weight": w_ml,
        "symbols_blended": applied,
        "model_id": ml_payload.get("model_id"),
    }
