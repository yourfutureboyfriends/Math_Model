import { WorkflowOpinion } from './WorkflowOpinion';
import { useEffect, useState } from 'react';
import { fixedDp } from '@/lib/format';

interface Snapshot {
  as_of: string | null;
  opinions: { task: string; question: string; probability: number | null }[];
}

export function DeskOpinions() {
  const [open, setOpen] = useState(false);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setSnapshot(null);
    setError(false);
    fetch('/api/v1/ml/desk-opinions', { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error(String(response.status));
        return response.json();
      })
      .then(data => { if (!controller.signal.aborted) setSnapshot(data); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [open]);

  return <details className="px-4 py-1 border-b border-border text-xs" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>ML second opinions</summary>
    {open && <WorkflowOpinion />}
    {open && <div className="py-2" aria-live="polite">
      {error ? 'Forecast service unavailable. Reopen to retry.' : !snapshot ? 'Loading research forecasts…'
        : !snapshot.as_of ? 'Awaiting a completed forecast for this model version and month.'
        : <><p>Research probabilities · inputs through {snapshot.as_of}</p><dl className="grid sm:grid-cols-2 gap-1">
          {snapshot.opinions.map(row => <div className="flex justify-between gap-2 pr-4" key={row.task}>
            <dt>{row.question}</dt><dd>{row.probability == null ? 'Unavailable' : fixedDp(row.probability * 100, 1) + '%'}</dd>
          </div>)}</dl></>}
    </div>}
  </details>;
}
