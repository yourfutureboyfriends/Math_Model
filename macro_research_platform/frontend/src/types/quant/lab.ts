import type { PaperEvidence } from './trader';
/**
 * Quant evidence payloads (api/routers/quant.py): the Stock Signal Lab (api/quant/alphalab.py), signal decay
 * (api/quant/decay.py) and the "what actually works" scorecard (api/quant/proof.py).
 */

export interface ReturnStats { ann_return: number | null; ann_vol: number | null; sharpe: number | null; max_drawdown: number | null; months: number }
export interface SignalEvaluation {
  id: string;
  name: string;
  months: number;
  ic_mean: number | null;
  ic_t: number | null;
  ic_hit_rate: number | null;
  ic_last_36m: number | null;
  ic_by_year: Record<string, number>;
  ic_monthly: [string, number][];
  /** Mean IC at each horizon ("1m", "3m" …). */
  decay: Record<string, number | null>;
  quintile_returns_ann: (number | null)[];
  long_short: ReturnStats;
  top_quintile_net: ReturnStats;
  universe: ReturnStats;
  excess_vs_universe_ann: number | null;
  turnover_monthly: number | null;
}
export interface SignalIdea {
  symbol: string;
  name: string | null;
  sector: string | null;
  score: number;
  side: 'long' | 'short';
  vol: number | null;
  signals: Record<string, number | null>;
  weight: number;
  borrow_fee?: number | null;
}
/** The finished Signal Lab result (cached; `refreshing` while a rebuild runs). */
export interface AlphaLabResult {
  status?: undefined;
  universe_id: string;
  universe_label: string;
  universe_source: string;
  universes?: Record<string, string>;
  as_of: string;
  start: string;
  universe: number;
  signals: SignalEvaluation[];
  composite: SignalEvaluation;
  composites?: SignalEvaluation[];
  ideas_from: string;
  edge: { level: 'significant' | 'weak' | 'none'; text: string };
  composite_weights: Record<string, number>[];
  current_weights: Record<string, number> | null;
  curve: ({ month: string } & Record<string, number | string | null>)[];
  longs: SignalIdea[];
  shorts: SignalIdea[];
  missing_prices: number;
  seconds: number;
  method: string;
  caveats: string[];
  refreshing?: boolean;
  age_hours?: number | null;
}
/** Returned while the first build runs, or when it failed. */
export interface AlphaLabPending {
  status: 'computing' | 'failed';
  error: string | null;
  universe_id: string;
  universes?: Record<string, string>;
  started_seconds_ago?: number | null;
  note?: string;
}
/** GET /api/v1/quant/alphalab — the Stock Signal Lab. */
export type AlphaLabResponse = AlphaLabResult | AlphaLabPending;

export interface SignalHealth {
  universe: string;
  id: string;
  name: string;
  basis: string;
  status: string;
  retire: boolean;
  ic_full: number;
  ic_early: number;
  ic_recent: number;
  recent_window_years: number;
  trend_per_year: number | null;
  trend_t: number | null;
  half_life_years: number | null;
  observations: number;
}
/** GET /api/v1/quant/decay — which signals are fading. */
export interface DecayResponse { signals: SignalHealth[]; counts: Record<string, number>; rule: string; method: string }

export interface ProofRow {
  id: string;
  kind: string;
  name: string;
  family: string | null;
  universe?: string;
  cagr: number | null;
  sharpe: number | null;
  max_drawdown?: number | null;
  alpha: number | null;
  alpha_t: number | null;
  alpha_basis?: string;
  r2?: number | null;
  equity_beta?: number | null;
  capm_alpha?: number | null;
  capm_t?: number | null;
  capm_beta?: number | null;
  deflated_sharpe?: number | null;
  pbo?: number | null;
  cpcv_positive?: number | null;
  evaluated_at?: string | null;
  verdict: string;
  verdict_text: string;
  note?: string;
  /** Crisis behaviour against the benchmark (strategies with enough history). */
  crisis_return?: number;
  crisis_benchmark?: number;
  crisis_months?: number;
  downside_capture?: number | null;
  down_market_corr?: number | null;
  role?: string;
}
/** A forward (paper) record of a deployed strategy. */
export interface ForwardRecord { id: string; name: string; mandate?: string | null; since: string; days: number; return: number | null; benchmark: number | null; excess: number | null; reason?: string | null; governed_model?: number | null; evaluated_at?: string | null }
/** GET /api/v1/quant/proof — every tested strategy and signal scored on alpha, deflated Sharpe and overfitting. */
/** One paper deployment's recorded days (api/quant/proof.prospective_record). */
export interface ProspectiveRow {
  deployment_id: number; name: string; owner: string; deployed_at: string; active: boolean; version?: number | null; spec_hash?: string | null;
  engine_version?: string | null; prospective_return: number | null; corrections: number; evidence: PaperEvidence;
}
export interface ProofResponse {
  prospective?: ProspectiveRow[];
  rows: ProofRow[];
  counts: Record<string, number>;
  n_trials: number;
  headline: string;
  forward: ForwardRecord[];
  trial_count_basis: string;
  takeaways: string[];
  method: string;
  stale_note: string;
}
