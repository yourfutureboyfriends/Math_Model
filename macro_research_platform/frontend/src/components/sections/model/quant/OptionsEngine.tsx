/**
 * Options decision engine — paper and research only. Import a configuration exported from Options research,
 * have a PM or risk reviewer approve it for paper against its validation evidence, run research/paper books one
 * snapshot at a time, stop a book, read its audit log, and replay history. Live execution does not exist.
 * Reads /api/v1/quant/options-engine/* (api/routers/options_engine.py, api/quant/optengine).
 */
import { useCallback, useEffect, useState } from 'react';
import { Ban, BookOpen, Loader2, Octagon, Play, RefreshCw, ShieldCheck, Upload } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuth } from '@/context/AuthContext.lib';
import { LineChart } from '@/components/ui/LineChart';
import { CATEGORICAL } from '@/lib/chartPalette';
import { ErrorNote, Field, Pills, inputCls } from './shared';
import { pct } from '@/lib/format';
import { num } from './shared.lib';
import { spct } from './shared.lib';
import { usd } from './shared.lib';
import { api } from './shared.lib';
import { errorMessage } from '@/lib/errors';
import { rawField } from '@/components/sections/model/quant/OptionsEngine.lib';
import type { OptEngineBook, OptEngineConfig, OptEngineConfigRow, OptEngineEvent, OptEngineMeta, OptEngineReplay, OptEngineTick } from '@/types/quant/optengine';

const BASE = '/api/v1/quant/options-engine';
type View = 'configs' | 'books' | 'backtest';

const STATUS: Record<string, string> = {
  approved: 'text-green border-green/40', research: 'text-text-tertiary border-border', revoked: 'text-red border-red/40',
  paper: 'text-bloomberg border-bloomberg/40', stopped: 'text-red border-red/40',
};
const Badge = ({ s }: { s: string }) => <span className={cn('px-1.5 py-0.5 border text-[10px] uppercase tracking-wide', STATUS[s] ?? STATUS.research)}>{s}</span>;
const short = (id?: string) => (id ? `${id.slice(0, 10)}…` : '—');
const btn = 'inline-flex items-center gap-1 px-2 py-1 text-2xs border border-border hover:border-bloomberg disabled:opacity-40';
const primary = 'inline-flex items-center gap-1 px-2 py-1 text-2xs bg-bloomberg text-bg disabled:opacity-40';

function parse(text: string): unknown {
  try { return JSON.parse(text); } catch (e) { throw new Error(`Not valid JSON: ${errorMessage(e)}`); }
}

/** POST a body whose `field` is pasted JSON, sent as typed rather than re-serialised. */
async function postRaw<T>(url: string, field: string, text: string, rest: Record<string, unknown> = {}): Promise<T> {
  parse(text);                                                            // a clear error for malformed JSON
  const head = JSON.stringify(rest).slice(1, -1);
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: `{${head}${head ? ',' : ''}"${field}":${text}}` });
  const j: unknown = await r.json().catch(() => ({}));
  const detail = (j as { detail?: unknown } | null)?.detail;
  if (!r.ok) throw new Error(typeof detail === 'string' ? detail : `HTTP ${r.status}`);
  return j as T;
}

