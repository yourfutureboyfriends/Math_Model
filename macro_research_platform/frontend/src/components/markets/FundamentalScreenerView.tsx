// Fundamental screener (FSCR): every US SEC filer ranked on its own filings — growth, margins, returns on capital,
// balance sheet, earnings quality, valuation and momentum — with sector percentiles, presets, saved screens and an
// in-app alert when a stock newly passes a saved screen after the nightly rebuild.
import { useEffect, useMemo, useState } from 'react';
import { Bell, BellOff, Plus, RefreshCw, Trash2, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { call } from './MyTools.lib';
import { errorMessage } from '@/lib/errors';
import { fixedDp } from '@/lib/format';
import { FactorBars } from './FactorProfile';
import {
  FACTOR_SHORT, type FormFilter, type FsMeta, type FsMetric, type FsResult, type FsSaved,
  type FsSpec, columnsFor, fmtMetric, fromSpec, testsSummary, toCsv, toSpec, unitLabel, verdictText,
} from './FundamentalScreener.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const PAGE = 100;

function BuildStatus({ meta, onRebuild }: { meta: FsMeta; onRebuild: () => void }) {
  const s = meta.status;
  const when = s.built_at ? new Date(s.built_at).toLocaleString() : 'never';
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-text-tertiary">
      <span><span className="text-text-secondary">{s.rows.toLocaleString()}</span> companies · built {when} · prices {s.price_date ?? '—'}</span>
      {s.running
        ? <span className="text-amber">Rebuilding: {s.stage}{s.todo ? ` ${s.done.toLocaleString()} / ${s.todo.toLocaleString()}` : ''}…</span>
        : <button onClick={onRebuild} className="inline-flex items-center gap-1 hover:text-bloomberg" title="Re-read companies with new filings and refresh prices (runs nightly)"><RefreshCw size={11} />Rebuild now</button>}
      {s.error && <span className="text-red">Last build failed: {s.error}</span>}
    </div>
  );
}

