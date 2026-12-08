// Helpers for the deep-model evidence strip and the per-module effect chart in the live view (pure).
import type { DeepEvidenceTask } from '@/types/ml';

/** How the deep model compares with the best alternative on a task. */
export type Verdict = 'leads' | 'close' | 'trails' | 'no-skill';

export function verdict(e: DeepEvidenceTask): Verdict {
  const deep = e.deep.skill ?? -1, best = e.best?.skill ?? -1;
  if (deep <= 0 && best <= 0) return 'no-skill';           // nobody beats the base rate: the task is near coin-flip
  if (e.rank === 1) return 'leads';
  return best - deep <= 0.03 ? 'close' : 'trails';
}

export const VERDICT_TEXT: Record<Verdict, string> = {
  leads: 'Best of all models',
  close: 'Within 0.03 of the best',
  trails: 'Trails the best model',
  'no-skill': 'No model beats the base rate',
};

/** Module effects for one month and task, largest absolute first: [module, effect in percentage points]. */
export function rankedEffects(effects: number[][][] | undefined, step: number, task: number, modules: string[]): [string, number][] {
  const month = effects?.[step];
  if (!month) return [];
  return modules.map((m, i) => [m, (month[i]?.[task] ?? 0) * 100] as [string, number])
    .filter(([, v]) => Number.isFinite(v))
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
}