export function OptionsEngine() {
  const { user } = useAuth();
  const role = user?.role ?? '';
  const canReview = ['pm', 'risk', 'admin'].includes(role);
  const canTrade = ['quant', 'pm', 'risk', 'admin'].includes(role);
  const [meta, setMeta] = useState<OptEngineMeta | null>(null);
  const [configs, setConfigs] = useState<OptEngineConfigRow[] | null>(null);
  const [books, setBooks] = useState<OptEngineBook[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [view, setView] = useState<View>('configs');

  const load = useCallback(() => {
    setErr(null);
    api<{ configs: OptEngineConfigRow[] }>(`${BASE}/configs`).then((j) => setConfigs(j.configs)).catch((e: Error) => setErr(e.message));
    api<{ books: OptEngineBook[] }>(`${BASE}/books`).then((j) => setBooks(j.books)).catch((e: Error) => setErr(e.message));
  }, []);
  useEffect(() => { api<OptEngineMeta>(`${BASE}/meta`).then(setMeta).catch((e: Error) => setErr(e.message)); load(); }, [load]);

  return (
    <div className="space-y-3">
      <div className="p-3 bg-surface-1 border border-border space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <ShieldCheck className="w-3.5 h-3.5 text-bloomberg" />
          <span className="text-xs font-semibold">Options decision engine</span>
          <span className="text-[10px] px-1.5 py-0.5 border border-amber/40 text-amber uppercase tracking-wide">paper &amp; research only · live execution disabled</span>
          <button onClick={load} className={cn(btn, 'ml-auto')} aria-label="Refresh"><RefreshCw className="w-3 h-3" />Refresh</button>
        </div>
        <div className="text-[10px] text-text-tertiary">
          A configuration starts as research. Paper books need a PM or risk approval backed by Quant Lab validation evidence (a validated
          forecast, observed quotes only, a validation period after training). Every decision is written to an append-only audit log.
          {meta && !meta.historical_chains_available_from_free_data && ' Free data has no historical option chains: replays need the chain snapshots you supply.'}
        </div>
      </div>
      <ErrorNote msg={err} />
      <Pills label="Engine view" value={view} onChange={setView}
        options={[['configs', `Configurations${configs ? ` (${configs.length})` : ''}`], ['books', `Books${books ? ` (${books.length})` : ''}`], ['backtest', 'Historical replay']] as const} />
      {view === 'configs' && <Configs rows={configs} meta={meta} canReview={canReview} canTrade={canTrade} reload={load} onBook={() => { load(); setView('books'); }} />}
      {view === 'books' && <Books rows={books} canReview={canReview} canTrade={canTrade} reload={load} />}
      {view === 'backtest' && <Backtest configs={configs ?? []} onDone={load} />}
    </div>
  );
}

// ── configurations ───────────────────────────────────────────────────────────
interface Access { canReview: boolean; canTrade: boolean; reload: () => void }

function Configs({ rows, meta, canReview, canTrade, reload, onBook }: Access & { rows: OptEngineConfigRow[] | null; meta: OptEngineMeta | null; onBook: () => void }) {
  const [paste, setPaste] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const importExport = async (text: string) => {
    setBusy(true); setErr(null);
    try { const r = await postRaw<OptEngineConfig>(`${BASE}/configs`, 'export', text); setPaste(''); setOpen(r.config_id); reload(); }
    catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };

  return (
    <div className="space-y-3">
      <div className="p-3 bg-surface-1 border border-border space-y-2">
        <div className="text-xs font-semibold">Import a configuration</div>
        <div className="text-[10px] text-text-tertiary">Paste an export from Options research → Configurations (schema <span className="font-mono">optengine.quantlab.v1</span>), or start from the engine defaults (unvalidated forecast — research books only).</div>
        <textarea value={paste} onChange={(e) => setPaste(e.target.value)} rows={4} placeholder='{"schema": "optengine.quantlab.v1", "config": {...}}'
          className={cn(inputCls, 'resize-y')} aria-label="Configuration export JSON" />
        <div className="flex flex-wrap gap-2">
          <button disabled={busy || !paste.trim()} className={primary} onClick={() => importExport(paste.trim())}>
            <Upload className="w-3 h-3" />Import pasted export</button>
          <button disabled={busy || !meta?.defaults} className={btn} onClick={async () => {
            try { const raw = rawField(await (await fetch(`${BASE}/meta`)).text(), 'defaults'); if (!raw) throw new Error('No defaults in /meta'); importExport(raw); }
            catch (e) { setErr(errorMessage(e)); }
          }}>Import engine defaults</button>
          {busy && <Loader2 className="w-3 h-3 animate-spin self-center" />}
        </div>
        <ErrorNote msg={err} />
      </div>
      {!rows ? <div className="text-2xs text-text-tertiary">Loading…</div>
        : !rows.length ? <div className="text-2xs text-text-tertiary">No configurations yet.</div>
        : rows.map((c) => (
          <div key={c.config_id} className="bg-surface-1 border border-border">
            <button className="w-full flex flex-wrap items-center gap-2 p-2 text-2xs text-left hover:bg-surface-2/50" onClick={() => setOpen(open === c.config_id ? null : c.config_id)}
              aria-expanded={open === c.config_id}>
              <Badge s={c.status} />
              <span className="font-mono text-text-primary" title={c.config_id}>{short(c.config_id)}</span>
              <span className="text-text-secondary">{c.strategies.join(', ') || 'no strategies enabled'}</span>
              <span className={c.forecast_validated ? 'text-green' : 'text-amber'}>{c.forecast_validated ? 'forecast validated' : 'forecast not validated'}</span>
              <span className="ml-auto text-text-tertiary">{c.owner} · {String(c.created_at).slice(0, 10)}{c.approved_by && ` · approved by ${c.approved_by}`}</span>
            </button>
            {open === c.config_id && <ConfigDetail c={c} canReview={canReview} canTrade={canTrade} reload={reload} onBook={onBook} />}
          </div>))}
    </div>
  );
}

function ConfigDetail({ c, canReview, canTrade, reload, onBook }: Access & { c: OptEngineConfigRow; onBook: () => void }) {
  const [full, setFull] = useState<OptEngineConfig | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ev, setEv] = useState({ run_id: '', validation_id: '', validation_end: '', reviewed_by: '' });
  const [ack, setAck] = useState(false);
  const [reason, setReason] = useState('');
  const [capital, setCapital] = useState('1000000');
  const [mode, setMode] = useState<'research' | 'paper'>('research');

  useEffect(() => { api<OptEngineConfig>(`${BASE}/configs/${c.config_id}`).then((r) => {
    setFull(r);
    setEv((v) => ({ ...v, validation_id: r.config?.forecast?.validation_id ?? '' }));
  }).catch((e: Error) => setErr(e.message)); }, [c.config_id]);

  const act = (p: Promise<unknown>, after?: () => void) => { setErr(null); p.then(() => { reload(); after?.(); }).catch((e: Error) => setErr(e.message)); };
  const approve = () => act(api(`${BASE}/configs/${c.config_id}/approve`, { json: { acknowledge: ack, evidence: { ...ev, config_id: c.config_id } } }));
  const revoke = () => act(api(`${BASE}/configs/${c.config_id}/revoke`, { json: { reason } }));
  const book = () => act(api(`${BASE}/books`, { json: { config_id: c.config_id, capital: Number(capital), mode } }), onBook);

  return (
    <div className="border-t border-border p-3 space-y-3 text-2xs">
      <ErrorNote msg={err} />
      {c.status === 'research' && canReview && (
        <div className="space-y-2">
          <div className="text-xs font-semibold">Approve for paper</div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
            <Field label="Quant Lab run id"><input className={inputCls} value={ev.run_id} onChange={(e) => setEv({ ...ev, run_id: e.target.value })} /></Field>
            <Field label="Validation id" hint="Must match the configuration's forecast validation id"><input className={inputCls} value={ev.validation_id} onChange={(e) => setEv({ ...ev, validation_id: e.target.value })} /></Field>
            <Field label="Validation end" hint="After training ends, before today"><input type="date" className={inputCls} value={ev.validation_end} onChange={(e) => setEv({ ...ev, validation_end: e.target.value })} /></Field>
            <Field label="Reviewed by"><input className={inputCls} value={ev.reviewed_by} onChange={(e) => setEv({ ...ev, reviewed_by: e.target.value })} /></Field>
          </div>
          <label className="flex items-center gap-2"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            I have reviewed the validation evidence and approve this exact configuration hash for paper trading only.</label>
          <button className={primary} disabled={!ack || !ev.run_id || !ev.reviewed_by || !ev.validation_end} onClick={approve}><ShieldCheck className="w-3 h-3" />Approve</button>
        </div>)}
      {c.status === 'approved' && canReview && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Revocation reason" className="flex-1 min-w-[200px]"><input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <button className={cn(btn, 'hover:border-red')} disabled={!reason.trim()} onClick={revoke}><Ban className="w-3 h-3" />Revoke</button>
        </div>)}
      {c.status !== 'revoked' && canTrade && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Capital"><input className={inputCls} inputMode="numeric" value={capital} onChange={(e) => setCapital(e.target.value)} /></Field>
          <Pills label="Book mode" value={mode} onChange={setMode} options={[['research', 'Research'], ['paper', 'Paper']] as const} />
          <button className={primary} disabled={!(Number(capital) > 0) || (mode === 'paper' && c.status !== 'approved')} onClick={book}><BookOpen className="w-3 h-3" />Open book</button>
          {mode === 'paper' && c.status !== 'approved' && <span className="text-amber">Paper needs an approved configuration.</span>}
        </div>)}
      {full?.evidence && <div className="text-text-tertiary">Evidence: <span className="font-mono">{JSON.stringify(full.evidence)}</span></div>}
      {full && (
        <details><summary className="cursor-pointer text-text-tertiary">Full configuration</summary>
          <pre className="mt-1 max-h-72 overflow-auto bg-surface-2/40 p-2 font-mono text-[10px]">{JSON.stringify(full.config, null, 2)}</pre></details>)}
    </div>
  );
}

