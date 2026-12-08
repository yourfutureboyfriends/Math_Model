import type { MlTaskRow } from '@/types/ml';

/** One sentence for a task without a servable result: fit running / queued / failed, or why nothing is served. */
export function fitStateText(t: Partial<MlTaskRow>): { state: string; text: string } {
  const failed = !t.training && !t.queued && ['failed', 'interrupted'].includes(t.fit?.state ?? '');
  if (t.training) return { state: 'training', text: `Fitting in the background worker${t.training_since ? ` · ${Math.max(0, Math.round((Date.now() / 1000 - t.training_since) / 60))} min` : ''}` };
  if (t.queued) return { state: 'queued', text: 'Queued for the background worker' };
  if (failed) return { state: 'failed', text: `Last fit ${t.fit?.state}: ${t.fit?.error ?? t.fit?.message ?? 'see Jobs & health'}` };
  if (t.state === 'incompatible') return { state: 'waiting', text: 'Definitions changed — the old result is not served until a compatible refit completes' };
  return { state: 'waiting', text: 'No fitted result yet' };
}
