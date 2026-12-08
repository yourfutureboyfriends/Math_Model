import {SupplyGraph} from './SupplyGraph';
import {IssuerDisclosures} from './IssuerDisclosures';
// Functions built on free alternatives to paid data: SI (short selling: FINRA + short
// interest), SPLC (suppliers / competitors from SEC 10-K text), ECO (global calendar with
// consensus and actuals) and ECST (economic surprise index).
import { Fragment, useMemo, useState } from 'react';
import { BorrowCard } from './GapViews';
import { ExternalLink } from 'lucide-react';
import { cn, localToday } from '@/lib/utils';
import { REGION_CCYS, useRegion } from '@/lib/region';
import { ErrorBox, Loading, Panel } from './shared';
import { fmtBig } from './shared.lib';
import { useJSON } from './shared.lib';
import { LineChart } from '@/components/ui/LineChart';
import { useStickyState } from '@/lib/stickyState';
import { fixedDp } from '@/lib/format';
import type { EcstResponse, IntlShortInterest, SiResponse, SplcResponse, UsShortInterest } from '@/types/markets/flows';
import type { EcoEvent, EcoGlobalResponse } from '@/types/markets/insights';

const enc = encodeURIComponent;
const pc = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${fixedDp((v * 100), d)}%`);

function Stat({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className="text-lg font-mono text-text-primary">{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

export function Bars({ values, height = 120, ref100 }: { values: number[]; height?: number; ref100?: number }) {
  const max = Math.max(...values, ref100 ?? 0, 1e-9);
  return (
    <div className="relative flex items-end gap-px" style={{ height }}>
      {ref100 != null && <div className="absolute left-0 right-0 border-t border-dashed border-bloomberg/70" style={{ bottom: (ref100 / max) * height }} />}
      {values.map((v, i) => <div key={i} className="flex-1 bg-blue/70 hover:bg-bloomberg" style={{ height: `${(v / max) * 100}%` }} />)}
    </div>
  );
}

// ── SI ──────────────────────────────────────────────────────────────────────
export function SiView({ symbol }: { symbol: string }) {
  const { data, error, loading } = useJSON<SiResponse>(`/api/v1/mkt/si/${enc(symbol)}?days=120`);
  if (loading && !data) return <Loading label="Loading short-position data from the regulator (first time: ~10–30 s)…" />;
  if (error && !data) return <ErrorBox msg={error} />;
  if (!data) return null;
  if (data.market) return <div className="space-y-3"><IntlShorts data={data} /><BorrowCard symbol={symbol} /></div>;
  const o: Partial<NonNullable<UsShortInterest['official']>> = data.official ?? {};
  const d = data.daily;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        <Stat label="Short interest" value={fmtBig(o.shares_short)} sub={o.as_of ? `shares · as of ${o.as_of}` : 'shares'} />
        <Stat label="% of float" value={pc(o.percent_of_float)} sub={o.change != null ? `${o.change >= 0 ? '+' : ''}${fixedDp((o.change * 100), 1)}% vs prior report` : ''} />
        <Stat label="Days to cover" value={fixedDp(o.days_to_cover, 1) ?? '—'} sub="short interest ÷ avg volume" />
        <Stat label="Short volume today" value={pc(data.ratio_latest)} sub={data.ratio_zscore != null ? `z ${fixedDp(data.ratio_zscore, 1)} vs prior 20 days` : ''} />
        <Stat label="Short volume 20d avg" value={pc(data.ratio_20d)} sub={data.ratio_prev_20d != null ? `prior 20d ${pc(data.ratio_prev_20d)}` : ''} />
      </div>
      <BorrowCard symbol={symbol} />
      <Panel title="Daily short-sale volume share (FINRA)">
        <div className="mkt-chart-surface"><LineChart rows={d.map((x, i) => ({ date: x.date, ratio: x.ratio * 100,
            avg20: i >= 19 ? d.slice(i - 19, i + 1).reduce((a, y) => a + y.ratio, 0) / 20 * 100 : null }))} x="date" height={240} fmt={(v) => `${fixedDp(v, 1)}%`}
          lines={[{ key: 'ratio', label: 'Short share', color: 'rgb(var(--c-blue))' }, { key: 'avg20', label: '20-day average', color: 'rgb(var(--c-bloomberg))' }]} /></div>
      </Panel>
      <div className="overflow-x-auto border border-border max-h-72 overflow-y-auto">
        <table className="w-full text-[11px] font-mono tabular-nums">
          <thead className="sticky top-0 bg-surface-1"><tr className="text-text-tertiary"><th className="text-left px-2 font-normal">Date</th><th className="text-right font-normal">Short volume</th><th className="text-right font-normal" title="Volume reported to FINRA facilities (off-exchange and TRF prints) — not the consolidated tape">FINRA volume</th><th className="text-right px-2 font-normal">Short %</th></tr></thead>
          <tbody>{[...d].reverse().map((x) => (
            <tr key={x.date} className="border-t border-border-subtle"><td className="px-2 text-text-secondary">{x.date}</td><td className="text-right">{fmtBig(x.short_volume)}</td>
              <td className="text-right">{fmtBig(x.total_volume)}</td><td className={cn('text-right px-2', x.ratio > data.ratio_20d * 1.15 ? 'text-red' : x.ratio < data.ratio_20d * 0.85 ? 'text-green' : '')}>{pc(x.ratio)}</td></tr>))}</tbody>
        </table>
      </div>
      <div className="text-[10px] text-text-tertiary">{data.note} Source: {data.source}.</div>
    </div>
  );
}

/** Short positions published by a non-US regulator: the UK FCA's aggregate, Hong Kong SFC's weekly aggregate, or
 *  Japan JPX's disclosed holders. */
function IntlShorts({ data }: { data: IntlShortInterest }) {
  const reg = ({ UK: 'FCA', HK: 'SFC', JP: 'JPX' } as Record<string, string>)[data.market] ?? data.market;
  const h = (data.history ?? []).filter((x): x is { date: string; pct: number } => x.pct != null);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label={data.market === 'JP' ? 'Disclosed short positions' : 'Aggregate net short'} value={data.current ? pc(data.aggregate_pct) : 'below threshold'}
          sub={data.as_of ? `${reg} · as of ${data.as_of}` : reg} />
        {data.shares_short != null && <Stat label="Shares short" value={fmtBig(data.shares_short)} sub={data.value_hkd ? `HK$${fmtBig(data.value_hkd)}` : ''} />}
        {data.change_pct_points != null && <Stat label="Change vs prior week" value={`${data.change_pct_points >= 0 ? '+' : ''}${fixedDp((data.change_pct_points * 100), 2)} pt`} />}
        {data.market === 'JP' && <Stat label="Holders ≥ 0.5%" value={String(data.holders.length)} />}
      </div>
      {h.length > 1 && (
        <Panel title={`Short position, % of shares (${reg})`}>
          <div className="mkt-chart-surface"><LineChart rows={h.map((x) => ({ date: x.date, pct: x.pct * 100 }))} x="date" height={220} fmt={(v) => `${fixedDp(v, 2)}%`}
            lines={[{ key: 'pct', label: 'Short position', color: 'rgb(var(--c-red))' }]} /></div>
        </Panel>)}
      {data.holders.length > 0 && (
        <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-[11px] font-mono tabular-nums border border-border">
          <thead><tr className="text-text-tertiary"><th className="text-left px-2 font-normal">Holder</th><th className="text-right font-normal">% of shares</th><th className="text-right font-normal">Shares</th><th className="text-right px-2 font-normal">Reported</th></tr></thead>
          <tbody>{data.holders.map((x) => (
            <tr key={x.holder} className="border-t border-border-subtle"><td className="px-2 font-sans text-text-primary">{x.holder}</td><td className="text-right">{pc(x.pct)}</td>
              <td className="text-right">{fmtBig(x.shares)}</td><td className="text-right px-2 text-text-secondary">{x.date}</td></tr>))}</tbody>
        </table></div>)}
      <div className="text-[10px] text-text-tertiary">{data.note} Source: {data.source}.</div>
    </div>
  );
}

// ── SPLC ────────────────────────────────────────────────────────────────────
interface AwardSearch {
  company: string; examined: number; excluded: number; status: string;
  rows: {party: string; role: string; date: string; title: string; id: string; url: string}[];
}

function AwardView({symbol}: {symbol: string}) {
  const {data, loading, error} = useJSON<AwardSearch>(`/api/v1/mkt/splc/${enc(symbol)}/awards`);
  return <section className="rounded border border-border p-3 text-xs">
    <h3 className="mb-2 font-semibold">European procurement awards · TED</h3>
    {loading && !data && <Loading label="Searching award notices…" />}
    {error && <ErrorBox msg={error} />}
    {data && <>
      <p>{data.company} · {data.status} · {data.examined} notices examined · {data.excluded} without an unambiguous company match</p>
      <p className="my-2 text-text-tertiary">Matches the named legal entity over the past two years. Subsidiaries can have separate awards.</p>
      {!!data.rows.length && <SupplyGraph compare={false} title="Awarded buyer–supplier links" data={{company:data.company,rows:data.rows.map(r=>({
        supplier:r.role==='Supplier'?r.party:data.company,buyer:r.role==='Supplier'?data.company:r.party,
        detail:r.title,period:r.date,url:r.url,issuer:'TED',locations:[],percent:null
      }))}}/>}
      {data.rows.length ? <div className="max-h-80 overflow-auto"><table className="w-full text-left"><thead><tr><th>Counterparty</th><th>Role</th><th>Published</th><th>Award notice</th></tr></thead>
        <tbody>{data.rows.map(r => <tr key={r.id+r.role+r.party} className="border-t border-border"><td>{r.party}</td><td>{r.role}</td><td>{r.date}</td><td><a className="text-bloomberg" href={r.url} target="_blank" rel="noreferrer">{r.title || r.id}</a></td></tr>)}</tbody></table></div> : <p>No matched award records returned.</p>}
    </>}
  </section>;
}

export function SplcView({symbol,onOpen}: {symbol: string; onOpen: (s:string)=>void}) {
  return <div className="space-y-3"><IssuerDisclosures key={symbol} symbol={symbol}/><AwardView symbol={symbol}/><FilingConnections symbol={symbol} onOpen={onOpen}/></div>;
}

function FilingConnections({ symbol, onOpen }: { symbol: string; onOpen: (s: string) => void }) {
  const { data, error, loading } = useJSON<SplcResponse>(`/api/v1/mkt/splc/${enc(symbol)}`);
  const [tab, setTab] = useState<'suppliers' | 'customers' | 'competitors'>('suppliers');
  if (loading && !data) return <Loading label="Searching company filings…" />;
  if (error && !data) return <ErrorBox msg={error} />;
  if (!data) return null;
  const rows = data[tab];
  const company = data.searched_as[0] ?? symbol;
  return (
    <div className="space-y-3">
      <h3 className="font-semibold">Supply chain · {company} ({symbol})</h3>
      <SupplyGraph title="Potential links from filing searches" compare={false} data={{company,rows:
        (['suppliers','customers'] as const).flatMap(side=>(data[side] ?? []).map(r=>({
          supplier:side==='suppliers'?r.name:company,buyer:side==='customers'?r.name:company,
          detail:r.confidence+' · '+r.evidence.join(' · '),period:r.latest_10k,
          issuer:r.latest_form || 'SEC filing',url:r.filing_url,locations:[],percent:null
        })))}}/>
      <div className="flex flex-wrap items-center gap-1 text-xs">
        {([['suppliers', `Suppliers → ${symbol} (${data.suppliers.length})`], ['customers', `${symbol} → Customers (${data.customers.length})`], ['competitors', `Competitors (${data.competitors.length})`]] as const).map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={cn('px-3 py-1 border', tab === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{l}</button>))}
      </div>
      {!!data.unavailable?.length && <p role="status" className="text-xs text-text-secondary">Incomplete SEC search for {data.unavailable.join(', ')}. Some connections are unavailable.</p>}
      {rows.length === 0 ? <p className="text-xs text-text-tertiary">No matching relationships returned for this view.</p> : (
        <div className="border border-border overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr className="text-text-tertiary text-[10px] uppercase"><th className="text-left px-2 py-1 font-normal">Company</th><th className="text-left font-normal">Ticker</th><th className="text-left font-normal">Matched search terms</th><th className="text-right font-normal">Latest filing</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.cik} className="border-t border-border-subtle hover:bg-surface-3">
                <td className="px-2 py-1 text-text-primary">{r.name}</td>
                <td>{r.ticker ? <button onClick={() => onOpen(r.ticker ?? '')} className="font-mono text-bloomberg hover:underline">{r.ticker}</button> : <span className="text-text-tertiary">—</span>}</td>
                <td className={r.confidence === 'weak' ? 'text-text-tertiary' : 'text-text-secondary'}>
                  <span className="mr-2 font-semibold">{r.confidence}</span>{r.evidence.join(' · ')}
                  {!!r.filings?.length && <details><summary className="cursor-pointer">Matching filings ({r.filings.length})</summary><ul>{r.filings.map(f => <li key={f.url} className="py-1"><a href={f.url} target="_blank" rel="noreferrer" className="text-bloomberg">{f.form} · {f.date}</a> · {f.terms.join(' · ')}</li>)}</ul></details>}</td>
                <td className="text-right font-mono text-text-tertiary">{r.latest_form} {r.latest_10k}</td>
                <td className="px-2">{r.filing_url && <a href={r.filing_url} target="_blank" rel="noreferrer noopener" title="Open the filing on SEC.gov" className="text-text-tertiary hover:text-bloomberg"><ExternalLink className="w-3.5 h-3.5" /></a>}</td>
              </tr>))}</tbody>
          </table>
        </div>)}
      <div className="text-[10px] text-text-tertiary">{data.method} Select a counterparty ticker to explore its connections.</div>
    </div>
  );
}

// ── ECO: global economic calendar ───────────────────────────────────────────
const FLAG: Record<string, string> = { USD: 'US', EUR: 'Euro area', GBP: 'UK', JPY: 'Japan', CNY: 'China', AUD: 'Australia', CAD: 'Canada', CHF: 'Switzerland', NZD: 'New Zealand', All: 'Global' };

export function EcoGlobalView() {
  const [impact, setImpact] = useState('Medium');
  const [ccy, setCcy] = useState('');
  const [showPast, setShowPast] = useStickyState('eco.past', false);
  const area = useRegion();
  const ccyParam = ccy || REGION_CCYS[area].join(',');          // default: the Markets region's currencies
  const { data, error, loading } = useJSON<EcoGlobalResponse>(`/api/v1/mkt/eco/global?days_back=14&min_impact=${impact}${ccyParam ? `&countries=${ccyParam}` : ''}`, 900_000);
  const days = useMemo(() => {
    const m = new Map<string, EcoEvent[]>();
    // group by the viewer's local day: times are shown in local time, so the day heading must match
    for (const e of data?.events ?? []) {
      const t = new Date(e.date);
      const k = Number.isNaN(t.getTime()) || String(e.date).length <= 10 ? String(e.date).slice(0, 10) : localToday(t);
      m.set(k, [...(m.get(k) ?? []), e]);
    }
    for (const evs of m.values()) evs.sort((a, b) => String(a.date).localeCompare(String(b.date)));
    return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [data]);
  const today = localToday();
  const yesterday = localToday(new Date(Date.now() - 86400000));
  const shown = showPast ? days : days.filter(([d]) => d >= yesterday);   // the week ahead first; the past on request
  const pastCount = days.filter(([d]) => d < yesterday).reduce((n, [, evs]) => n + evs.length, 0);
  return (
    <div className="space-y-3">
      <div className="mkt-controls flex flex-wrap items-center gap-1 text-xs">
        {['Low', 'Medium', 'High'].map((i) => <button key={i} onClick={() => setImpact(i)} className={cn('px-2 py-0.5 border', impact === i ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{i === 'Low' ? 'All' : `${i}+ impact`}</button>)}
        <span className="mx-2 text-text-tertiary">|</span>
        {['', 'USD', 'EUR', 'GBP', 'JPY', 'CNY', 'AUD', 'CAD', 'CHF'].map((c) => <button key={c || 'all'} onClick={() => setCcy(c)} className={cn('px-2 py-0.5 border', ccy === c ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{c ? FLAG[c] : 'All'}</button>)}
        <span className="mx-2 text-text-tertiary">|</span>
        <button onClick={() => setShowPast(!showPast)} className={cn('px-2 py-0.5 border', showPast ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}
          title="Releases from the previous two weeks, with actuals and surprises">{showPast ? 'Hide past releases' : `Past 2 weeks${pastCount ? ` (${pastCount})` : ''}`}</button>
      </div>
      {loading && !data && <Loading label="Loading the calendar…" />}
      {error && <ErrorBox msg={error} />}
      {data?.stale && <div role="status" className="text-2xs text-amber">Showing a saved copy{data.stale_age_s ? ` from ${Math.round(data.stale_age_s / 3600)} h ago` : ''}; a fresh calendar has not been fetched yet.</div>}
      {data && (
        <div className="border border-border overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left px-2 py-1 font-normal">Time</th><th className="text-left font-normal">Economy</th><th className="text-left font-normal">Release</th>
              <th className="text-right font-normal">Actual</th><th className="text-right font-normal">Consensus</th><th className="text-right font-normal">Previous</th><th className="text-right px-2 font-normal">Surprise</th></tr></thead>
            <tbody>{!shown.length && <tr><td colSpan={7} className="px-2 py-4 text-center text-text-secondary" role="status">
              No releases {showPast ? 'in the past two weeks or ahead' : 'ahead'} for {impact === 'Low' ? 'any impact' : `${impact}+ impact`}{ccy ? ` in ${ccy}` : ''}{!showPast && pastCount ? ` — ${pastCount} past releases are available under “Past 2 weeks”` : ''}.</td></tr>}
              {shown.map(([day, evs]) => (
              <Fragment key={day}>
                <tr className="bg-surface-2"><td colSpan={7} className={cn('px-2 py-1 text-[11px] font-semibold', day === today ? 'text-bloomberg' : 'text-text-secondary')}>
                  {new Date(day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short' })}{day === today ? ' — today' : ''}</td></tr>
                {evs.map((e, i) => (
                  <tr key={day + i} className="border-t border-border-subtle">
                    <td className="px-2 py-1 font-mono text-text-tertiary">{new Date(e.date).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}</td>
                    <td className="text-text-secondary whitespace-nowrap">{FLAG[e.country] ?? e.country}</td>
                    <td className="text-text-primary"><span className={cn('inline-block w-1.5 h-1.5 rounded-full mr-1.5', e.impact === 'High' ? 'bg-red' : e.impact === 'Medium' ? 'bg-amber' : 'bg-text-tertiary')} />{e.title}</td>
                    <td className="text-right font-mono text-text-primary">{e.actual != null ? `${fmtLike(e.actual, e)}${e.unit ?? ''}` : ''}</td>
                    <td className="text-right font-mono text-text-secondary">{e.forecast ?? ''}</td>
                    <td className="text-right font-mono text-text-tertiary">{e.previous ?? ''}</td>
                    <td title={INVERSE.test(e.title) ? 'Lower than expected is better news here' : undefined}
                      className={cn('text-right px-2 font-mono', surpriseTone(e))}>{e.surprise != null ? `${e.surprise > 0 ? '+' : ''}${fmtLike(e.surprise, e)}${e.unit ?? ''}` : ''}</td>
                  </tr>))}
              </Fragment>))}</tbody>
          </table>
        </div>)}
      {data && <div className="text-[10px] text-text-tertiary">{data.note} Recording since {String(data.recorded_since ?? '').slice(0, 10) || 'today'}. Source: {data.source}.</div>}
    </div>
  );
}

// Actuals computed from an index (StatCan, ONS) carry more decimals than the published figure: show them, and the
// surprise, at the precision of the consensus / previous print (0.118% → 0.1%)
function fmtLike(v: number, e: EcoEvent): string {
  const ref = String(e.forecast ?? e.previous ?? '');
  const m = ref.match(/\.(\d+)/);
  const dp = m ? m[1].length : /\d/.test(ref) ? 0 : 1;
  return fixedDp(Number(v), dp);
}

// Releases where a lower print is the better news (green)
const INVERSE = /unemploy|jobless|claims/i;
function surpriseTone(e: EcoEvent) {
  if (e.surprise == null || e.surprise === 0) return '';
  const good = INVERSE.test(e.title) ? e.surprise < 0 : e.surprise > 0;
  return good ? 'text-green' : 'text-red';
}

// ── ECST: economic surprise index ───────────────────────────────────────────
export function EcstView() {
  const { data, error, loading } = useJSON<EcstResponse>('/api/v1/mkt/ecst?start=2010-01-01', 3_600_000);
  if (loading && !data) return <Loading label="Rebuilding releases as first published (first time ~10 s)…" />;
  if (error && !data) return <ErrorBox msg={error} />;
  if (!data) return null;
  return (
    <div className="space-y-3">
      <div className="flex items-center text-xs"><span className="text-text-tertiary">US economic surprise index · weekly since 2010</span>
        <span className="ml-auto text-text-tertiary">Latest <span className={cn('font-mono text-sm', (data.latest ?? 0) >= 0 ? 'text-green' : 'text-red')}>{fixedDp(data.latest, 2)}</span></span></div>
      <Panel title="Data beating (above 0) or missing (below 0) its recent trend">
        <div className="mkt-chart-surface"><LineChart rows={data.series} x="date" height={300} baseline={0} defaultRange="5y" fmt={(v) => fixedDp(v, 2)}
          lines={[{ key: 'index', label: 'Surprise index', color: 'rgb(var(--c-bloomberg))' }]} /></div>
      </Panel>
      <Panel title="Biggest surprises in the last 45 days">
        <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>
          {data.recent.map((r, i) => (
            <tr key={i} className="border-t border-border-subtle"><td className="py-1 font-mono text-text-tertiary">{r.date}</td><td className="text-text-primary">{SERIES_NAME[r.series] ?? r.series}</td>
              <td className={cn('text-right font-mono', r.z >= 0 ? 'text-green' : 'text-red')}>{r.z >= 0 ? '+' : ''}{fixedDp(r.z, 2)} σ</td></tr>))}
        </tbody></table></div>
      </Panel>
      <div className="text-[10px] text-text-tertiary">{data.method} Source: {data.source}.</div>
    </div>
  );
}

const SERIES_NAME: Record<string, string> = { PAYEMS: 'Non-farm payrolls', UNRATE: 'Unemployment rate (inverted)', ICSA: 'Jobless claims (inverted)',
  RSAFS: 'Retail sales', INDPRO: 'Industrial production', HOUST: 'Housing starts', PERMIT: 'Building permits', DGORDER: 'Durable goods orders', JTSJOL: 'Job openings' };
