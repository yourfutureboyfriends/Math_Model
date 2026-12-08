/**
 * Parameter optimisation on real LEAN (QuantConnect's optimizer): every combination of the algorithm's get_parameter
 * values runs in-sample (up to the hold-out date); the best by the chosen objective then runs on the hold-out, which no
 * combination saw — the gap between the two is how much of the "best" was luck. Engine: api/quant/leanrun.optimize.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Loader2, SlidersHorizontal } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ErrorNote, Field, inputCls } from './shared';
import { tone } from './shared.lib';
import { num } from './shared.lib';
import { spct } from './shared.lib';
import { api } from './shared.lib';
import { parameterValues } from './parameterValues';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { CodeJob, LeanOptResult } from '@/types/quant/codelab';

type Param = { name: string; default: string | null };

/** Suggested values around a numeric default: half, default, one and a half times. */
function suggest(def: string | null): string {
  const x = Number(def);
  if (def == null || !Number.isFinite(x)) return def ?? '';
  const isInt = Number.isInteger(x);
  const vals = [x * 0.5, x, x * 1.5].map((v) => (isInt ? Math.round(v) : +fixedDp(v, 4)));
  return [...new Set(vals)].join(', ');
}

type OptimizerProps = { code: string; disabled?: boolean; strictResolution?: boolean };

export function LeanOptimizer(props: OptimizerProps) {
  return <OptimizerForm {...props} />;
}

