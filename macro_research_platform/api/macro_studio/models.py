"""
Data models and schemas for Macro Discretionary Studio.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


AssetClass = Literal["EQUITY", "RATES", "COMMODITIES", "CRYPTO", "CASH"]
ThesisStatus = Literal["ACTIVE", "INVALIDATED", "EXPIRED", "ARCHIVED"]
ComparisonOperator = Literal[">", "<", ">=", "<="]


class MacroThesis(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    fund_id: str = "main"
    created_at: str
    author: str
    target_asset_class: AssetClass
    thesis_summary: str
    catalyst_event: str
    invalidation_metric: str
    invalidation_operator: ComparisonOperator
    invalidation_threshold: float
    time_horizon_days: int = 30
    suggested_tilt_pct: float = Field(..., ge=-15.0, le=15.0)
    status: ThesisStatus = "ACTIVE"
    invalidation_reason: Optional[str] = None


class MacroThesisCreate(BaseModel):
    target_asset_class: AssetClass
    thesis_summary: str
    catalyst_event: str
    invalidation_metric: str
    invalidation_operator: ComparisonOperator = ">"
    invalidation_threshold: float
    time_horizon_days: int = Field(30, ge=1, le=365)
    suggested_tilt_pct: float = Field(..., ge=-15.0, le=15.0)


class TiltAllocation(BaseModel):
    asset_class: AssetClass
    baseline_weight_pct: float
    discretionary_tilt_pct: float
    final_target_weight_pct: float
    rationale: str
    proxy_ticker: str


class GeneratedTradeIdea(BaseModel):
    symbol: str
    action: Literal["BUY", "SELL"]
    asset_class: AssetClass
    current_weight_pct: float
    target_weight_pct: float
    weight_delta_pct: float
    suggested_shares: float
    estimated_price: float
    notional_value: float
    thesis: str
    order_type: str = "LIMIT"


class MacroStudioReport(BaseModel):
    regime: str
    regime_description: str
    growth_score: Optional[float] = None
    inflation_score: Optional[float] = None
    fund_nav: float
    theses: List[MacroThesis]
    allocations: List[TiltAllocation]
    proposed_trades: List[GeneratedTradeIdea]
    governance_passed: bool
    governance_notes: List[str]
