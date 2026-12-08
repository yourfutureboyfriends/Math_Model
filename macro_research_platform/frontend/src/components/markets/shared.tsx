import { DataInspector } from './DataInspector';
import { type SourceMeta } from './dataEvidence';
// Shared bits for the Markets mode: data hook, number formats that respect the instrument
// (FX/crypto precision, currency), change colouring, compact market caps.
import { type ReactNode, useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import { MiniChart } from '@/components/charts/MiniChart';
import { NOT_APPLICABLE, Registry, RequestMeta, SourceCtx, fmtPct } from '@/components/markets/shared.lib';

export function SourceScope({ children }: { children: ReactNode }) {
  const reg = useMemo<Registry>(() => {
    const m = new Map<number, SourceMeta>(), requests=new Map<number,RequestMeta>(), subs = new Set<() => void>();
    return { request:(id,meta)=>{if(meta)requests.set(id,meta);else requests.delete(id);subs.forEach(f=>f());},requests:()=>[...requests.values()],set: (id, meta) => { if (meta) m.set(id, meta); else m.delete(id); subs.forEach((f) => f()); },
             subscribe: (fn) => { subs.add(fn); return () => { subs.delete(fn); }; }, all: () => [...m.values()] };
  }, []);
  return <SourceCtx.Provider value={reg}>{children}</SourceCtx.Provider>;
}

/** A thin strip naming the data behind the screen: source, live / delayed, as-of date, refreshing. */
const ago = (t: number) => { const s = Math.max(0, Math.round((Date.now() - t) / 1000)); return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`; };

export function SourcesBar({ className, extra }: { className?: string; extra?: React.ReactNode }) {
  const reg = useContext(SourceCtx);
  const [, bump] = useState(0);
  const [online,setOnline]=useState(()=>navigator.onLine);
  useEffect(()=>{const update=()=>setOnline(navigator.onLine);window.addEventListener('online',update);window.addEventListener('offline',update);return()=>{window.removeEventListener('online',update);window.removeEventListener('offline',update);};},[]);
  useEffect(() => (reg ? reg.subscribe(() => bump((x) => x + 1)) : undefined), [reg]);
  useEffect(() => { const t = setInterval(() => {if(!document.hidden)bump((x) => x + 1);}, 10000); return () => clearInterval(t); }, []);   // "updated Ns ago" ticks
  if (!reg) return null;
  const seen = new Map<string, SourceMeta>();
  for (const m of reg.all()) {
    const k = m.source.split(/[(;—]/)[0].trim();
    const prev = seen.get(k);
    seen.set(k, prev ? { ...prev, stale: prev.stale || m.stale, delay: prev.delay ?? m.delay, asOf: prev.asOf ?? m.asOf,
                         fetchedAt: Math.max(prev.fetchedAt ?? 0, m.fetchedAt ?? 0) } : { ...m, source: k });
  }
  const items = [...seen.values()].slice(0, 6);
  const evidence=reg.all(), undocumented=evidence.filter(m=>!m.supplied).length, undated=evidence.filter(m=>!m.asOf).length, stale=evidence.filter(m=>m.stale).length;
  const requests=reg.requests(),failed=requests.filter(r=>r.error),busy=requests.some(r=>r.loading||r.refreshing);
  if(!items.length&&!requests.length)return null;
  const retry=()=>{for(const r of failed.length?failed:requests)r.retry();};
  return (
    <div className={cn('flex flex-wrap items-center gap-1.5 text-[10px] text-text-tertiary', className)} aria-label="Data sources for this screen">
      <span className="uppercase tracking-wider">Data</span>
      {!online&&<span role="status" className="text-amber">Offline · displayed values may be saved; reconnect and retry feeds.</span>}
      {failed.length>0&&<span role="status" className="text-amber" title={failed.map(r=>r.error).join(' · ')}>{failed.length} source{failed.length===1?'':'s'} unavailable · displayed values may be older</span>}
      {busy&&<span className="text-text-secondary" role="status">Refreshing…</span>}
      {!busy&&!failed.length&&requests.length>0&&<span>{requests.filter(r=>r.updatedAt).length}/{requests.length} feeds loaded</span>}
      <button type="button" disabled={busy&&!failed.length} onClick={retry} className="mkt-data-refresh" title={failed.length?'Retry unavailable feeds':'Refresh data without resetting inputs'}>{failed.length?'Retry feeds':'Refresh data'}</button>
      <details className="mkt-source-details rounded-full open:basis-full open:rounded-lg border border-border-subtle open:border-border bg-surface-1/60 open:bg-surface-1 px-2 py-0.5 open:px-3 open:py-2">
        <summary className="cursor-pointer text-text-secondary">Source details & freshness · {evidence.length} datasets{stale>0 ? ` · ${stale} stale` : ''}{undocumented>0 ? ` · ${undocumented} without provider metadata` : ''}{undated>0 ? ` · ${undated} undated` : ''}</summary>
        <div className="overflow-x-auto mt-2"><table className="w-full text-left text-[10px]">
          <thead><tr><th>Provider</th><th>Data date</th><th>Retrieved</th><th>Status</th><th>Coverage / methodology</th></tr></thead>
          <tbody>{reg.all().map((m,i) => <tr key={i} className="border-t border-border-subtle">
            <td className="py-2 pr-3">{m.source}</td><td className="pr-3">{m.asOf ?? 'Not supplied'}{m.dateBasis && <span className="block text-text-tertiary">{m.dateBasis.replace(/_/g,' ')}</span>}</td>
            <td className="pr-3">{m.fetchedAt ? new Date(m.fetchedAt).toLocaleString() : 'Unknown'}</td>
            <td>{m.stale ? 'Saved / stale' : m.delay === 0 ? 'Provider reports live' : m.delay != null ? `${m.delay} min delayed` : 'Delay not supplied'}</td><td className="max-w-lg py-2">{[m.coverage,m.note].filter(Boolean).join(' · ') || 'Not supplied'}</td>
          </tr>)}</tbody></table></div>
        {!reg.all().length && <p>No provider metadata supplied yet.</p>}
        <p className="mt-2">Retrieval time is when this app received a response, not when the underlying figures changed. Missing dates or delay information do not imply live data. Currency and units follow individual field labels.</p>
        <div className="mt-2 flex flex-wrap gap-2">{[...new Map(requests.map(r => [r.url, r] as const)).values()].map(r => <a key={r.url} href={r.url} target="_blank" rel="noopener noreferrer" className="text-bloomberg underline">Inspect response: {r.url.split('?')[0]}</a>)}</div>
      </details>
      <DataInspector datasets={evidence}/>
      {extra}
      {items.map((m) => (
        <span key={m.source} className="mkt-source-inline-pill inline-flex items-center gap-1 px-2 py-0.5 border border-border-subtle rounded-full bg-surface-1/60" title={m.source}>
          <span className={cn('w-1.5 h-1.5 rounded-full', m.stale ? 'bg-amber' : m.delay === 0 ? 'live-dot-tick' : 'bg-text-tertiary')} />
          <span className="truncate max-w-[16rem] text-text-secondary">{m.source}</span>
          {m.stale ? <span className="text-amber">· saved / stale copy</span>
            : m.delay === 0 ? <span className="text-green">· provider reports live</span>
            : m.delay ? <span>· {m.delay}-min delayed</span>
            : m.asOf ? <span>· as of {m.asOf}</span> : null}
          {m.fetchedAt ? <span className="tabular-nums text-text-tertiary">· received {ago(m.fetchedAt)}</span> : null}
        </span>))}
    </div>
  );
}

export function Chg({ v, d = 2, className }: { v: number | null | undefined; d?: number; className?: string }) {
  return <span className={cn('font-mono tabular-nums', v == null ? 'text-text-tertiary' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary', className)}>{fmtPct(v, d)}</span>;
}

export function Spark({ values, w = 72, h = 20 }: { values?: number[]; w?: number; h?: number }) {
  // ECharts sparkline (SVG renderer, starts when visible); a near-flat series such as a peg stays grey and unstretched
  return <MiniChart values={values} width={w} height={h} />;
}

export function Panel({ title, right, children, className }: { title?: string; right?: React.ReactNode; children: React.ReactNode; className?: string }) {
  const [collapsed,setCollapsed]=useState(false);const id=useId();
  return (
    <section data-panel-title={title} className={cn('mkt-panel bg-surface-1 border border-border', className)}>
      {(title || right) && (
        <div className="panel-hdr flex items-center justify-between gap-2 px-3 py-1.5 border-b border-border-subtle">
          {title&&<h2 className="text-[10px] uppercase tracking-wider text-text-tertiary">{title}</h2>}
          <div className="ml-auto flex items-center gap-2">{right}{title&&<button type="button" className="mkt-panel-collapse" aria-label={`${collapsed?'Expand':'Collapse'} ${title}`} aria-expanded={!collapsed} aria-controls={id} onClick={()=>setCollapsed(v=>!v)}>{collapsed?'+':'−'}</button>}</div>
        </div>
      )}
      <div id={id} hidden={collapsed} className="mkt-panel-body p-3">{children}</div>
    </section>
  );
}

/** Loading placeholder: a shimmering skeleton with the label, so a screen never looks blank. */
export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="p-3 space-y-2" role="status" aria-live="polite">
      <div className="flex items-center gap-2 text-2xs text-text-tertiary">
        <span className="inline-block w-3 h-3 rounded-full border-2 border-bloomberg/30 border-t-bloomberg animate-spin" />{label}
      </div>
      <div className="mkt-skeleton h-2.5 w-3/4" /><div className="mkt-skeleton h-2.5 w-1/2" /><div className="mkt-skeleton h-2.5 w-2/3" />
    </div>
  );
}

export function ErrorBox({ msg,onRetry }: { msg: string | null;onRetry?:()=>void }) {
  if (msg && NOT_APPLICABLE.has(msg)) {
    return (
      <div className="flex items-start gap-2 px-3 py-2 rounded-md border border-border bg-surface-1 text-xs text-text-secondary" role="status">
        <svg viewBox="0 0 16 16" className="w-3.5 h-3.5 mt-0.5 shrink-0 text-text-tertiary" fill="currentColor" aria-hidden="true"><path d="M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13Zm-.75 3h1.5V6h-1.5V4.5Zm0 3h1.5v4h-1.5v-4Z" /></svg>
        <span>{msg}</span>
      </div>);
  }
  return msg ? (
    <div className="flex items-start gap-2 px-3 py-2 rounded-md border border-red/35 bg-red/[0.06] text-xs text-red" role="alert">
      <svg viewBox="0 0 16 16" className="w-3.5 h-3.5 mt-0.5 shrink-0" fill="currentColor" aria-hidden="true"><path d="M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13Zm-.75 3.5h1.5v4.5h-1.5V5Zm0 5.5h1.5V12h-1.5v-1.5Z" /></svg>
      <span className="flex-1">{msg}</span>{onRetry&&<button type="button" onClick={onRetry} className="underline shrink-0">Retry</button>}
    </div>) : null;
}

/** A value that flashes green/red for a moment when it ticks up/down (terminal monitors). */
export function Flash({ value, children, className }: { value: number | null | undefined; children: React.ReactNode; className?: string }) {
  const prev = useRef<number | null | undefined>(value);
  const [cls, setCls] = useState('');
  const [n, setN] = useState(0);
  useEffect(() => {
    if (value != null && prev.current != null && value !== prev.current) {
      setCls(value > prev.current ? 'flash-up' : 'flash-down');
      setN((k) => k + 1);                       // restart the animation on every tick
    }
    prev.current = value;
  }, [value]);
  return <span key={n} className={cn(cls, className)}>{children}</span>;
}

/** A plain data summary; callers provide the unit and meaning rather than inferring an investment signal. */
export function MarketStatCard({label,value,note}:{label:string;value:ReactNode;note?:ReactNode}){
 return <div className="mkt-stat-card"><div className="mkt-stat-label">{label}</div><div className="mkt-stat-value">{value}</div>{note&&<div className="mkt-stat-note">{note}</div>}</div>;
}
export function EmptyState({title,detail}:{title:string;detail:string}){
 return <div className="mkt-empty-state" role="status"><span aria-hidden>⌕</span><h3>{title}</h3><p>{detail}</p></div>;
}
