/**
 * Relative value and market making: pairs (api/quant/pairs.py, GET /quant/pairs/scan and /backtest) and the
 * Avellaneda–Stoikov market-making simulation (api/quant/mm.py, GET /quant/mm).
 */

export interface PairRow {
  a: string;
  b: string;
  corr: number;
  hedge_ratio: number;
  adf: number;
  p_value: number;
  half_life_days: number | null;
  z_now: number | null;
  spread_vol?: number;
  significant_after_bonferroni: boolean;
  tradeable: boolean;
}
export interface PairScanResponse {
  symbols: string[];
  missing: string[];
  window: { start: string; end: string; days: number };
  pairs_tested: number;
  min_corr: number;
  passed_5pct: number;
  expected_by_chance: number;
  bonferroni_p: number;
  pairs: PairRow[];
  note: string;
}

export interface PairTrade { side: string; entry_date: string; entry_z: number | null; hedge_ratio: number; exit_date: string; exit_z: number | null; reason: string; days: number; return: number | null }
export interface PairBacktestResponse {
  a: string;
  b: string;
  params: { lookback: number; entry: number; exit: number; stop: number; max_hold: number; bps: number };
  period: { start: string; end: string; years: number };
  metrics: {
    cagr: number | null; vol: number | null; sharpe: number | null; sharpe_gross: number | null; max_drawdown: number | null;
    time_in_market?: number | null; trades: number; win_rate: number | null; avg_days: number | null; stop_losses: number;
  };
  curve: { date: string; equity: number; z: number | null; pos: number }[];
  z_now: number | null;
  hedge_ratio_now: number | null;
  position_now: string;
  trades: PairTrade[];
  notes: string[];
}

export interface MmRun {
  total_pnl: number; spread_capture: number; rebates: number; flatten_cost: number; inventory_pnl: number;
  fills: number; round_trips: number; avg_edge_bps: number | null; markout_bps: number | null;
  max_abs_inventory: number; avg_abs_inventory: number | null; win_days: number; days: number;
  daily_sharpe_ann?: number | null; worst_day: number;
  by_day?: { date: string; pnl: number }[];
}
export interface MmResponse {
  symbol: string;
  interval: string;
  bars: number;
  period: { start: string; end: string; days: number };
  params: Record<string, number>;
  market: { median_price: number; realized_vol_ann: number | null; daily_price_sd?: number; skew_per_lot_open_bps: number | null };
  runs: { avellaneda_stoikov: MmRun; symmetric: MmRun };
  path: { t: string; price: number; eq_as: number; eq_sym: number; inv_as: number; inv_sym: number }[];
  caveats: string[];
}
