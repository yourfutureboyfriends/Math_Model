/** Types, query and pure helpers for the global volatility shadow forecast (api/ml/global_vol.py). */
import { useQuery } from '@tanstack/react-query';
import { get } from '@/components/ml/api';

export type GvForecast = { probability: number; challenger: number; persistence?: number; base_rate: number; inputs_through?: string };
export type GvMarketRecord = {
  index: string; period: [string, string] | null; months: number; positives: number; skill: number; skill_since_2013: number;
  challenger_skill: number; persistence_skill: number; persistence_auc: number | null; in_mcs: string[];
  dm_p_vs_persistence: number | null; auc: number | null; value_peak: number | null; dm_p_vs_base: number | null;
  episodes: { episodes: number; caught: number; false_positive_rate: number };
};
export type GvReview = {
  state: string; reason: string; settled_months: number; issued_months: number; scored_forecasts: number;
  needed_months?: number; prospective_skill?: number | null; challenger_skill?: number | null; gain_vs_persistence?: number;
  lower_bound?: number; mean_gain?: number; policy: { id: string; rule: string; settled_months: number; min_markets: number };
};
export type GlobalVolResponse = {
  version: string; question: string; markets: Record<string, { symbol: string; index: string }>; features: string[];
  latest_issue: { identity: string; recorded_at: string; month: string; forecasts: Record<string, GvForecast>; abstained: string[] } | null;
  issues: number; preview: { month: string; forecasts: Record<string, GvForecast>; note: string } | null;
  backtest: { markets: Record<string, GvMarketRecord>; mean_skill: number | null; mean_skill_since_2013: number | null;
    mean_persistence_skill: number | null; beats_persistence: number; positive_markets: number; first_year: number } | null;
  backtest_computed_at: string | null; computing: boolean; next_issue_window: string;
  prospective: Record<string, { scored: number; skill: number | null }>; review: GvReview;
  last_cycle: { identity: string; status: string } | null; shadow: string;
};

export const useGlobalVolQ = () => useQuery({
  queryKey: ['ml', 'global-vol'], queryFn: () => get<GlobalVolResponse>('/api/v1/ml/global-vol'),
  // while the first walk-forward is computing in the background, check back briskly
  refetchInterval: (q) => (q.state.data?.computing && !q.state.data?.backtest ? 8_000 : 5 * 60_000),
});

export type GvRow = { market: string; index: string; current: GvForecast | null; issued: boolean; rec: GvMarketRecord | null;
  prospective: { scored: number; skill: number | null } | null };

/** One row per market: the issued forecast when this month has one, else the preview. */
export function gvRows(d: GlobalVolResponse): GvRow[] {
  const issued = d.latest_issue?.forecasts ?? {};
  const preview = d.preview?.forecasts ?? {};
  return Object.entries(d.markets).map(([market, m]) => ({
    market, index: m.index, current: issued[market] ?? preview[market] ?? null, issued: !!issued[market],
    rec: d.backtest?.markets[market] ?? null, prospective: d.prospective[market] ?? null,
  }));
}

/** How far this month's probability sits from the market's base rate, in words. */
export function riskLevel(f: GvForecast | null): 'elevated' | 'above normal' | 'normal' | 'calm' | '—' {
  if (!f) return '—';
  const ratio = f.probability / Math.max(f.base_rate, 1e-6);
  return ratio >= 2 ? 'elevated' : ratio >= 1.3 ? 'above normal' : ratio >= 0.7 ? 'normal' : 'calm';
}
