// Shapes of the order-management endpoints (api/oms, api/routers/oms.py, the order routes in api/routers/fund.py).
// Only fields the trading workstation reads; optional / nullable where the server can omit them.

export type OmsState = 'draft' | 'validated' | 'submitting' | 'submission_unknown' | 'acknowledged' | 'partially_filled' | 'cancel_pending'
  | 'filled' | 'cancelled' | 'rejected' | 'expired';

export interface OmsOrder {
  id: number; client_order_id: string; idea_id: number | null; attempt: number; execution_mode: string; adapter: string; account: string | null;
  book: string; symbol: string; side: 'BUY' | 'SELL'; quantity: number; order_type: string; limit_price: number | null; stop_price: number | null;
  tif: string; role: string; protection: string | null; parent_id: number | null; state: OmsState; broker_status: string | null;
  broker_order_id: string | null; filled_qty: number; avg_fill_price: number | null; fees: number; reason: string | null;
  remaining_qty: number; terminal: boolean;
}

export interface OrderRow {
  id: number; symbol: string; side: 'BUY' | 'SELL'; quantity: number; book: string; state: string; created_by?: string | null;
  approved_by?: string | null; order_type: string; limit_price: number | null; stop_price: number | null; tif: string;
  take_profit: number | null; stop_loss: number | null; state_history?: { state: string; at: string; by: string; note?: string | null }[];
  oms: OmsOrder | null;
}

export interface OmsEvent { id: number; ts: string; kind: string; from_state: string | null; to_state: string | null; detail?: { reason?: string } | null }
export interface OmsExecution {
  exec_ts?: string | null; currency?: string | null; corrects_exec_id?: string | null; reference_price?: number | null;
  id: number; order_id: number; exec_id: string; kind: string; quantity: number; price: number; fees: number | null; taxes: number | null;
  fee_source: string; trade_id: number | null; received_at: string; symbol?: string; side?: string; book?: string; execution_mode?: string;
}

export interface ModeCapabilities {
  adapter?: string; order_types?: string[]; time_in_force?: string[]; bracket?: string | null; bracket_reason?: string; notes?: string[];
}
export interface ModeRow {
  mode: string; adapter?: string; available?: boolean | null; reason?: string; capabilities?: ModeCapabilities;
  verification?: { account?: string; buying_power?: string | number; buying_power_source?: string } | null;
}
export interface OmsStatus { configured_mode?: string; live_execution?: string; modes?: Record<string, ModeRow>; counts?: Record<string, number>; error?: string }
export interface GovernanceOverview { halt?: { kind: string; reason: string } | null }

export interface Quote {
  last: number | null; bid: number | null; ask: number | null; spread_bps: number | null; status: string; age_seconds: number | null;
  session: string | null; source: string | null; entitlement?: string;
}
export interface InstrumentInfo {
  instrument: { asset_class: string; currency: string | null; quote_unit: string | null; multiplier: number; quantity_increment: number | null;
    tick_size: number | null; identity_basis: string };
  quote: Quote; execution_support: Record<string, string>; mode: string; error?: string; rules?: IncrementRules;
}
export interface IncrementRules {
  available: boolean; reason?: string; source?: string; quantity_increment?: number | null; min_quantity?: number | null;
  tick_rule?: string | null; price_increment?: number | null; tick_at_last?: number | null; tradable?: boolean; notes?: string[];
}

export interface PretradeCheck { decision: string; reasons?: string[] }

export interface PositionRow {
  id: number; symbol: string; book: string; quantity: number; avg_cost: number; current_price: number | null; market_value: number | null;
  unrealized_pnl: number | null; price_available?: boolean; cost_basis_known?: boolean;
  broker_contract_id?: string | null; broker_account?: string | null; contract_exchange?: string | null; contract_currency?: string | null; price_unit?: string | null;
}
export interface BlotterSummary { nav?: number; cash?: number; realized_pnl?: number; commissions?: number; totals?: { unconverted_rows?: number } }

export interface ReplayOrder { id: number; side: string; quantity: number; type: string; limit: number | null; stop: number | null; state: string;
  role: string; fill_price: number | null; filled_at: number | null; ambiguous: boolean; note: string }
export interface ReplayFill { order: number; role: string; side: string; quantity: number; price: number; bar: string; fee: number; ambiguous: boolean }
export interface ReplayBar { t: string; o: number; h: number; l: number; c: number; v: number }
export interface ReplaySession {
  id: number; symbol?: string; adjusted?: boolean; bars_hash?: string; total_bars: number; visible_bars: ReplayBar[];
  state: { cursor: number; bar: ReplayBar; cash: number; position: number; avg_cost: number; realized: number; unrealized: number; fees: number;
    equity: number; orders: ReplayOrder[]; fills: ReplayFill[]; done: boolean; policy: string };
}