// ── books ────────────────────────────────────────────────────────────────────
function Books({ rows, canReview, canTrade, reload }: Access & { rows: OptEngineBook[] | null }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!rows) return <div className="text-2xs text-text-tertiary">Loading…</div>;
  if (!rows.length) return <div className="text-2xs text-text-tertiary">No books yet — open one from a configuration.</div>;
  return (
    <div className="space-y-2">
      {rows.map((b) => {
        const ret = b.capital ? b.nav / b.capital - 1 : null;
        const dd = b.peak_nav ? b.nav / b.peak_nav - 1 : null;
        return (
          <div key={b.id} className="bg-surface-1 border border-border">
            <button className="w-full flex flex-wrap items-center gap-3 p-2 text-2xs text-left hover:bg-surface-2/50" onClick={() => setOpen(open === b.id ? null : b.id)} aria-expanded={open === b.id}>
              <Badge s={b.stopped ? 'stopped' : b.mode} />
              <span className="font-mono text-text-primary">{short(b.id)}</span>
              <span>NAV <span className="font-mono">{usd(b.nav)}</span> <span className={ret === null ? '' : ret >= 0 ? 'text-green' : 'text-red'}>{spct(ret, 2)}</span></span>
              <span className="text-text-tertiary">drawdown <span className="font-mono">{pct(dd, 1)}</span></span>
              <span className="text-text-tertiary">{b.positions} positions · {b.pending} pending · {b.events} events</span>
              <span className="ml-auto text-text-tertiary">config {short(b.config_id)} · last {b.last_asof ? String(b.last_asof).slice(0, 16).replace('T', ' ') : 'never'}</span>
            </button>
            {open === b.id && <BookDetail b={b} canReview={canReview} canTrade={canTrade} reload={reload} />}
          </div>);
      })}
    </div>
  );
}

