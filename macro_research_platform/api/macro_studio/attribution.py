"""Fund-wide attribution requires reconciled account history."""
from __future__ import annotations

from typing import Any, Dict
from api.macro_studio.engine import list_theses


def calculate_alpha_attribution(fund_id: str = "main") -> Dict[str, Any]:
    """Calculate the performance breakdown between systematic baseline and discretionary tilts."""
    theses = list_theses(fund_id, include_archived=True)
    total_theses = len(theses)
    active_theses = len([t for t in theses if t.status == "ACTIVE"])
    invalidated_theses = len([t for t in theses if t.status == "INVALIDATED"])
    archived_theses = len([t for t in theses if t.status == "ARCHIVED"])

    return {
        "fund_id": fund_id,
        "performance_status": "insufficient_history",
        "total_theses": total_theses,
        "active_theses": active_theses,
        "invalidated_theses": invalidated_theses,
        "archived_theses": archived_theses,
        "thesis_invalidation_rate_pct": round((invalidated_theses / total_theses) * 100, 1) if total_theses else None,
        "discretionary_hit_rate_pct": None,
        "systematic_baseline_return_bps": None,
        "discretionary_alpha_bps": None,
        "execution_drag_bps": None,
        "total_net_return_bps": None,
        "sharpe_baseline": None,
        "sharpe_tilted": None,
        "monthly_attribution_series": [],
    }
