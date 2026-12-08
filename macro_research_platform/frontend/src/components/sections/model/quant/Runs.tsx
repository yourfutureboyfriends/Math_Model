/**
 * Stored Code Lab runs: every run is saved (newest 50 per user, /api/v1/quant/code/runs). Reopen one, or tick two to
 * four and compare them side by side — growth on a common window, the headline statistics, validation and what
 * differs between them (engine, code, costs, parameters).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { GitCompare, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { LineChart } from '@/components/ui/LineChart';
import { CATEGORICAL } from '@/lib/chartPalette';
import { useConfirm } from '@/components/ui/useConfirm';
import { CodeResults } from './CodeLab';
import { ErrorNote, Pills } from './shared';
import { type Mode, compareRuns, fromStoredRun, rolling, toCsv, toJson } from './compare.lib';
import { loadUi, saveUi } from './drafts.lib';
import { newIdempotencyKey } from './jobs.lib';
import { Capabilities } from './Capabilities';
import { pct } from '@/lib/format';
import { num } from './shared.lib';
import { spct } from './shared.lib';
import { usd } from './shared.lib';
import { api } from './shared.lib';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { JobCancelResult, QueueJob, ReproCheck, RunRetention, RunSummary, RunsResponse, SavedRun } from '@/types/quant/codelab';

export function Runs({ onOpenCode, scope }: { onOpenCode: (code: string, name: string) => void; scope: string }) {
  const ui = useMemo(() => loadUi(scope), [scope]);
  const [rows, setRows] = useState<RunSummary[] | null>(null);
  const [retention, setRetention] = useState<RunRetention | null>(null);
  const [sel, setSelState] = useState<number[]>(ui.compare ?? []);
  const setSel = (f: (s: number[]) => number[]) => setSelState((s) => { const n = f(s); saveUi(scope, { compare: n }); return n; });
  const [open, setOpen] = useState<SavedRun | null>(null);
  const [cmp, setCmp] = useState<SavedRun[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [repro, setRepro] = useState<ReproCheck | null>(null);
  const [dialog, ask] = useConfirm();
  const load = useCallback(() => {
    setLoadErr(null);
    api<RunsResponse>('/api/v1/quant/code/runs', { timeoutMs: 30_000 }).then((j) => { setRows(j.runs); setRetention(j.retention ?? null); })
      .catch((e) => { setLoadErr(errorMessage(e)); setRows((r) => r ?? null); });
  }, []);
  useEffect(load, [load]);

  const toggle = (id: number) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= 4 ? s : [...s, id]));
  const view = async (id: number) => {
    setCmp(null); setErr(null); setRepro(null); setBusy(`Opening run #${id}…`);
    try { setOpen(await api<SavedRun>(`/api/v1/quant/code/runs/${id}`, { timeoutMs: 60_000 })); saveUi(scope, { openRun: id }); }
    catch (e) { setErr(errorMessage(e)); } finally { setBusy(null); }
  };
  const compare = async (ids = sel) => {
    setOpen(null); setErr(null); setBusy(`Loading ${ids.length} runs…`);
    try { setCmp(await Promise.all(ids.map((id) => api<SavedRun>(`/api/v1/quant/code/runs/${id}`, { timeoutMs: 60_000 })))); }
    catch (e) { setErr(`Comparison not loaded: ${errorMessage(e)}`); } finally { setBusy(null); }
  };
  // restore the last opened run or comparison once the list is known (ids that were pruned or deleted are dropped)
  const restored = useRef(false);
  useEffect(() => {
    if (!rows || restored.current) return;
    restored.current = true;
    const ids = new Set(rows.map((r) => r.id));
    const keep = sel.filter((x) => ids.has(x));
    if (keep.length !== sel.length) setSel(() => keep);
    if (keep.length >= 2) compare(keep);
    else if (ui.openRun && ids.has(ui.openRun)) view(ui.openRun);
  }, [rows]);   // eslint-disable-line react-hooks/exhaustive-deps

  const del = async (r: RunSummary) => {
    if (!(await ask({ title: `Delete run “${r.label}”?`, body: `${retention?.delete_removes ?? 'The stored result is removed'}. Kept: ${retention?.delete_keeps ?? 'the trial registry row'}.`, confirmLabel: 'Delete', danger: true }))) return;
    try { await api(`/api/v1/quant/code/runs/${r.id}`, { method: 'DELETE' }); setSel((s) => s.filter((x) => x !== r.id)); load(); } catch (e) { setErr(errorMessage(e)); }
  };
  const pin = async (r: RunSummary) => {
    try { await api(`/api/v1/quant/code/runs/${r.id}/pin`, { method: 'PUT', json: { pinned: !r.pinned } }); load(); } catch (e) { setErr(errorMessage(e)); }
  };
  const exportBundle = async (id: number) => {
    try { const b = await api(`/api/v1/quant/code/runs/${id}/bundle`, { timeoutMs: 60_000 }); download(`research-bundle-${id}.json`, JSON.stringify(b, null, 1), 'application/json'); }
    catch (e) { setErr(`Bundle not exported: ${errorMessage(e)}`); }
  };
  const reproduce = async (id: number) => {
    setRepro({ status: 'checking' });
    try { setRepro(await api<ReproCheck>(`/api/v1/quant/code/runs/${id}/reproduce-check`, { method: 'POST', timeoutMs: 330_000 })); }
    catch (e) { setRepro({ status: 'cannot_verify', reason: errorMessage(e) }); }
  };

  return (
    <div className="space-y-3">
      {dialog}
      <RunQueue onOpenRuns={load} />
      <ErrorNote msg={err} />
      {busy && <div className="text-2xs text-text-secondary" role="status">{busy}</div>}
      <div className="flex flex-wrap items-center gap-2 text-2xs">
        <span className="text-text-tertiary" title={retention ? `Never pruned: ${retention.never_pruned.join('; ')}` : undefined}>
          {retention ? `${retention.rule} Pinned and protected runs are never pruned.` : 'Every run is stored.'} Tick 2–4 to compare.</span>
        <button disabled={sel.length < 2} onClick={() => compare()} className="ml-auto inline-flex items-center gap-1 px-3 py-1 border border-bloomberg text-bloomberg disabled:opacity-40">
          <GitCompare className="w-3 h-3" />Compare {sel.length || ''}</button>
      </div>
      {loadErr && <div className="flex items-center gap-2"><ErrorNote msg={`Stored runs could not be loaded: ${loadErr}`} /><button onClick={load} className="px-2 py-0.5 text-2xs border border-border">Retry</button></div>}
      {!rows ? (!loadErr && <div className="text-2xs text-text-tertiary">Loading…</div>) : rows.length === 0 ? <div className="text-2xs text-text-tertiary">No stored runs yet — run a strategy in Code & test.</div> : (
        <div className="overflow-x-auto">
          <table className="w-full text-[11px] font-mono">
            <thead className="text-text-tertiary"><tr>{['', 'Run', 'When', 'Period', 'Evidence', 'CAGR', 'Sharpe', 'Max DD', 'Costs /yr', 'Look-ahead', 'PBO', 'Keep', ''].map((h, i) => <th key={i} className="text-left font-normal px-1.5 py-1">{h}</th>)}</tr></thead>
            <tbody>{rows.map((r) => {
              const s: RunSummary['summary'] = r.summary ?? {};
              return (
                <tr key={r.id} className={cn('border-t border-border-subtle', sel.includes(r.id) && 'bg-bloomberg/5')}>
                  <td className="px-1.5"><input type="checkbox" checked={sel.includes(r.id)} onChange={() => toggle(r.id)} aria-label={`Select ${r.label}`} /></td>
                  <td className="px-1.5 font-sans"><button className="hover:underline text-text-primary" onClick={() => view(r.id)}>#{r.id} {r.label}</button></td>
                  <td className="px-1.5 text-text-tertiary">{String(r.ts).slice(0, 16).replace('T', ' ')}</td>
                  <td className="px-1.5 text-text-tertiary">{s.period?.[0]?.slice(0, 4)}–{s.period?.[1]?.slice(0, 4)}</td>
                  <td className="px-1.5 font-sans text-text-tertiary" title="Historical simulation evidence — not a track record">{r.evidence === 'historical_oos' ? 'hist. OOS' : r.evidence === 'in_sample' ? 'in-sample' : '—'}</td>
                  <td className="px-1.5">{spct(s.cagr)}</td><td className="px-1.5">{num(s.sharpe)}</td><td className="px-1.5">{pct(s.max_drawdown, 0)}</td>
                  <td className="px-1.5">{pct(s.trading_costs, 2)}</td>
                  <td className={cn('px-1.5', s.causality === false ? 'text-red' : s.causality ? 'text-green' : 'text-text-tertiary')}>{s.causality === false ? 'FAILED' : s.causality ? 'passed' : '—'}</td>
                  <td className={cn('px-1.5', s.pbo != null && s.pbo >= 0.5 && 'text-red')}>{s.pbo == null ? '—' : pct(s.pbo, 0)}</td>
                  <td className="px-1.5 font-sans whitespace-nowrap">
                    <button onClick={() => pin(r)} aria-pressed={!!r.pinned} aria-label={`${r.pinned ? 'Unpin' : 'Pin'} ${r.label}`} className={cn('px-1 border', r.pinned ? 'border-bloomberg text-bloomberg' : 'border-border text-text-tertiary')}>{r.pinned ? 'pinned' : 'pin'}</button>
                    {r.protected && <span className="ml-1 text-amber" title={`Protected: ${r.protected}`}>protected</span>}</td>
                  <td className="px-1.5"><button onClick={() => del(r)} disabled={!!r.pinned || !!r.protected} title={r.protected ? `Protected (${r.protected})` : r.pinned ? 'Unpin to delete' : undefined} className="text-text-tertiary hover:text-red disabled:opacity-30" aria-label={`Delete ${r.label}`}><Trash2 className="w-3 h-3" /></button></td>
                </tr>);
            })}</tbody>
          </table>
        </div>)}
      {cmp && <Compare runs={cmp} scope={scope} />}
      {open && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-2xs">
            <span className="text-xs font-semibold text-text-primary">#{open.id} {open.label}</span>
            <span className="text-text-tertiary">{String(open.ts).slice(0, 16).replace('T', ' ')}</span>
            <button onClick={() => exportBundle(open.id)} className="ml-auto px-2 py-0.5 border border-border hover:border-bloomberg">Export research bundle</button>
            <button onClick={() => reproduce(open.id)} disabled={repro?.status === 'checking'} className="px-2 py-0.5 border border-border hover:border-bloomberg disabled:opacity-40">Check reproducibility</button>
            {open.code && <button onClick={() => onOpenCode(open.code ?? '', open.label)} className="px-2 py-0.5 border border-border hover:border-bloomberg">Open its code in the editor</button>}
          </div>
          {repro && <div role="status" className={cn('px-2 py-1 border text-2xs', repro.status === 'identical_inputs' ? 'border-green/40 text-green' : repro.status === 'checking' ? 'border-border text-text-secondary' : 'border-amber/40 text-amber')}>
            {repro.status === 'checking' ? 'Re-loading the data request and comparing input hashes…' : <><b>{({ identical_inputs: 'Identical inputs', inputs_changed: 'Inputs changed', cannot_verify: 'Cannot verify' } as Record<string, string>)[repro.status] ?? repro.status}:</b> {repro.reason} No data snapshot is stored, so exact reproduction is only possible while the data still matches.</>}</div>}
          <Capabilities c={open.capabilities} />
          <CodeResults r={open.result} a={open.analysis} />
        </div>)}
    </div>
  );
}

const KIND: Record<string, string> = { code_run: 'Code Lab (server)', lean_run: 'LEAN backtest', lean_optimize: 'LEAN optimisation' };

/** The run queue: background jobs with state, progress, elapsed time, cancel and explicit resubmit. */
function RunQueue({ onOpenRuns }: { onOpenRuns: () => void }) {
  const [jobs, setJobs] = useState<QueueJob[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const load = useCallback((signal?: AbortSignal) => api<{ jobs: QueueJob[] }>('/api/v1/quant/code/jobs?limit=15', { signal, timeoutMs: 20_000 })
    .then((j) => { setJobs(j.jobs); setErr(null); }).catch((e) => { if (!signal?.aborted) setErr(errorMessage(e)); }), []);
  useEffect(() => {
    const ac = new AbortController();
    load(ac.signal);
    const t = setInterval(() => { if (!document.hidden) load(ac.signal); }, 5000);
    return () => { ac.abort(); clearInterval(t); };
  }, [load]);
  const cancel = async (id: string) => {
    try { const c = await api<JobCancelResult>(`/api/v1/quant/code/jobs/${id}`, { method: 'DELETE' }); setNote(c.message ?? null); load(); } catch (e) { setErr(errorMessage(e)); }
  };
  const resubmit = async (id: string) => {
    try { const j = await api<QueueJob>(`/api/v1/quant/code/jobs/${id}/resubmit`, { json: { idempotency_key: newIdempotencyKey() } }); setNote(`Resubmitted as job ${j.id}. Its result appears here; open Code & test to analyse it.`); load(); onOpenRuns(); }
    catch (e) { setErr(errorMessage(e)); }
  };
  if (!jobs && !err) return null;
  if (jobs && jobs.length === 0 && !err) return null;
  return (
    <details open={!!jobs?.some((j) => ['queued', 'running'].includes(j.state))} className="p-2 bg-surface-1 border border-border text-2xs">
      <summary className="cursor-pointer text-text-secondary">Run queue — {jobs ? `${jobs.filter((j) => ['queued', 'running'].includes(j.state)).length} active, ${jobs.length} recent` : 'unavailable'}</summary>
      <ErrorNote msg={err && `Run queue unavailable: ${err}`} />
      {note && <div className="text-text-secondary mt-1" role="status">{note}</div>}
      {jobs && <table className="w-full mt-1 text-[11px]"><thead className="text-text-tertiary"><tr>{['Job', 'Kind', 'State', 'Progress / error', 'Elapsed', ''].map((h) => <th key={h} className="text-left font-normal px-1">{h}</th>)}</tr></thead>
        <tbody>{jobs.map((j) => (
          <tr key={j.id} className="border-t border-border-subtle align-top">
            <td className="px-1 font-mono">{j.id}{j.resubmitted_from ? <span className="text-text-tertiary"> ← {j.resubmitted_from}</span> : null}</td>
            <td className="px-1">{KIND[j.kind] ?? j.kind}</td>
            <td className={cn('px-1', j.state === 'done' ? 'text-green' : j.state === 'failed' || j.state === 'interrupted' ? 'text-red' : j.state === 'cancelled' ? 'text-text-tertiary' : 'text-bloomberg')}>
              {j.state}{j.cancel_requested && !['cancelled', 'done', 'failed', 'interrupted'].includes(j.state) ? (j.cancel_acknowledged ? ' · cancel acknowledged' : ' · cancel requested') : ''}</td>
            <td className="px-1 text-text-secondary">{j.error || j.message}</td>
            <td className="px-1 font-mono">{Math.round(j.elapsed_s)} s</td>
            <td className="px-1 whitespace-nowrap">
              {['queued', 'running'].includes(j.state) && !j.cancel_requested && <button onClick={() => cancel(j.id)} className="px-1 border border-border hover:border-red hover:text-red">Cancel</button>}
              {j.resubmittable && <button onClick={() => resubmit(j.id)} className="px-1 border border-border hover:border-bloomberg" title="Runs it again from its stored request — never automatic">Resubmit</button>}</td>
          </tr>))}</tbody></table>}
    </details>
  );
}

function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Compare({ runs, scope }: { runs: SavedRun[]; scope: string }) {
  // explicit periods: common (recomputed over the shared window) or native (each run's own period, stored metrics);
  // the choice and the sub-period persist per account. One Comparison object feeds the charts, the table and exports.
  const [mode, setModeState] = useState<Mode>(() => (loadUi(scope).compareMode === 'native' ? 'native' : 'common'));
  const setMode = (m: Mode) => { setModeState(m); saveUi(scope, { compareMode: m }); };
  const [range, setRange] = useState<{ from: string; to: string }>({ from: '', to: '' });
  const [win, setWin] = useState(63);
  const inputs = useMemo(() => runs.map(fromStoredRun), [runs]);
  const cmpr = useMemo(() => compareRuns(inputs, mode, mode === 'common' ? { from: range.from || null, to: range.to || null } : {}), [inputs, mode, range]);
  const roll = useMemo(() => rolling(cmpr, win), [cmpr, win]);
  const rows = cmpr.chart;
  const st = (k: number) => cmpr.stats[k];
  const common = mode === 'common';
  const stat = <T,>(f: (r: SavedRun) => T) => runs.map(f);
  const idx = (r: SavedRun) => runs.indexOf(r);
  const unknown = (k: number, v: string) => (st(k)?.incomplete ? `unknown (${st(k).missing} missing)` : v);
  const metricRows: [string, (r: SavedRun) => string][] = [
    ['Compared period', (r) => { const s = st(idx(r)); return s ? `${s.first ?? '—'} → ${s.last ?? '—'}` : '—'; }],
    ['Observations / missing / calendar gaps', (r) => { const s = st(idx(r)); return s ? `${s.observations} / ${s.missing} / ${s.calendarDifferences}` : '—'; }],
    ['Total return', (r) => unknown(idx(r), spct(st(idx(r))?.totalReturn))],
    ['CAGR (net)', (r) => unknown(idx(r), spct(st(idx(r))?.cagr))],
    ['Volatility', (r) => pct(st(idx(r))?.vol)],
    ['Return ÷ vol (raw, no cash rate)', (r) => num(st(idx(r))?.returnToVol)],
    ['Max drawdown', (r) => unknown(idx(r), pct(st(idx(r))?.maxDrawdown))],
    ['Excess vs own benchmark', (r) => spct(st(idx(r))?.benchmark?.excess)],
    ['Stored Sharpe (own full period)', (r) => num(r.result.metrics?.sharpe)], ['Trading costs /yr', (r) => pct(r.result.costs?.total_trading, 2)],
    ['Turnover /yr', (r) => num(r.result.costs?.turnover, 1)], ['Equal-weight baseline CAGR', (r) => spct(r.result.baseline_equal_weight?.cagr)],
    ['Look-ahead check', (r) => { const p = r.result.validation?.causality?.passed; return p === false ? 'FAILED' : p ? 'passed' : '—'; }],
    ['PBO', (r) => (r.result.validation?.pbo?.pbo == null ? '—' : pct(r.result.validation.pbo?.pbo, 0))],
    ['CPCV Sharpe (mean / min)', (r) => { const c = r.result.validation?.cpcv; return c ? `${num(c.sharpe_mean)} / ${num(c.sharpe_min)}` : '—'; }],
    ['Capacity', (r) => (r.result.capacity?.capacity ? usd(r.result.capacity.capacity) : '—')],
    ['Ex-ante volatility', (r) => pct(r.result.risk?.vol)], ['Account', (r) => r.result.account_currency ?? 'USD'],
    ['Record', (r) => r.result.provenance?.record_type ?? '—'], ['Engine', (r) => r.result.provenance?.engine_version ?? '—'],
    ['Code hash', (r) => r.result.provenance?.code_hash ?? '—'], ['Seed', (r) => String(r.result.provenance?.seed ?? '—')], ['Parameters', (r) => JSON.stringify(r.result.optimisation?.params ?? r.result.provenance?.params ?? {})],
  ];
  // cost settings that differ between the runs
  const costKeys = Array.from(new Set(runs.flatMap((r) => Object.keys(r.result.provenance?.costs ?? {}))));
  const diffCosts = costKeys.filter((k) => new Set(stat((r) => JSON.stringify(r.result.provenance?.costs?.[k]))).size > 1);
  return (
    <div className="p-3 bg-surface-1 border border-border space-y-3 text-[11px]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-text-primary">Comparison</span>
        <Pills label="Comparison period" value={mode} onChange={setMode} options={[['common', 'Common period'], ['native', 'Native periods']] as const} />
        <span className="text-text-tertiary">{cmpr.start} → {cmpr.end}{common ? ` · ${cmpr.jointDates.length} shared dates` : ''}</span>
        {common && <span className="inline-flex items-center gap-1">
          <label className="text-text-tertiary">from <input type="date" aria-label="Comparison from" value={range.from} onChange={(e) => setRange({ ...range, from: e.target.value })} className="bg-surface-1 border border-border px-1" /></label>
          <label className="text-text-tertiary">to <input type="date" aria-label="Comparison to" value={range.to} onChange={(e) => setRange({ ...range, to: e.target.value })} className="bg-surface-1 border border-border px-1" /></label>
          {(range.from || range.to) && <button className="underline text-text-tertiary" onClick={() => setRange({ from: '', to: '' })}>whole common period</button>}
        </span>}
        <button className="ml-auto px-2 py-0.5 border border-border hover:border-bloomberg" onClick={() => download(`comparison-${mode}.csv`, toCsv(inputs, cmpr), 'text/csv')}>Export CSV</button>
        <button className="px-2 py-0.5 border border-border hover:border-bloomberg" onClick={() => download(`comparison-${mode}.json`, toJson(inputs, cmpr), 'application/json')}>Export JSON</button>
      </div>
      {cmpr.reason && <div role="status" className={cn('px-2 py-1 border', cmpr.status === 'ok' ? 'border-amber/40 text-amber' : 'border-red/40 text-red')}>{cmpr.reason}</div>}
      {cmpr.warnings.length > 0 && <ul className="list-disc pl-4 text-amber space-y-0.5" aria-label="Compatibility warnings">{cmpr.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      {cmpr.status !== 'no_overlap' && <div>
        <div className="text-[10px] uppercase tracking-wide text-text-tertiary mb-1">{common ? 'Growth of 1 from the common start — net of costs; gaps are unknown returns (the level after a gap chains observed intervals only)' : 'Growth of 1, each run over its own period — not comparable'}</div>
        <div className="workspace-chart"><LineChart rows={rows} x="date" height={240} log baseline={1} controls={false} fmt={(v) => `${fixedDp(v, 2)}×`}
          lines={runs.map((r, k) => ({ key: `r${k}`, label: `#${r.id} ${r.label}`, color: CATEGORICAL[k] }))} /></div>
        {common && <>
          <div className="text-[10px] uppercase tracking-wide text-text-tertiary mt-2 mb-1">Drawdown — same period and dates as the growth chart; unknown after a missing return</div>
          <div className="workspace-chart"><LineChart rows={rows} x="date" height={130} controls={false} baseline={0} fmt={(v) => `${fixedDp(v * 100, 1)}%`}
            lines={runs.map((r, k) => ({ key: `dd${k}`, label: `#${r.id} ${r.label}`, color: CATEGORICAL[k] }))} /></div>
          <div className="flex flex-wrap items-center gap-2 mt-2">
            <span className="text-[10px] uppercase tracking-wide text-text-tertiary">Rolling volatility (annualised) — window</span>
            <Pills label="Rolling window" value={String(win) as '21' | '63' | '126' | '252'} onChange={(v) => setWin(Number(v))}
              options={[['21', '21 obs'], ['63', '63 obs'], ['126', '126 obs'], ['252', '252 obs']] as const} />
            <span className="text-text-tertiary">{roll.length ? `${roll.length} points, each from ${win} aligned intervals (all must be known)` : `needs at least ${win} shared dates`}</span>
          </div>
          {roll.length > 0 && <div className="workspace-chart"><LineChart rows={roll} x="date" height={130} controls={false} fmt={(v) => `${fixedDp(v * 100, 1)}%`}
            lines={runs.map((r, k) => ({ key: `vol${k}`, label: `#${r.id} ${r.label}`, color: CATEGORICAL[k] }))} /></div>}
        </>}
      </div>}
      <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label="Scrollable data table"><table className="w-full font-mono">
        <thead className="text-text-tertiary"><tr><th className="text-left font-normal px-1.5" />{runs.map((r, k) => <th key={r.id} className="text-right font-normal px-1.5" style={{ color: CATEGORICAL[k] }}>#{r.id} {r.label}</th>)}</tr></thead>
        <tbody>
          {metricRows.map(([l, f]) => {
            const vals = stat(f);
            const differs = new Set(vals).size > 1;
            return (<tr key={l} className="border-t border-border-subtle"><td className="font-sans px-1.5 text-text-secondary">{l}</td>
              {vals.map((v, k) => <td key={k} className={cn('text-right px-1.5 break-all', differs && ['Engine', 'Code hash', 'Parameters', 'Account'].includes(l) && 'text-amber')}>{v}</td>)}</tr>);
          })}
          {diffCosts.map((k) => (
            <tr key={k} className="border-t border-border-subtle"><td className="font-sans px-1.5 text-amber">cost: {k}</td>
              {runs.map((r) => <td key={r.id} className="text-right px-1.5 text-amber">{String(r.result.provenance?.costs?.[k] ?? '—')}</td>)}</tr>))}
        </tbody>
      </table></div>
      <details className="text-text-tertiary"><summary className="cursor-pointer">Methodology</summary>
        <ul className="list-disc pl-4 mt-1 space-y-0.5">{cmpr.methodology.map((m) => <li key={m}>{m}</li>)}</ul></details>
      <div className="text-text-tertiary">Amber rows differ between runs.</div>
    </div>
  );
}