function OptimizerForm({ code, disabled, strictResolution = false }: OptimizerProps) {
  const mounted = useRef(false);
  const [discoveryError, setDiscoveryError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [params, setParams] = useState<Param[]>([]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [split, setSplit] = useState('');
  const [objective, setObjective] = useState('sharpe');
  const [lossLimit, setLossLimit] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<LeanOptResult | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  // the parameters the algorithm reads (re-read when the code changes, debounced)
  useEffect(() => {
    let cancelled = false;
    if (!/get_?parameter/i.test(code)) { setParams([]); return; }
    const t = setTimeout(() => {
      api<{ parameters?: Param[] }>('/api/v1/quant/lean/parameters', { json: { code } }).then((j) => {
        if (!mounted.current || cancelled) return;
        setDiscoveryError(null);
        setParams(j.parameters ?? []);
        setValues((prev) => Object.fromEntries((j.parameters ?? []).map((p: Param) => [p.name, prev[p.name] ?? suggest(p.default)])));
      }).catch(error => { if (mounted.current && !cancelled) setDiscoveryError(errorMessage(error)); });
    }, 600);
    return () => { cancelled = true; clearTimeout(t); };
  }, [code, attempt]);

  const parsed = useMemo(() => {
    try {
      const grid = Object.fromEntries(params.map(p => [p.name, parameterValues(values[p.name] ?? '')]));
      return {grid, count: Object.values(grid).reduce((n, v) => n * v.length, 1), error: null};
    } catch (error) {
      return {grid: {}, count: 0, error: errorMessage(error)};
    }
  }, [params, values]);
  const combos = parsed.count;

  if (discoveryError) return <div className="space-y-1">
    <ErrorNote msg={`Parameter discovery failed. ${discoveryError}`} />
    <button className="text-xs underline" onClick={() => { setDiscoveryError(null); setAttempt(n => n + 1); }}>Retry parameter discovery</button>
  </div>;
  if (!params.length) return null;

  const run = async () => {
    setBusy(true); setErr(null); setRes(null);
    try {
      const grid = parsed.grid;
      const job = await api<CodeJob<LeanOptResult>>('/api/v1/quant/lean/optimize', { json: { code, grid, strict_resolution: strictResolution, split: split || null, objective, max_loss: lossLimit === '' ? null : Number(lossLimit)/100 } });
      setJobId(job.id);
      let j = job;
      while (j.state === 'queued' || j.state === 'running') {
        setStatus(`${j.message} (${Math.round(j.elapsed_s ?? 0)} s)`);
        await new Promise((r) => setTimeout(r, 2000));
        if (!mounted.current) return;
        j = await api<CodeJob<LeanOptResult>>(`/api/v1/quant/code/jobs/${job.id}`);
      }
      if (j.state !== 'done') throw new Error(j.state === 'cancelled' ? 'Cancelled.' : (j.error || 'The optimisation failed.'));
      setRes(j.result ?? null);
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); setStatus(null); setJobId(null); }
  };
  const cancel = () => { if (jobId) api(`/api/v1/quant/code/jobs/${jobId}`, { method: 'DELETE' }).catch(error => setErr(errorMessage(error))); };

  const best = res?.best?.parameters;
  const same = (a: Record<string, unknown> | undefined, b: Record<string, unknown> | undefined) => a && b && Object.keys(a).every((k) => String(a[k]) === String(b[k]));
  const metric = res?.objective ?? objective;
  const ranks = res?.ranked ?? [];
  const rank = (row: typeof best) => {
    const index = ranks.findIndex(params => same(params, row));
    return index < 0 ? Infinity : index;
  };
  const rows = [...(res?.rows ?? [])].sort((a,b)=>rank(a.parameters)-rank(b.parameters));


  return (
    <div className="border border-border bg-surface-1 p-3 space-y-2">
      <div className="flex items-center gap-2 text-xs font-semibold text-text-primary">
        <SlidersHorizontal className="w-3.5 h-3.5 text-bloomberg" />Optimise parameters on real LEAN
        <span className="font-normal text-text-tertiary">· every combination in-sample, the best on a hold-out it never saw</span>
      </div>
      <div className="workspace-controls flex flex-wrap items-end gap-2">
        {params.map((p) => (
          <Field key={p.name} label={`${p.name}${p.default != null ? ` (default ${p.default})` : ''}`} className="w-48" hint="List: 5, 10, 15 or range: 5..15:5">
            <input className={inputCls} value={values[p.name] ?? ''} onChange={(e) => setValues({ ...values, [p.name]: e.target.value })} />
          </Field>))}
        <Field label="Hold-out from" className="w-36" hint="in-sample before, tested after">
          <input type="date" className={inputCls} value={split} onChange={(e) => setSplit(e.target.value)} />
        </Field>
        <Field label="Objective" className="w-28">
          <select className={inputCls} value={objective} onChange={(e) => setObjective(e.target.value)}>
            {['sharpe', 'cagr', 'calmar', 'sortino', 'vol'].map((o) => <option key={o} value={o}>{o === 'vol' ? 'Lowest volatility' : o}</option>)}
          </select>
        </Field>
        <Field label="Max drawdown (%)" hint="optional in-sample limit" className="w-36">
          <input className={inputCls} type="number" min="0" max="100" step="any" value={lossLimit} onChange={e=>setLossLimit(e.target.value)}/>
        </Field>
        <button onClick={run} disabled={busy || disabled || Number(lossLimit)<0 || Number(lossLimit)>100 || combos < 1 || combos > 60}
          className="inline-flex items-center gap-1 px-3 py-1 text-2xs border border-bloomberg text-bloomberg disabled:opacity-40"
          title={combos > 60 ? 'At most 60 combinations' : undefined}>
          {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <SlidersHorizontal className="w-3 h-3" />}Optimise ({combos} run{combos === 1 ? '' : 's'}{split ? ' + hold-out' : ''})
        </button>
        {busy && jobId && <button onClick={cancel} className="px-2 py-1 text-2xs border border-border hover:border-red hover:text-red">Cancel</button>}
      </div>
      {!split && <div className="text-[10px] text-amber">Without a hold-out date the best combination is judged only on the data it was picked on.</div>}
      {combos > 60 && <div role="alert" className="text-xs text-amber">This sweep has {combos} combinations. Reduce it to 60 or fewer.</div>}
      {(Number(lossLimit) < 0 || Number(lossLimit) > 100) && <div role="alert" className="text-xs text-amber">Enter a maximum drawdown between 0% and 100%.</div>}
      {parsed.error && <div role="alert" className="text-xs text-amber">{parsed.error}</div>}
      {status && <div className="flex items-center gap-2 text-2xs text-text-secondary"><Loader2 className="w-3 h-3 animate-spin" />{status}</div>}
      <ErrorNote msg={err} />
      {res && (
        <div className="space-y-2">
          {res.holdout && (
            <div className={cn('text-xs p-2 border', (res.decay ?? 0) >= 0.5 ? 'border-green/40' : 'border-amber/40')}>
              <b>Best in-sample:</b> {Object.entries(best ?? {}).map(([k, v]) => `${k}=${v}`).join(', ')} — {metric} {num(res.best?.metrics?.[metric])} in-sample
              {' · '}<b>hold-out</b> ({res.split} →): {metric} {num(res.holdout.metrics?.[metric])}, CAGR {spct(res.holdout.metrics?.cagr)}, max drawdown {spct(res.holdout.metrics?.max_drawdown)}
              {res.decay != null && <> · kept <b>{Math.round(res.decay * 100)}%</b> of its in-sample {metric}</>}
            </div>)}
          <div className="text-[10px] text-text-tertiary">{res.note}</div>
          <div className="overflow-x-auto">
            <table className="w-full text-2xs font-mono">
              <thead><tr className="text-text-tertiary border-b border-border">
                {params.map((p) => <th key={p.name} className="text-left py-1 pr-2">{p.name}</th>)}
                {['cagr', 'sharpe', 'sortino', 'calmar', 'max_drawdown', 'vol'].map((k) => <th key={k} className={cn('text-right py-1 px-2', k === metric && 'text-bloomberg')}>{k.replace('_', ' ')}</th>)}
                <th className="text-right py-1 px-2">orders</th><th className="text-left py-1 px-2">period</th>
              </tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className={cn('border-b border-border-subtle', same(r.parameters, best) && 'bg-bloomberg/10')}>
                    {params.map((p) => <td key={p.name} className="py-1 pr-2">{String(r.parameters?.[p.name] ?? '')}</td>)}
                    {r.error ? <td colSpan={8} className="text-red py-1 px-2">{r.error}</td> : <>
                      {['cagr', 'sharpe', 'sortino', 'calmar', 'max_drawdown', 'vol'].map((k) => (
                        <td key={k} className={cn('text-right py-1 px-2', tone(r.metrics?.[k]) === 'up' ? 'text-green' : tone(r.metrics?.[k]) === 'down' ? 'text-red' : '')}>
                          {k === 'cagr' || k === 'max_drawdown' || k === 'vol' ? spct(r.metrics?.[k]) : num(r.metrics?.[k])}</td>))}
                      <td className="text-right py-1 px-2">{r.orders ?? '—'}</td>
                      <td className="py-1 px-2 text-text-tertiary">{r.excluded && <span className="block text-amber">{r.excluded}</span>}{r.errors?.join(', ')} {r.period ? `${r.period[0]} → ${r.period[1]}` : ''}</td></>}
                  </tr>))}
              </tbody>
            </table>
          </div>
        </div>)}
    </div>
  );
}
