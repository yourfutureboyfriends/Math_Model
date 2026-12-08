/** Types, queries and pure helpers for "what moved the forecast" (api/ml/forecast_moves.py). */
import { useQuery } from '@tanstack/react-query';
import { get } from '@/components/ml/api';

export type MoveDriver = { key: string; label: string; unit: string | null; before: number; after: number; logit: number; pp: number };
export type MoveComparison = {
  from_inputs: string; to_inputs: string; requested_from: string; from_forecast_month: string; to_forecast_month: string;
  p_before: number; p_after: number; change_pp: number; drivers: MoveDriver[];
  published_before: number | null; refit_effect_pp: number | null;
};
export type TaskMoves = {
  task: string; title: string; served_model: string; probability: number; served_probability: number; reproduces_served: boolean;
  band_90: [number, number]; inputs_month: string; forecast_month: string; comparisons: Record<string, MoveComparison>; basis: string;
};
export type MovesRow = {
  task: string; title?: string; probability?: number; band_90?: [number, number]; reproduces_served?: boolean; change_pp?: number | null;
  from?: string | null; to?: string | null; top_driver?: MoveDriver | null; error?: string;
};
export type MovesSummary = { lag: number; tasks: MovesRow[] };
export const LAGS = ['1', '3', '6', '12'] as const;

export const useMovesQ = (task: string) => useQuery({ queryKey: ['ml', 'moves', task], queryFn: () => get<TaskMoves>(`/api/v1/ml/moves/${task}`), staleTime: 10 * 60_000, retry: 1 });
export const useMovesSummaryQ = (lag: string) => useQuery({ queryKey: ['ml', 'moves-summary', lag], queryFn: () => get<MovesSummary>(`/api/v1/ml/moves?lag=${lag}`), staleTime: 10 * 60_000, retry: 1 });

/** Signed percentage points, e.g. "+2.4 pp" (one decimal; "0.0 pp" for no move). */
export function ppText(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const r = Math.round(v * 10) / 10;
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toFixed(1)} pp`;  // eslint-disable-line no-restricted-syntax -- a signed pp label, not a price
}

/** Waterfall bars: invisible base + visible step per driver, from the earlier probability to the latest (in %). */
export function waterfall(c: MoveComparison, max = 6) {
  const shown = c.drivers.slice(0, max);
  const rest = c.drivers.slice(max).reduce((s, d) => s + d.pp, 0);
  const steps = [...shown.map((d) => ({ label: d.label, pp: d.pp })), ...(c.drivers.length > max ? [{ label: `${c.drivers.length - max} other inputs`, pp: rest }] : [])];
  let level = c.p_before * 100;
  const bars = steps.map((s) => { const from = level; level += s.pp; return { label: s.label, base: Math.min(from, level), size: Math.abs(s.pp), up: s.pp >= 0, pp: s.pp }; });
  return { start: c.p_before * 100, end: c.p_after * 100, bars };
}

/** One sentence for an analyst: what moved the forecast and by how much. */
export function moveSentence(c: MoveComparison, title: string): string {
  const top = c.drivers.filter((d) => Math.abs(d.pp) >= 0.05).slice(0, 2);
  const dir = c.change_pp > 0.05 ? 'rose' : c.change_pp < -0.05 ? 'fell' : 'was unchanged';
  const move = dir === 'was unchanged' ? dir : `${dir} ${ppText(Math.abs(c.change_pp)).replace('+', '')}`;
  const why = top.length ? `, mostly from ${top.map((d) => `${d.label} (${ppText(d.pp)})`).join(' and ')}` : '';
  return `${title} ${move} between inputs of ${c.from_inputs} and ${c.to_inputs}${why}.`;
}
