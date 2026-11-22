import { useEffect, useState } from 'react';
import { fixedDp } from '@/lib/format';

interface Evidence {
  subject: string; question: string; source: string; unit: string; days: number; evaluated: number;
  through: string | null; latest: number | null; forecast: number | null; mae: number | null;
  baseline_mae: number | null; status: string;
}

export function WorkflowOpinion({ workflow, subject }: { workflow?: string; subject?: string } = {}) {
  const [domain, setDomain] = useState(workflow ?? 'valuation');
  const [input, setInput] = useState(subject ?? (workflow ? '' : 'MSFT'));
  const [request, setRequest] = useState('');
  const [result, setResult] = useState<Evidence | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!request) return;
    const abort = new AbortController();
    fetch('/api/v1/ml/workflow-opinion?' + request, { signal: abort.signal })
      .then(async r => {
        if (!r.ok) throw new Error('Workflow opinion unavailable (HTTP ' + r.status + ')');
        return r.json();
      })
      .then(data => { if (!abort.signal.aborted) setResult(data); })
      .catch(e => { if (!abort.signal.aborted) setError(String(e.message)); });
    return () => abort.abort();
  }, [request]);
  const reset = () => { setRequest(''); setResult(null); setError(''); };
  return <section className="my-2 space-y-1">
    <form className="flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); setError(''); setResult(null);
      setRequest(new URLSearchParams({ domain, subject: input.trim(), refresh: String(Date.now()) }).toString()); }}>
      {workflow ? <b>ML second opinion</b> : <select aria-label="Opinion workflow" value={domain} onChange={e => {reset(); setDomain(e.target.value); setInput('');}}>
        <option value="valuation">Company valuation</option><option value="pe">Private equity</option>
        <option value="options">Options</option><option value="execution">Paper execution</option>
      </select>}
      <label>{domain === 'pe' ? 'Sector' : 'Ticker'} <input maxLength={80} value={input} onChange={e => {reset(); setInput(e.target.value);}} /></label>
      <button disabled={!input.trim()}>Check evidence</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {request && !result && !error && <p>Loading observations…</p>}
    {result && <div aria-live="polite"><b>{result.subject} · {result.question}</b>
      <p>{result.status}{result.forecast != null && ' · ' + fixedDp(result.forecast, 2) + ' ' + result.unit}</p>
      <p>{result.source} · {result.days} completed observation days · latest {result.latest == null ? 'unavailable' : fixedDp(result.latest, 2) + ' ' + result.unit + ' on ' + result.through}</p>
      {result.evaluated > 0 && <p>{result.evaluated} walk-forward predictions · mean absolute error ({result.unit}): adaptive {fixedDp(result.mae, 2)}, last observation {fixedDp(result.baseline_mae, 2)}</p>}
    </div>}
  </section>;
}
