/** Types, queries and pure helpers for the forecast-diagnostics panels (api/ml/forecast_diagnostics.py). */
import { useQuery } from '@tanstack/react-query';
import { get } from '@/components/ml/api';

export type DmTest = { stat: number | null; p: number | null; mean_gain: number | null; n: number };
export type Fluctuation = {
  window: number; critical: number; max: number; min: number; latest: number;
  significantly_better_windows: number; significantly_worse_windows: number;
  first_better_end: string | null; last_better_end: string | null;
  series: { end: string; stat: number }[];
};
export type Murphy = {
  brier: number; reliability: number; resolution: number; uncertainty: number; within_bin: number;
  curve: { bin: number; forecast: number; observed: number; count: number; band?: [number, number]; outside?: boolean }[];
  bins_outside_band?: number;
};
export type DiagModel = {
  name: string; brier: number; skill: number | null; auc: number | null; murphy: Murphy;
  mcs_p: number | null; in_mcs: boolean; mcs_p_recent: number | null; in_mcs_recent: boolean | null;
  dm_vs_champion?: DmTest; fluctuation_vs_champion?: Fluctuation | null; value?: DecisionValue;
  conditional_vs_champion?: Conditional | null; episodes?: Episodes;
};
export type Conditional = {
  stat: number; p: number; reading: string; helps_in: string[]; slope: number; edge_grows_with_risk: boolean;
  by_risk: { risk: string; months: number; mean_gain: number | null }[]; state: string;
};
export type Episodes = {
  threshold: number; episodes: number; caught: number; median_delay: number | null; false_alarm_runs: number;
  hit_rate: number; precision: number | null; false_positive_rate: number;
  runs: { start: string; end: string; months: number; caught: boolean; first_warning: string | null; delay: number | null; flagged_share: number }[];
};
export type DecisionValue = {
  curve: { alpha: number; value: number | null }[]; peak: number | null; peak_alpha: number | null;
  useful_from: number | null; useful_to: number | null; useful_share: number;
};
export type Mcs = { members: string[]; p_values: Record<string, number>; eliminated_in_order: string[]; alpha: number; block_months: number; draws: number; months: number };
export type TaskDiagnostics = {
  task: string; title: string; question?: string; months: number; period: [string, string] | null; positives: number;
  horizon: number; base_rate_brier: number; base: string; models: Record<string, DiagModel>; ranked: string[];
  mcs: { full: Mcs; recent: Mcs | null; recent_from: string }; significant_vs_base: string[]; basis: string;
};
export type DiagnosticsSummaryRow = {
  task: string; title?: string; months?: number; horizon?: number; best?: string | null; best_name?: string | null;
  best_skill?: number | null; mcs?: string[]; mcs_recent?: string[] | null; champion_in_mcs?: boolean | null;
  significant_vs_champion?: string[]; significant_names?: string[]; mcs_names?: string[]; deep_in_mcs?: boolean | null; error?: string;
  best_value_peak?: number | null; best_useful_range?: [number, number] | null;
  state_dependent_vs_champion?: string[];
  best_episodes?: { episodes: number; caught: number; median_delay: number | null; false_alarm_runs: number } | null;
};
export type DiagnosticsSummary = { tasks: DiagnosticsSummaryRow[]; alpha: number; recent_from: string; method: string };

/** One-line reading of a task's confidence set: can the data separate the models at all? */
export function mcsVerdict(full: string[], total: number): 'indistinguishable' | 'narrowed' | 'decisive' {
  if (total <= 1 || full.length >= total) return 'indistinguishable';
  return full.length <= Math.max(1, Math.floor(total / 4)) ? 'decisive' : 'narrowed';
}

export const VERDICT_TEXT: Record<ReturnType<typeof mcsVerdict>, string> = {
  indistinguishable: 'The record cannot tell these models apart — skill gaps on the leaderboard are within noise.',
  narrowed: 'Some models are statistically worse; the rest are tied with the best.',
  decisive: 'Only a few models remain tied for best; the others are reliably worse.',
};

/** Where the model's loss comes from: calibration (reliability) or discrimination (resolution). */
export function weakness(m: Murphy): 'calibration' | 'discrimination' | 'balanced' {
  if (m.resolution <= 0) return 'discrimination';
  const ratio = m.reliability / m.resolution;
  return ratio > 0.5 ? 'calibration' : ratio < 0.15 ? 'balanced' : 'discrimination';
}

/** Fluctuation reading against the champion. */
export function edgeText(f: Fluctuation | null | undefined): string {
  if (!f) return '—';
  if (f.significantly_better_windows === 0 && f.significantly_worse_windows === 0) return 'no significant window';
  const parts: string[] = [];
  if (f.significantly_better_windows) parts.push(`better ${f.first_better_end === f.last_better_end ? `to ${f.last_better_end}` : `${f.first_better_end}–${f.last_better_end}`}`);
  if (f.significantly_worse_windows) parts.push(`worse in ${f.significantly_worse_windows} windows`);
  return parts.join('; ');
}

export const useDiagnosticsQ = (task: string) => useQuery({ queryKey: ['ml', 'diagnostics', task], queryFn: () => get<TaskDiagnostics>(`/api/v1/ml/diagnostics/${task}`), staleTime: 10 * 60_000, retry: 1 });
export const useDiagnosticsSummaryQ = () => useQuery({ queryKey: ['ml', 'diagnostics'], queryFn: () => get<DiagnosticsSummary>('/api/v1/ml/diagnostics'), staleTime: 10 * 60_000, retry: 1 });

/** Who the forecast helps: the cost/loss range where acting on it beats the base rate. */
export function usefulText(v: DecisionValue | undefined): string {
  if (v?.useful_from == null || v.useful_to == null) return 'no cost/loss ratio';
  return `cost/loss ${Math.round(v.useful_from * 100)}–${Math.round(v.useful_to * 100)}%`;
}

/** Models to draw on the value chart: the champion plus the best few by Brier, without duplicates. */
export function valueChartModels(ranked: string[], base: string, n = 4): string[] {
  return [...new Set([base, ...ranked.filter((k) => k !== base).slice(0, n - 1)])].filter((k) => ranked.includes(k));
}

/** "caught 4/4 · flags 29% of quiet months" — the false-positive rate keeps an always-on model from looking good. */
export function episodeText(e: Episodes | undefined): string {
  if (!e?.episodes) return '—';
  return `${e.caught}/${e.episodes} · flags ${Math.round(e.false_positive_rate * 100)}% of quiet months`;
}

/** An always-on signal: it flags almost every month without the event, so its catches carry no information. */
export const alwaysOn = (e: Episodes | undefined) => !!e && e.false_positive_rate >= 0.9;
