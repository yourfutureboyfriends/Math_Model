/**
 * Options decision engine (api/routers/options_engine.py, api/quant/optengine/registry.py and quantlab.py):
 * research/paper configurations, paper books, their audit log and historical replays.
 */

/** GET /options-engine/meta. */
export interface OptEngineMeta {
  strategies: string[];
  defaults: unknown;
  live_execution: boolean;
  forecast_required: boolean;
  paper_approval_required: boolean;
  historical_chains_available_from_free_data: boolean;
  universe: string;
}

/** A configuration in GET /configs. */
export interface OptEngineConfigRow {
  config_id: string;
  owner: string;
  status: string;
  created_at: string;
  approved_at: string | null;
  approved_by: string | null;
  strategies: string[];
  forecast_validated: boolean;
  version: string | number | null;
}
/** GET /configs/{id}: the stored configuration document. */
export interface OptEngineConfig {
  config_id: string;
  owner: string;
  status: string;
  scope: string;
  config: { forecast?: { validation_id?: string | null } } & Record<string, unknown>;
  evidence: Record<string, unknown> | null;
}

/** A book in GET /books, summarised from its state. */
export interface OptEngineBook {
  id: string;
  owner: string;
  config_id: string;
  revision: number;
  events: number;
  mode: string;
  capital: number;
  cash: number;
  nav: number;
  peak_nav: number | null;
  positions: number;
  pending: number;
  last_asof: string | null;
  stopped: boolean;
  stop_reason: string | null;
}

/** One audit-log entry; `event` holds its type plus free-form detail. */
export interface OptEngineEvent { seq: number; asof: string; event: ({ event?: string } & Record<string, unknown>) | null }

/** POST /books/{id}/tick. */
export interface OptEngineTick { status?: string; nav?: number | null; events?: unknown[] }

/** POST /backtest: a research replay. */
export interface OptEngineReplay {
  mode: string;
  config_id: string;
  metrics: { cagr?: number | null; vol?: number | null; sharpe?: number | null; sortino?: number | null; max_drawdown?: number | null } | null;
  dates: string[];
  returns: (number | null)[];
  record: { asof: string; nav: number | null; return: number | null; status: string }[];
  events: unknown[];
  audit: { event_count: number; returned_events: number; complete: boolean; persisted: boolean; book_id?: string };
  provenance?: { underlying_universe?: number; chain_requests?: number } | null;
}
