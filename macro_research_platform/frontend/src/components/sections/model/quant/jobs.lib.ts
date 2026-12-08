/**
 * Waiting for a Quant background job (api/quant/jobs.py): bounded, cancellable and tolerant of brief network
 * failures. A poll that fails is retried with back-off up to `maxConsecutiveErrors` times; the wait gives up after
 * `timeoutMs` (the job keeps running on the server and stays in the run queue); an AbortSignal stops waiting at once.
 */
/** The fields of a job result the Code Lab reads (the engine's result JSON; other keys pass through). */
export interface CodeRunResult {
  dates?: string[]; returns?: number[]; benchmark?: (number | null)[] | null; benchmark_label?: string;
  provenance?: Record<string, unknown>; codelab?: CodeRunResult; [key: string]: unknown;
}

export interface JobView<R = CodeRunResult> { id: string; state: string; message?: string; error?: string | null; elapsed_s?: number; result?: R;
  cancel_requested?: boolean; cancel_acknowledged?: boolean; recovery?: string | null; resubmittable?: boolean; storage_warning?: string }

export const TERMINAL = ['done', 'failed', 'cancelled', 'interrupted'];
export const WAIT_LIMIT_MS: Record<string, number> = { code_run: 30 * 60_000, lean_run: 45 * 60_000, lean_optimize: 3 * 3600_000 };

export class JobWaitError extends Error {
  constructor(message: string, readonly kind: 'timeout' | 'aborted' | 'unreachable' | 'failed' | 'cancelled' | 'interrupted', readonly job?: JobView<unknown>) { super(message); }
}

const sleep = (ms: number, signal?: AbortSignal) => new Promise<void>((res, rej) => {
  const t = setTimeout(res, ms);
  signal?.addEventListener('abort', () => { clearTimeout(t); rej(new JobWaitError('Stopped waiting.', 'aborted')); }, { once: true });
});

export async function waitForJob<R = unknown>(jobId: string, fetchJob: (id: string, signal?: AbortSignal) => Promise<JobView<R>>, opts: {
  onUpdate?: (j: JobView<R>) => void; signal?: AbortSignal; timeoutMs?: number; intervalMs?: number; maxConsecutiveErrors?: number; now?: () => number;
} = {}): Promise<JobView<R>> {
  const { onUpdate, signal, timeoutMs = 30 * 60_000, intervalMs = 2000, maxConsecutiveErrors = 5, now = Date.now } = opts;
  const t0 = now();
  let errors = 0;
  for (;;) {
    if (signal?.aborted) throw new JobWaitError('Stopped waiting.', 'aborted');
    let j: JobView<R> | null = null;
    try { j = await fetchJob(jobId, signal); errors = 0; } catch (e) {
      if (signal?.aborted) throw new JobWaitError('Stopped waiting.', 'aborted');
      errors += 1;
      if (errors >= maxConsecutiveErrors) throw new JobWaitError(`Lost contact with the server (${(e as Error)?.message ?? e}). The job may still be running — see the run queue.`, 'unreachable');
    }
    if (j) {
      onUpdate?.(j);
      if (j.state === 'done') return j;
      if (j.state === 'failed') throw new JobWaitError(j.error || 'The job failed.', 'failed', j);
      if (j.state === 'cancelled') throw new JobWaitError('Cancelled.', 'cancelled', j);
      if (j.state === 'interrupted') throw new JobWaitError(j.message || 'The job was interrupted.', 'interrupted', j);
    }
    if (now() - t0 > timeoutMs) throw new JobWaitError(`Stopped waiting after ${Math.round(timeoutMs / 60_000)} min — the job continues on the server; reopen it from the run queue.`, 'timeout', j ?? undefined);
    await sleep(errors ? Math.min(intervalMs * 2 ** errors, 15_000) : intervalMs, signal);
  }
}

/** A client idempotency key per submission, so a retried POST returns the job already started. */
export const newIdempotencyKey = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
