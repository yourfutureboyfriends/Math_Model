/**
 * Quant Trader payloads (api/quant/trader.py): deployed algos with their locked daily record, and live intraday marking
 * (GET /quant/trader/live).
 */

/** A deployed algo as summarised for its book (trader.py deployment view). */
/** A deployment's recorded paper days as evidence (api/quant/evidence.paper; `error` when it could not be built). */
export interface PaperEvidence {
  category?: string; error?: string; limitations?: string[];
  observations?: number; prospective_observations: number; retrospective_observations: number; late_results: number;
  legacy_unbound: number; missing_sessions: number; missing_dates?: string[]; first?: string | null; last?: string | null;
  elapsed_days?: number | null; days_since_last_record?: number | null; max_lag_days?: number; corrections: number;
  /** Decision ledger (api/quant/proof.py, paper_ledger.py): sessions, recorded decisions and how they were executed. */
  ledger_sessions?: number; decisions_recorded?: number; executed_decisions?: number; ineligible_decisions?: number;
  sessions_without_decision?: number; missed_windows?: number; capture_enabled?: boolean; capture_paused?: boolean;
  last_session?: string | null; simulation_record?: unknown;
  /** Scheduled decision capture for this deployment (api/quant/trader.py); `error` when its state could not be read. */
  capture?: { enabled?: boolean; paused?: boolean; convention?: string; calendar_group?: string; unsupported_reason?: string | null;
    missed?: number; last_success?: string | null; last_failure?: string | null; error?: string } | null;
  ledger_stored_sessions?: number;
}
export interface TraderDeployment {
  id: number;
  /** Paper-record binding (api/quant/trader._one). */
  evidence?: PaperEvidence | null;
  version?: number | null;
  spec_hash?: string | null;
  supersedes?: number | null;
  name: string;
  strategy_id?: number | null;
  owner?: string;
  deployed_at: string;
  capital: number;
  nav?: number;
  currency?: string;
  capital_usd?: number;
  nav_usd?: number;
  live_days: number;
  live_return: number;
  /** The frozen live record: days locked, whether today's is provisional, days revised. */
  record?: { frozen_days: number; provisional: boolean; revised_days: number };
  live_max_drawdown?: number | null;
  live_sharpe?: number | null;
  /** Bootstrap range of the cumulative return the backtest implies over the live days (p5 … p95). */
  expected_range?: Partial<Record<'p5' | 'p25' | 'p50' | 'p75' | 'p95', number>>;
  status: string;
  backtest?: { cagr?: number | null; sharpe?: number | null; error?: string; pending?: boolean } | null;
  rebalance?: string;
  universe?: unknown;
  book?: string;
  /** The largest holdings; the rest are summarised in positions_other. */
  positions: { symbol: string; weight: number; usd: number; signal?: number | null }[];
  positions_count?: number;
  positions_other?: { count: number; weight: number } | null;
  curve?: { date: string; nav: number }[];
}

/** GET /api/v1/quant/trader?book=…: a trader book's deployments, combined curve and exposure. */
export interface TraderBook {
  book: string;
  deployments: TraderDeployment[];
  /** Deployments whose backtest is still being prepared. */
  pending?: { id: number; name: string }[];
  errors: { name: string; error: string }[];
  capital: number;
  nav: number;
  return: number | null;
  curve: { date: string; nav: number }[];
  exposure: { symbol: string; usd: number; weight: number | null; sector: string }[];
  exposure_other?: { count: number; usd: number; weight: number | null } | null;
  positions_total: number;
  by_sector?: { sector: string; usd: number; weight: number | null }[];
  gross_exposure: number | null;
  as_of: string;
  refreshing?: boolean;
}

export interface LiveAlgo {
  id: number;
  name: string;
  book: string;
  /** Today's provisional return. */
  today: number;
  coverage: number;
  names_priced: number;
  first_live_session: boolean;
  path: { t: string; r: number }[];
}
/** GET /quant/trader/live: `pending` (with empty lists) while the first pricing runs. */
export interface TraderLive {
  book: string;
  pending?: boolean;
  as_of?: string;
  algos: LiveAlgo[];
  book_path: { t: string; r: number }[];
  note?: string;
}

/** GET /api/v1/macro-trader: the paper macro trader following the macro model (api/macro_trader.py). */
export interface MacroTraderSettings { enabled: boolean; capital: number; portfolio: string; drift_threshold: number; cost_bps: number; cash_yield?: string; cash_spread?: number }
export interface MacroTraderStatus {
  settings: MacroTraderSettings;
  nav: number;
  cash: number;
  capital: number;
  return: number | null;
  started: string | null;
  last_rebalance: string | null;
  positions: { symbol: string; shares: number; price: number | null; value: number; weight: number; target: number | null }[];
  model?: { regime?: string; as_of?: string; cash?: number; expected_vol?: number | null; expected_excess_return?: number | null; error?: string | null } | null;
  nav_history: { date: string; nav: number }[];
  /** Performance of the live record (absent until it has history). */
  performance?: Record<string, number | null> | null;
  orders: { id: number; symbol: string; shares: number; placed_on: string; status: string; fill_date: string | null; fill_price: number | null; cost?: number | null; reason: string }[];
  log: { id: number; ts: string; level: string; message: string }[];
}
