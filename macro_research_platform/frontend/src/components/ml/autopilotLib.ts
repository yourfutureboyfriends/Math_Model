/** Types, queries and pure helpers for the ML autopilot (api/ml/autopilot.py). */
import { useQuery } from '@tanstack/react-query';
import { get } from '@/components/ml/api';

export type AutopilotPolicy = { id: string; mode: 'advise' | 'auto'; cusum: { k: number; h: number; min_months: number };
  max_promotions_per_month: number; cooldown_days: number; changed_by: string | null; changed_at: string | null };
export type LoopStage = { stage: string; state: string; detail: string };
export type Decision = {
  task: string; title: string; served: string | null; probability: number | null; action: 'promote' | 'rollback' | 'hold' | 'refit';
  model: string | null; reason: string; needs: string[]; applied: boolean; error: string | null; mode: string; at: string;
  eligible: string[]; live_months: number; cusum: { statistic: number; alarm: boolean; months: number } | null;
};
export type AutopilotStatus = {
  policy: AutopilotPolicy; loop: LoopStage[]; last_run: { at: string; mode: string; applied: number; actions: Record<string, number> } | null;
  latest: Decision[]; applied: Decision[]; mode_changes: { from: string; to: string; by: string; reason: string; recorded_at: string }[]; basis: string;
};

export const useAutopilotQ = () => useQuery({ queryKey: ['ml', 'autopilot'], queryFn: () => get<AutopilotStatus>('/api/v1/ml/autopilot'), refetchInterval: 60_000 });

/** Tone for a loop stage or decision. */
export function stageTone(state: string): 'ok' | 'warn' | 'shadow' {
  return state === 'healthy' ? 'ok' : ['attention', 'paused', 'unavailable'].includes(state) ? 'warn' : 'shadow';
}
export function actionTone(a: Decision['action']): 'prod' | 'warn' | 'eligible' | 'shadow' {
  return a === 'promote' ? 'prod' : a === 'rollback' ? 'warn' : a === 'refit' ? 'eligible' : 'shadow';
}

/** What the autopilot is waiting for, in one short phrase (the first missing piece of evidence). */
export function waitingFor(d: Decision): string {
  if (d.action !== 'hold') return '—';
  const n = d.needs?.[0];
  if (!n) return 'nothing; serving normally';
  const live = /live (\d+)\/(\d+) months/.exec(n);
  if (live) return `${Number(live[2]) - Number(live[1])} more live-scored months`;
  if (/not significant/.test(n)) return 'a significant gain over the champion';
  return n;
}