function FilterRow({ row, metrics, onChange, onRemove }: { row: FormFilter; metrics: FsMetric[]; onChange: (r: FormFilter) => void; onRemove: () => void }) {
  const m = metrics.find((x) => x.key === row.metric);
  const groups = useMemo(() => [...new Set(metrics.map((x) => x.group))], [metrics]);
  const unit = row.mode === 'pct' ? 'pctile' : m ? unitLabel(m.unit) : '';
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select aria-label="Metric" value={row.metric} onChange={(e) => onChange({ ...row, metric: e.target.value })} className={cn(inp, 'min-w-[13rem]')}>
        {groups.map((g) => <optgroup key={g} label={g}>{metrics.filter((x) => x.group === g).map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</optgroup>)}
      </select>
      <div className="flex border border-border text-2xs">
        {(['value', 'pct'] as const).map((k) => (
          <button key={k} onClick={() => onChange({ ...row, mode: k, min: '', max: '' })} title={k === 'pct' ? 'Rank within the company’s sector: 0 = lowest value, 100 = highest' : 'The figure itself'}
            className={cn('px-2 py-1', row.mode === k ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary')}>{k === 'value' ? 'Value' : 'Sector pctile'}</button>))}
      </div>
      <input aria-label="Minimum" placeholder="min" value={row.min} onChange={(e) => onChange({ ...row, min: e.target.value })} className={cn(inp, 'w-24')} />
      <span className="text-text-tertiary text-xs">to</span>
      <input aria-label="Maximum" placeholder="max" value={row.max} onChange={(e) => onChange({ ...row, max: e.target.value })} className={cn(inp, 'w-24')} />
      <span className="text-text-tertiary text-2xs w-10">{unit}</span>
      {m?.better && <span className="text-[10px] text-text-tertiary">{m.better === 'high' ? 'higher is better' : 'lower is better'}</span>}
      <button onClick={onRemove} aria-label="Remove filter" className="text-text-tertiary hover:text-red"><X size={13} /></button>
      {m && <div className="basis-full text-[10px] text-text-tertiary -mt-1">{m.desc}</div>}
    </div>
  );
}

export function FundamentalScreenerView({ onOpen }: { onOpen: (s: string) => void }) {
  const [metaPoll, setMetaPoll] = useState(0);
  const metaQ = useJSON<FsMeta>('/api/v1/mkt/fscreen/meta', metaPoll);
  const meta = metaQ.data;
  const metrics = useMemo(() => meta?.metrics ?? [], [meta?.metrics]);
  const byKey = useMemo(() => new Map(metrics.map((m) => [m.key, m])), [metrics]);
  useEffect(() => { setMetaPoll(meta?.status.running ? 5000 : 0); }, [meta?.status.running]);

  const [rows, setRows] = useState<FormFilter[]>([{ metric: 'market_cap', mode: 'value', min: '1000', max: '' }, { metric: 'roic', mode: 'pct', min: '80', max: '' }]);
  const [sectors, setSectors] = useState<string[]>([]);
  const [sort, setSort] = useState('market_cap');
  const [desc, setDesc] = useState(true);
  const [exFin, setExFin] = useState(false);
  const [applied, setApplied] = useState<FsSpec | null>(null);
  const [offset, setOffset] = useState(0);
  const [formError, setFormError] = useState<string | null>(null);
  const [activeSaved, setActiveSaved] = useState<FsSaved | null>(null);

  const run = (next?: { rows?: FormFilter[]; sectors?: string[]; sort?: string; desc?: boolean; exFin?: boolean }) => {
    const r = next?.rows ?? rows;
    const { spec, error } = toSpec(r, metrics, { sectors: next?.sectors ?? sectors, sort: next?.sort ?? sort, desc: next?.desc ?? desc, exclude_financials: next?.exFin ?? exFin });
    setFormError(error ?? null);
    if (spec) { setApplied(spec); setOffset(0); }
  };
  useEffect(() => { if (metrics.length && !applied) run(); }, [metrics.length]); // eslint-disable-line react-hooks/exhaustive-deps -- first run once the catalogue loads

  const url = applied && meta?.status.rows ? `/api/v1/mkt/fscreen?${new URLSearchParams({ spec: JSON.stringify(applied), limit: String(PAGE), offset: String(offset) })}` : null;
  const res = useJSON<FsResult>(url);
  const data = res.data;

  const savedQ = useJSON<{ screens: FsSaved[] }>('/api/v1/mkt/fscreen/saved');
  const saved = savedQ.data?.screens ?? [];
  const [busy, setBusy] = useState<string | null>(null);
  const act = async (label: string, fn: () => Promise<unknown>) => {
    setBusy(label);
    try { await fn(); savedQ.retry(); } catch (e) { setFormError(errorMessage(e)); } finally { setBusy(null); }
  };

  const load = (spec: Partial<FsSpec>, from?: FsSaved) => {
    const r = fromSpec(spec, metrics);
    setRows(r); setSectors(spec.sectors ?? []); setSort(spec.sort ?? 'market_cap'); setDesc(spec.desc ?? true); setExFin(!!spec.exclude_financials);
    setActiveSaved(from ?? null);
    run({ rows: r, sectors: spec.sectors ?? [], sort: spec.sort ?? 'market_cap', desc: spec.desc ?? true, exFin: !!spec.exclude_financials });
  };
  const saveScreen = () => {
    if (!applied) return;
    const name = window.prompt('Name this screen', activeSaved?.name ?? '')?.trim();
    if (!name) return;
    const alert = window.confirm('Alert me when a stock newly passes this screen after a rebuild?');
    const overwrite = activeSaved && activeSaved.name === name;
    act('save', async () => {
      const s = await call(overwrite ? `/api/v1/mkt/fscreen/saved/${activeSaved.id}` : '/api/v1/mkt/fscreen/saved', overwrite ? 'PUT' : 'POST', { name, spec: applied, alert });
      setActiveSaved(s as FsSaved);
    });
  };
  const toggleAlert = (s: FsSaved) => act('alert', () => call(`/api/v1/mkt/fscreen/saved/${s.id}`, 'PUT', { name: s.name, spec: s.spec, alert: !s.alert }));
  const remove = (s: FsSaved) => { if (window.confirm(`Delete the saved screen “${s.name}”?`)) act('delete', async () => { await call(`/api/v1/mkt/fscreen/saved/${s.id}`, 'DELETE'); if (activeSaved?.id === s.id) setActiveSaved(null); }); };
  const rebuild = () => act('rebuild', async () => { await call('/api/v1/mkt/fscreen/refresh', 'POST'); metaQ.retry(); setMetaPoll(5000); });

  const cols = columnsFor(applied);
  const fresh = new Set(activeSaved?.entered ?? []);
  const exportCsv = () => {
    if (!data) return;
    const blob = new Blob([toCsv(data.rows, cols, metrics)], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = `fundamental-screen-${data.price_date ?? 'latest'}.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  const sortBy = (k: string) => { const d = k === sort ? !desc : byKey.get(k)?.better !== 'low'; setSort(k); setDesc(d); run({ sort: k, desc: d }); };

  if (metaQ.loading && !meta) return <Loading label="Loading the fundamental screener…" />;
  if (metaQ.error && !meta) return <ErrorBox msg={metaQ.error} onRetry={metaQ.retry} />;
  if (!meta) return null;
  const empty = !meta.status.rows;

  return (
    <div className="space-y-3">
      <BuildStatus meta={meta} onRebuild={rebuild} />
      {empty && <EmptyState title={meta.status.running ? 'Building the fundamental table…' : 'The fundamental table hasn’t been built yet'}
        detail={meta.status.running ? 'The first build reads every SEC filer’s statements and takes several minutes; this page updates when it is done.' : 'Select “Rebuild now” above. The first build takes several minutes; after that it refreshes nightly.'} />}

      <div className="mkt-controls flex flex-wrap items-center gap-1 text-xs">
        <span className="text-text-tertiary mr-1">Presets</span>
        {meta.presets.map((p) => (
          <button key={p.id} onClick={() => load(p.spec)} title={p.desc} className="px-2 py-0.5 border border-border text-text-secondary hover:text-bloomberg hover:border-bloomberg">{p.name}</button>))}
      </div>
      {saved.length > 0 && (
        <div className="mkt-controls flex flex-wrap items-center gap-1 text-xs">
          <span className="text-text-tertiary mr-1">My screens</span>
          {saved.map((s) => (
            <span key={s.id} className={cn('inline-flex items-center border', activeSaved?.id === s.id ? 'border-bloomberg' : 'border-border')}>
              <button onClick={() => load(s.spec, s)} className="px-2 py-0.5 text-text-secondary hover:text-bloomberg" title={`${s.count} passing at the last rebuild${s.exited.length ? ` · left: ${s.exited.join(', ')}` : ''}`}>
                {s.name} <span className="text-text-tertiary">{s.count}</span>
                {s.entered.length > 0 && <span className="ml-1 text-green" title={`New at the last rebuild: ${s.entered.join(', ')}`}>+{s.entered.length} new</span>}
              </button>
              <button onClick={() => toggleAlert(s)} disabled={!!busy} aria-label={s.alert ? 'Turn alerts off' : 'Turn alerts on'} title={s.alert ? 'Alerts on: you are told when a stock newly passes' : 'Alerts off'}
                className={cn('px-1', s.alert ? 'text-bloomberg' : 'text-text-tertiary hover:text-text-primary')}>{s.alert ? <Bell size={11} /> : <BellOff size={11} />}</button>
              <button onClick={() => remove(s)} disabled={!!busy} aria-label={`Delete ${s.name}`} className="px-1 text-text-tertiary hover:text-red"><Trash2 size={11} /></button>
            </span>))}
        </div>)}

      <Panel title="Fundamental screener — US SEC filers, from their own filings">
        <div className="space-y-2">
          {rows.map((r, i) => (
            <FilterRow key={i} row={r} metrics={metrics} onChange={(nr) => setRows(rows.map((x, j) => (j === i ? nr : x)))} onRemove={() => setRows(rows.filter((_, j) => j !== i))} />))}
          <button onClick={() => setRows([...rows, { metric: 'revenue_growth', mode: 'value', min: '', max: '' }])} className="inline-flex items-center gap-1 text-xs text-text-secondary hover:text-bloomberg"><Plus size={12} />Add filter</button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-1 text-2xs">
          <span className="text-text-tertiary mr-1 text-xs">Sectors</span>
          {meta.sectors.map((s) => {
            const on = sectors.includes(s);
            return <button key={s} onClick={() => setSectors(on ? sectors.filter((x) => x !== s) : [...sectors, s])}
              className={cn('px-2 py-0.5 border', on ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{s}</button>;
          })}
          {sectors.length > 0 && <button onClick={() => setSectors([])} className="text-text-tertiary hover:text-text-primary ml-1">All sectors</button>}
          <label className="ml-3 inline-flex items-center gap-1 text-[11px] text-text-secondary" title="Banks, insurers and REITs: margins, EV and leverage mean something different">
            <input type="checkbox" checked={exFin} onChange={(e) => setExFin(e.target.checked)} />Exclude financials & real estate</label>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <label className="text-[10px] uppercase text-text-tertiary">Sort
            <select value={sort} onChange={(e) => setSort(e.target.value)} className={cn(inp, 'ml-1')}>
              {metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}</select></label>
          <button onClick={() => setDesc(!desc)} className="px-2 py-1 text-2xs border border-border text-text-secondary">{desc ? 'High → low' : 'Low → high'}</button>
          <button onClick={() => run()} className="px-4 py-1.5 text-xs bg-bloomberg text-bg">Screen</button>
          <button onClick={saveScreen} disabled={!applied || !!busy} className="px-3 py-1.5 text-xs border border-border text-text-secondary hover:text-text-primary disabled:opacity-40">{activeSaved ? 'Save changes…' : 'Save screen…'}</button>
          <button onClick={exportCsv} disabled={!data?.rows.length} className="px-3 py-1.5 text-xs border border-border text-text-secondary hover:text-text-primary disabled:opacity-40">Export CSV</button>
        </div>
      </Panel>
      <ErrorBox msg={formError} />

      {res.loading && !data && <Loading label="Screening…" />}
      <ErrorBox msg={res.error} onRetry={res.retry} />
      {data && (<>
        <div className="mkt-summary-grid">
          <MarketStatCard label="Passing" value={data.matched.toLocaleString()} note={`of ${data.total.toLocaleString()} companies in the table`} />
          <MarketStatCard label="Largest sectors" value={data.sectors.slice(0, 2).map(([s, n]) => `${s.split(' ')[0]} ${n}`).join(' · ') || '—'} note="Where the matches cluster" />
          <MarketStatCard label="As of" value={data.price_date ?? '—'} note="Prices; fundamentals as of each company’s latest filing" />
        </div>
        {meta.factor_evidence && (
          <div className="flex flex-wrap items-center gap-1 text-[10px]" title={meta.factor_evidence.note}>
            <span className="text-text-tertiary mr-1">Factor profile (V Q G M L) — what the signal lab found:</span>
            {FACTOR_SHORT.map(([k, , label]) => {
              const e = meta.factor_evidence?.factors[k];
              return e ? <span key={k} title={testsSummary(e.tests)} className={cn('px-1.5 py-0.5 border', e.verdict === 'supported' ? 'border-green/50 text-green' : e.verdict === 'weak' ? 'border-amber/50 text-amber' : 'border-border text-text-tertiary')}>
                {label}: {verdictText(e.verdict).replace('Lab: ', '')}</span> : null;
            })}
            <span className="text-text-tertiary ml-1">Scores describe style within the sector; they are not a return forecast.</span>
          </div>)}
        <Panel title={`${data.matched.toLocaleString()} companies${data.matched > PAGE ? ` · ${offset + 1}–${Math.min(offset + PAGE, data.matched)}` : ''}`} right={data.matched > PAGE ? (
          <div className="flex gap-1 text-[10px]">
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} className="px-2 border border-border disabled:opacity-40">← Prev</button>
            <button disabled={offset + PAGE >= data.matched} onClick={() => setOffset(offset + PAGE)} className="px-2 border border-border disabled:opacity-40">Next →</button>
          </div>) : undefined}>
          {data.rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-2xs">
                <thead><tr className="text-text-tertiary">
                  <th className="text-left pb-1 font-normal">Symbol</th><th className="text-left font-normal">Name</th>
                  <th className="text-left font-normal hidden xl:table-cell">Sector</th>
                  <th className="text-left font-normal pl-2" title="Value · Quality · Growth · Momentum · Low volatility, 0–100 within the sector (descriptive, not a forecast)">Profile</th>
                  {cols.map((c) => { const m = byKey.get(c); return (
                    <th key={c} className="text-right font-normal cursor-pointer hover:text-text-primary whitespace-nowrap pl-2" title={m?.desc} onClick={() => sortBy(c)}>
                      {m?.label ?? c}{sort === c ? (desc ? ' ↓' : ' ↑') : ''}</th>); })}
                  <th className="text-right font-normal hidden lg:table-cell pl-2" title="Period end of the latest figures">Period</th>
                </tr></thead>
                <tbody>{data.rows.map((r) => (
                  <tr key={r.symbol} onClick={() => onOpen(r.symbol)} tabIndex={0} onKeyDown={(e) => { if (e.key === 'Enter') onOpen(r.symbol); }}
                    className="border-t border-border-subtle cursor-pointer hover:bg-surface-3">
                    <td className="py-1 font-mono text-text-primary whitespace-nowrap">{r.symbol}{fresh.has(r.symbol) && <span className="ml-1 text-[9px] text-green">NEW</span>}{typeof r.currency === 'string' && r.currency !== 'USD' && <span className="ml-1 text-[9px] text-text-tertiary" title={`Reports in ${r.currency}; valuation converted to USD at today\u2019s rate`}>{r.currency}</span>}</td>
                    <td className="text-text-secondary max-w-[14rem] truncate" title={`${r.name}${r.industry ? ` — ${r.industry}` : ''}${r.note ? ` · ${r.note}` : ''}`}>{r.name}</td>
                    <td className="text-text-tertiary hidden xl:table-cell truncate max-w-[10rem]">{r.sector}</td>
                    <td className="pl-2"><FactorBars scores={r as unknown as Record<string, number | null>} /></td>
                    {cols.map((c) => { const m = byKey.get(c); const p = r.pct?.[c]; return (
                      <td key={c} className="text-right font-mono pl-2 whitespace-nowrap" title={p != null ? `${fixedDp(p, 0)}th percentile in ${r.sector}` : undefined}>
                        {fmtMetric(r[c], m?.unit ?? 'num')}
                        {p != null && <span className={cn('ml-1 text-[9px]', m?.better === 'high' ? (p >= 80 ? 'text-green' : p <= 20 ? 'text-red' : 'text-text-tertiary') : m?.better === 'low' ? (p <= 20 ? 'text-green' : p >= 80 ? 'text-red' : 'text-text-tertiary') : 'text-text-tertiary')}>{fixedDp(p, 0)}</span>}
                      </td>); })}
                    <td className="text-right text-text-tertiary hidden lg:table-cell pl-2">{r.period_end}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          ) : <EmptyState title="No companies pass this screen" detail="Loosen a threshold, switch a filter to sector percentiles, or include more sectors." />}
          <p className="text-[10px] text-text-tertiary mt-2">Small grey figures are sector percentiles (0–100; green = the better end for that metric). Figures are trailing twelve months from the latest 10-Q / 10-K as first filed, else the latest fiscal year. {meta.status.coverage}</p>
        </Panel>
      </>)}
    </div>
  );
}
