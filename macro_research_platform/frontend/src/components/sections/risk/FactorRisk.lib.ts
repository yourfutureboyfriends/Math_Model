// Shapes of /api/v1/risk/factor-model (api/factor_risk_model.py) and helpers for FactorRiskSection.tsx.

export interface FactorRow { factor: string; label: string; proxy: string; exposure: number; exposure_pct_nav: number | null; vol_annual: number;
  contribution: number; stress_alone: number; stress_correlated: number; stress_move: number }
export interface PositionRow { symbol: string; books: string[]; market_value: number; sector_factor: string | null; r2: number | null;
  specific_vol: number; total_vol: number; contribution: number; loadings: Record<string, number> }
export interface FactorModelResponse {
  available: boolean; reason?: string; book?: string; base_currency?: string; nav?: number | null;
  factors?: FactorRow[]; positions?: PositionRow[]; not_modelled?: { symbol: string; market_value: number; reason: string }[];
  forecast?: { daily_sd: number; annual_vol: number; annual_vol_pct_nav: number | null; var95_1d: number; var95_1d_pct_nav: number | null;
    factor_share: number | null; specific_share: number };
  bias?: { stat: number | null; days: number; reading: string };
  correlation?: { factors: string[]; matrix: number[][] };
  observations?: number; halflife_days?: number; method?: string;
}

/** Plain reading of the bias statistic. */
export function biasWords(b: number | null | undefined): string {
  if (b == null) return 'not enough history to check';
  if (b > 1.3) return 'the model has been under-forecasting risk';
  if (b < 0.7) return 'the model has been over-forecasting risk';
  return 'the forecast has been about right';
}

/** Short factor name for table headers: "sector:XLK" → "XLK", "momentum" → "Momentum". */
export function shortFactor(f: string): string {
  return f.startsWith('sector:') ? f.slice(7) : f.charAt(0).toUpperCase() + f.slice(1);
}