function BookDetail({ b, canReview, canTrade, reload }: Access & { b: OptEngineBook }) {
  const [events, setEvents] = useState<OptEngineEvent[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tick, setTick] = useState('');
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<OptEngineTick | null>(null);
  const [reason, setReason] = useState('');
  const [ack, setAck] = useState(false);

  const loadEvents = useCallback(() => api<{ events: OptEngineEvent[] }>(`${BASE}/books/${b.id}/events?limit=200`).then((j) => setEvents(j.events)).catch((e: Error) => setErr(e.message)), [b.id]);
  useEffect(() => { loadEvents(); }, [loadEvents, b.revision]);

  const runTick = async () => {
    setBusy(true); setErr(null);
    try { const r = await postRaw<OptEngineTick>(`${BASE}/books/${b.id}/tick`, 'data', tick.trim()); setLast(r); reload(); }
    catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const stop = () => { setErr(null); api(`${BASE}/books/${b.id}/stop`, { json: { reason, acknowledge: ack } }).then(reload).catch((e: Error) => setErr(e.message)); };

  return (
    <div className="border-t border-border p-3 space-y-3 text-2xs">
      <ErrorNote msg={err} />
      {b.stopped && <div className="text-red">Stopped: {b.stop_reason}</div>}
      {!b.stopped && canTrade && (
        <div className="space-y-1">
          <div className="text-xs font-semibold">Advance one decision snapshot</div>
          <div className="text-[10px] text-text-tertiary">Paste a Quant Lab provider payload with <span className="font-mono">history</span> and exactly one entry in <span className="font-mono">snapshots</span>, later than the book's last decision{b.mode === 'paper' ? ' and not in the future' : ''}.</div>
          <textarea value={tick} onChange={(e) => setTick(e.target.value)} rows={4} className={cn(inputCls, 'resize-y')} aria-label="Snapshot payload JSON" />
          <button className={primary} disabled={busy || !tick.trim()} onClick={runTick}>{busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3" />}Run tick</button>
          {last && <div className="font-mono text-text-secondary">status {last.status ?? '—'} · NAV {usd(last.nav)} · {last.events?.length ?? 0} events</div>}
        </div>)}
      {!b.stopped && canReview && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Emergency stop reason" className="flex-1 min-w-[200px]"><input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <label className="flex items-center gap-1"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />cancel pending orders and stop</label>
          <button className={cn(btn, 'hover:border-red text-red')} disabled={!reason.trim() || !ack} onClick={stop}><Octagon className="w-3 h-3" />Stop book</button>
        </div>)}
      <div>
        <div className="text-xs font-semibold mb-1">Audit log</div>
        {!events ? <Loader2 className="w-3 h-3 animate-spin" /> : !events.length ? <div className="text-text-tertiary">No events yet.</div> : (
          <div className="max-h-72 overflow-auto">
            <table className="w-full font-mono">
              <thead><tr className="text-text-tertiary border-b border-border"><th className="text-left px-1.5 py-1 font-normal">#</th><th className="text-left px-1.5 font-normal">as of</th><th className="text-left px-1.5 font-normal">event</th><th className="text-left px-1.5 font-normal">detail</th></tr></thead>
              <tbody>{events.map((e) => {
                const { event, ...rest } = e.event ?? {};
                return (
                  <tr key={e.seq} className="border-b border-border/40 align-top">
                    <td className="px-1.5 py-0.5 text-text-tertiary">{e.seq}</td>
                    <td className="px-1.5 whitespace-nowrap">{String(e.asof).slice(0, 16).replace('T', ' ')}</td>
                    <td className="px-1.5 whitespace-nowrap text-text-primary">{event ?? '—'}</td>
                    <td className="px-1.5 text-text-tertiary break-all">{JSON.stringify(rest).slice(0, 240)}</td>
                  </tr>);
              })}</tbody>
            </table>
          </div>)}
      </div>
    </div>
  );
}

// ── historical replay ────────────────────────────────────────────────────────
function Backtest({ configs, onDone }: { configs: OptEngineConfigRow[]; onDone: () => void }) {
  const [cid, setCid] = useState('');
  const [data, setData] = useState('');
  const [capital, setCapital] = useState('1000000');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<OptEngineReplay | null>(null);
  useEffect(() => { if (!cid && configs.length) setCid(configs[0].config_id); }, [configs, cid]);

  const run = async () => {
    setBusy(true); setErr(null); setRes(null);
    try { setRes(await postRaw<OptEngineReplay>(`${BASE}/backtest`, 'data', data.trim(), { config_id: cid, capital: Number(capital) })); onDone(); }
    catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const nav = (res?.record ?? []).flatMap((r) => (r.nav != null && Number.isFinite(r.nav) ? [{ d: String(r.asof).slice(0, 10), nav: r.nav / Number(capital) }] : []));
  const m = res?.metrics;

  return (
    <div className="space-y-3">
      <div className="p-3 bg-surface-1 border border-border space-y-2 text-2xs">
        <div className="text-[10px] text-text-tertiary">Replays your snapshots through the decision engine as a research book (saved, with its audit log). Runs one at a time, within 4 minutes; larger jobs belong in a local provider run.</div>
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Configuration">
            <select className={inputCls} value={cid} onChange={(e) => setCid(e.target.value)}>
              {!configs.length && <option value="">Import a configuration first</option>}
              {configs.map((c) => <option key={c.config_id} value={c.config_id}>{short(c.config_id)} · {c.status} · {c.strategies.join(', ')}</option>)}
            </select>
          </Field>
          <Field label="Capital"><input className={inputCls} inputMode="numeric" value={capital} onChange={(e) => setCapital(e.target.value)} /></Field>
        </div>
        <textarea value={data} onChange={(e) => setData(e.target.value)} rows={5} className={cn(inputCls, 'resize-y')} placeholder='{"history": {...}, "snapshots": [...]}' aria-label="Replay data JSON" />
        <button className={primary} disabled={busy || !cid || !data.trim() || !(Number(capital) > 0)} onClick={run}>{busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3" />}Replay</button>
      </div>
      <ErrorNote msg={err} />
      {res && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
            {[['CAGR', spct(m?.cagr, 1)], ['Volatility', pct(m?.vol, 1)], ['Sharpe', num(m?.sharpe, 2)], ['Sortino', num(m?.sortino, 2)], ['Max drawdown', pct(m?.max_drawdown, 1)], ['Decisions', String(res.dates?.length ?? 0)]].map(([k, v]) => (
              <div key={k} className="p-2 bg-surface-1 border border-border"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{k}</div><div className="font-mono text-sm text-text-primary">{v}</div></div>))}
          </div>
          {!m && <div className="text-2xs text-amber">No metrics: some snapshots had no NAV (status shown in the record).</div>}
          {nav.length > 1 && <div className="p-3 bg-surface-1 border border-border"><div className="text-xs font-semibold mb-1">Growth of $1</div>
            <div className="workspace-chart"><LineChart rows={nav} x="d" lines={[{ key: 'nav', label: 'Book', color: CATEGORICAL[0] }]} height={220} baseline={1} fmt={(v) => num(v, 3)} /></div></div>}
          <div className="text-[10px] text-text-tertiary">
            Saved as research book <span className="font-mono">{short(res.audit?.book_id)}</span> · {res.audit?.event_count} events{res.audit?.complete ? '' : ` (showing the last ${res.audit?.returned_events})`}
            {res.provenance && ` · ${res.provenance.underlying_universe} underlyings · ${res.provenance.chain_requests} chain requests`}
          </div>
        </div>)}
    </div>
  );
}
