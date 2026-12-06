// World fundamental screener (WSCR): the largest stocks in 49 markets screened on fundamentals, valuation, growth,
// momentum and analyst views — percentiles within each global sector or within each market, factor profile per stock.
import { useEffect, useMemo, useState } from 'react';
import { Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { FactorBars } from './FactorProfile';
import { unitLabel } from './FundamentalScreener.lib';
import { type FormRow, type WsMeta, type WsResult, type WsSpec, cell, columnsFor, fromFilters, reportsInOtherCurrency, toCsv, toFilters } from './WorldScreener.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const PAGE = 100;

export function WorldScreenerView({ onOpen }: { onOpen: (s: string) => void }) {
  const metaQ = useJSON<WsMeta>('/api/v1/mkt/wscreen/meta');
  const meta = metaQ.data;
  const metrics = useMemo(() => meta?.metrics ?? [], [meta?.metrics]);
  const groups = useMemo(() => [...new Set(metrics.map((m) => m.group))], [metrics]);
  const [rows, setRows] = useState<FormRow[]>([{ metric: 'roe', mode: 'sector', min: '80', max: '' }]);
  const [regions, setRegions] = useState<string[]>([]);
  const [countries, setCountries] = useState<string[]>([]);
  const [sector, setSector] = useState('');
  const [exFin, setExFin] = useState(false);
  const [sort, setSort] = useState('market_cap_usd');
  const [applied, setApplied] = useState<WsSpec | null>(null);
  const [offset, setOffset] = useState(0);
  const [err, setErr] = useState<string | null>(null);

  const run = (over: Partial<{ rows: FormRow[]; sort: string }> = {}) => {
    const { filters, error } = toFilters(over.rows ?? rows, metrics);
    setErr(error ?? null);
    if (!filters) return;
    setApplied({ filters, regions, countries, sectors: sector ? [sector] : [], exclude_financials: exFin, sort: over.sort ?? sort, desc: true });
    setOffset(0);
  };
  useEffect(() => { if (metrics.length && !applied) run(); }, [metrics.length]); // eslint-disable-line react-hooks/exhaustive-deps -- first run once the catalogue loads
  const res = useJSON<WsResult>(applied && meta?.available ? `/api/v1/mkt/wscreen?${new URLSearchParams({ spec: JSON.stringify(applied), limit: String(PAGE), offset: String(offset) })}` : null);
  const d = res.data;
  const cols = columnsFor(applied);

  if (metaQ.loading && !meta) return <Loading label="Loading the world screener…" />;
  if (metaQ.error && !meta) return <ErrorBox msg={metaQ.error} onRetry={metaQ.retry} />;
  if (!meta) return null;
  if (!meta.available) return <EmptyState title="No fundamentals recorded yet" detail={meta.reason ?? ''} />;
  const regionNames = Object.keys(meta.regions ?? {});
  const marketChoices = Object.entries(meta.regions ?? {}).filter(([r]) => !regions.length || regions.includes(r));
  const preset = (p: WsMeta['presets'][number]) => {
    const r = fromFilters(p.spec.filters, metrics);
    setRows(r); setSort(p.spec.sort ?? 'market_cap_usd'); run({ rows: r, sort: p.spec.sort ?? 'market_cap_usd' });
  };
  const exportCsv = () => {
    if (!d) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([toCsv(d.rows, cols, metrics)], { type: 'text/csv' }));
    a.download = `world-screen-${d.date}.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  const toggle = (list: string[], v: string, set: (x: string[]) => void) => set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  return (
    <div className="space-y-3">
      <div className="text-[11px] text-text-tertiary">{meta.stocks?.toLocaleString()} stocks in {Object.values(meta.regions ?? {}).reduce((a, v) => a + v.length, 0)} markets · figures as of the snapshot of {meta.date} · for US companies, FSCR uses their SEC filings directly</div>
      <div className="mkt-controls flex flex-wrap items-center gap-1 text-xs">
        <span className="text-text-tertiary mr-1">Presets</span>
        {meta.presets.map((p) => <button key={p.id} onClick={() => preset(p)} title={p.desc} className="px-2 py-0.5 border border-border text-text-secondary hover:text-bloomberg hover:border-bloomberg">{p.name}</button>)}
      </div>
      <Panel title="World screener — largest stocks in 49 markets">
        <div className="space-y-2">
          {rows.map((r, i) => {
            const m = metrics.find((x) => x.key === r.metric);
            const set = (nr: FormRow) => setRows(rows.map((x, j) => (j === i ? nr : x)));
            return (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <select aria-label="Metric" value={r.metric} onChange={(e) => set({ ...r, metric: e.target.value })} className={cn(inp, 'min-w-[12rem]')}>
                  {groups.map((g) => <optgroup key={g} label={g}>{metrics.filter((x) => x.group === g).map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</optgroup>)}
                  <optgroup label="Factor scores">{meta.factors.map((f) => <option key={f.key} value={f.key}>{f.label} score</option>)}</optgroup>
                </select>
                <div className="flex border border-border text-2xs">{(['value', 'sector', 'market'] as const).map((k) => (
                  <button key={k} onClick={() => set({ ...r, mode: k, min: '', max: '' })} title={k === 'value' ? 'The figure itself' : `Percentile within the stock's ${k} (0 = lowest)`}
                    className={cn('px-2 py-1', r.mode === k ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary')}>{k === 'value' ? 'Value' : k === 'sector' ? 'Sector pctile' : 'Market pctile'}</button>))}</div>
                <input aria-label="Minimum" placeholder="min" value={r.min} onChange={(e) => set({ ...r, min: e.target.value })} className={cn(inp, 'w-20')} />
                <span className="text-text-tertiary text-xs">to</span>
                <input aria-label="Maximum" placeholder="max" value={r.max} onChange={(e) => set({ ...r, max: e.target.value })} className={cn(inp, 'w-20')} />
                <span className="text-text-tertiary text-2xs w-10">{r.mode === 'value' ? (m ? unitLabel(m.unit) : '') : 'pctile'}</span>
                {m && meta.coverage && <span className="text-[10px] text-text-tertiary" title="Stocks with this figure">{meta.coverage[m.key]?.toLocaleString()} have it</span>}
                <button onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label="Remove filter" className="text-text-tertiary hover:text-red"><X size={13} /></button>
                {m?.desc && <div className="basis-full text-[10px] text-text-tertiary -mt-1">{m.desc}</div>}
              </div>);
          })}
          <button onClick={() => setRows([...rows, { metric: 'revenue_growth', mode: 'value', min: '', max: '' }])} className="inline-flex items-center gap-1 text-xs text-text-secondary hover:text-bloomberg"><Plus size={12} />Add filter</button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-1 text-2xs">
          <span className="text-text-tertiary mr-1 text-xs">Regions</span>
          {regionNames.map((r) => <button key={r} onClick={() => { toggle(regions, r, setRegions); setCountries([]); }} className={cn('px-2 py-0.5 border', regions.includes(r) ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{r}</button>)}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-1 text-2xs">
          <span className="text-text-tertiary mr-1 text-xs">Markets</span>
          {marketChoices.flatMap(([, cs]) => cs).map(([c, n]) => <button key={c} onClick={() => toggle(countries, c, setCountries)} title={`${n} stocks`} className={cn('px-1.5 py-0.5 border font-mono', countries.includes(c) ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{c}</button>)}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select aria-label="Sector" value={sector} onChange={(e) => setSector(e.target.value)} className={inp}><option value="">All sectors</option>{(meta.sectors ?? []).map((s) => <option key={s} value={s}>{s}</option>)}</select>
          <label className="inline-flex items-center gap-1 text-[11px] text-text-secondary"><input type="checkbox" checked={exFin} onChange={(e) => setExFin(e.target.checked)} />Exclude financials &amp; real estate</label>
          <label className="text-[10px] uppercase text-text-tertiary">Sort
            <select value={sort} onChange={(e) => setSort(e.target.value)} className={cn(inp, 'ml-1')}>
              {metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
              {meta.factors.map((f) => <option key={f.key} value={f.key}>{f.label} score</option>)}</select></label>
          <button onClick={() => run()} className="px-4 py-1.5 text-xs bg-bloomberg text-bg">Screen</button>
          <button onClick={exportCsv} disabled={!d?.rows.length} className="px-3 py-1.5 text-xs border border-border text-text-secondary hover:text-text-primary disabled:opacity-40">Export CSV</button>
        </div>
      </Panel>
      <ErrorBox msg={err} />
      {res.loading && !d && <Loading label="Screening…" />}
      <ErrorBox msg={res.error} onRetry={res.retry} />
      {d && (<>
        <div className="mkt-summary-grid">
          <MarketStatCard label="Passing" value={d.matched.toLocaleString()} note={`of ${d.total.toLocaleString()} stocks`} />
          <MarketStatCard label="Most matches" value={d.countries.slice(0, 3).map(([c, n]) => `${c} ${n}`).join(' · ') || '—'} note="by market" />
          <MarketStatCard label="Markets represented" value={String(d.countries.length)} note="in the result" />
        </div>
        <Panel title={`${d.matched.toLocaleString()} stocks${d.matched > PAGE ? ` · ${offset + 1}–${Math.min(offset + PAGE, d.matched)}` : ''}`} right={d.matched > PAGE ? (
          <div className="flex gap-1 text-[10px]">
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} className="px-2 border border-border disabled:opacity-40">← Prev</button>
            <button disabled={offset + PAGE >= d.matched} onClick={() => setOffset(offset + PAGE)} className="px-2 border border-border disabled:opacity-40">Next →</button>
          </div>) : undefined}>
          {d.rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-2xs">
                <thead><tr className="text-text-tertiary">
                  <th className="text-left font-normal pb-1 pr-2">Symbol</th><th className="text-left font-normal pr-2">Company</th><th className="text-left font-normal pr-2">Mkt</th>
                  <th className="text-left font-normal pr-2 hidden xl:table-cell">Sector</th>
                  <th className="text-left font-normal pr-2" title="Value · Quality · Growth · Momentum · Low volatility within the global sector">Profile</th>
                  {cols.map((c) => { const m = metrics.find((x) => x.key === c); return <th key={c} className="text-right font-normal pl-2 whitespace-nowrap cursor-pointer hover:text-text-primary" title={m?.desc} onClick={() => { setSort(c); run({ sort: c }); }}>{m?.label ?? c}{applied?.sort === c ? ' ↓' : ''}</th>; })}
                </tr></thead>
                <tbody>{d.rows.map((r) => (
                  <tr key={r.symbol} className="border-t border-border-subtle hover:bg-surface-3 cursor-pointer" onClick={() => onOpen(r.symbol)}>
                    <td className="py-1 pr-2 font-mono text-text-primary whitespace-nowrap">{r.symbol}{reportsInOtherCurrency(r.fin_currency, r.currency) && <span className="ml-1 text-[9px] text-text-tertiary" title={`Reports in ${r.fin_currency}, trades in ${r.currency}`}>{r.fin_currency}</span>}</td>
                    <td className="pr-2 text-text-secondary max-w-[14rem] truncate" title={r.name ?? ''}>{r.name}</td>
                    <td className="pr-2 text-text-tertiary">{r.country}</td>
                    <td className="pr-2 text-text-tertiary hidden xl:table-cell truncate max-w-[10rem]">{r.sector}</td>
                    <td className="pr-2"><FactorBars scores={r as unknown as Record<string, number | null>} /></td>
                    {cols.map((c) => { const p = r.pct_sector?.[c]; const m = metrics.find((x) => x.key === c); return (
                      <td key={c} className="text-right font-mono pl-2 whitespace-nowrap" title={p != null ? `${fixedDp(p, 0)}th percentile in ${r.sector} worldwide` : undefined}>
                        {cell(r, c, metrics)}{p != null && <span className={cn('ml-1 text-[9px]', m?.better === 'high' ? (p >= 80 ? 'text-green' : p <= 20 ? 'text-red' : 'text-text-tertiary') : m?.better === 'low' ? (p <= 20 ? 'text-green' : p >= 80 ? 'text-red' : 'text-text-tertiary') : 'text-text-tertiary')}>{fixedDp(p, 0)}</span>}
                      </td>); })}
                  </tr>))}</tbody>
              </table>
            </div>
          ) : <EmptyState title="No stocks pass this screen" detail="Loosen a threshold, switch to percentiles, or widen the regions and markets." />}
          <p className="text-[10px] text-text-tertiary mt-2">Small grey figures are percentiles within the stock&rsquo;s global sector (green = the better end). A currency code after a symbol means the company reports in a different currency from its share price. {meta.method} Source: {meta.source}.</p>
        </Panel>
      </>)}
    </div>
  );
}
