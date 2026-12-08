// EVNT Announcements tab: what companies outside the US told their exchange, by event type, with the price reaction to
// notable announcements. Headlines are shown as filed (Japanese, Chinese and Korean included).
import { useMemo, useState } from 'react';
import { ExternalLink, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { errorMessage } from '@/lib/errors';
import { EmptyState, ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { call } from './MyTools.lib';
import { benchName } from './Tearsheet.lib';
import { REGIONS, signedPct } from './WorldEvents.lib';
import { KIND_ORDER, type WAResponse, type WARow, annQuery, kindText, kindTone, matches, shortTime } from './WorldAnnouncements.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const th = 'text-left font-normal pb-1 pr-2 whitespace-nowrap';
const thr = 'text-right font-normal pb-1 pl-2 whitespace-nowrap';
const tone = (v: number | null | undefined) => (v == null ? 'text-text-tertiary' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary');

function Reaction({ r }: { r: WARow }) {
  const x = r.reaction;
  if (!x) return <span className="text-text-tertiary">—</span>;
  return (
    <span className={tone(x.excess_return)} title={`Close before ${r.day} to the close after ${x.reaction_day}, minus ${benchName(x.benchmark)}${x.drift_since != null ? `; since then ${signedPct(x.drift_since)}` : ''}`}>
      {signedPct(x.excess_return)}{!x.window_complete && <span className="text-text-tertiary">*</span>}
    </span>);
}

function Rows({ rows, onOpen }: { rows: WARow[]; onOpen: (s: string) => void }) {
  return (
    <table className="w-full text-2xs">
      <thead><tr className="text-text-tertiary">
        <th className={th}>When (local)</th><th className={th}>Symbol</th><th className={cn(th, 'hidden md:table-cell')}>Company</th><th className={th}>Mkt</th>
        <th className={th}>Type</th><th className={th}>Headline</th><th className={thr} title="Share price against the home index, close before the announcement day to the close after it">Reaction</th>
      </tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={`${r.source}:${r.id}:${r.symbol}`} className="border-t border-border-subtle hover:bg-surface-3 align-top">
          <td className="py-1 pr-2 font-mono text-text-tertiary whitespace-nowrap">{shortTime(r.ts, r.day)}</td>
          <td className="py-1 pr-2 whitespace-nowrap"><button onClick={() => onOpen(r.symbol)} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button></td>
          <td className="py-1 pr-2 text-text-secondary max-w-[12rem] truncate hidden md:table-cell" title={[r.name, r.sector].filter(Boolean).join(' — ')}>{r.name}</td>
          <td className="py-1 pr-2 text-text-tertiary">{r.country}</td>
          <td className="py-1 pr-2 whitespace-nowrap">
            <span className={cn('inline-block px-1 border text-[10px]', kindTone(r.kind, r.direction))} title={r.category || undefined}>{kindText(r)}</span>
            {r.sensitive && <span className="ml-1 text-amber text-[10px]" title="Flagged price-sensitive / inside information by the exchange or company">●</span>}
          </td>
          <td className="py-1 pr-2 text-text-secondary max-w-[28rem]" lang={r.lang}>
            {r.url ? <a href={r.url} target="_blank" rel="noreferrer" className="hover:text-text-primary inline-flex items-start gap-1" title={r.title}>
              <span className="line-clamp-2">{r.title}</span><ExternalLink size={9} className="shrink-0 mt-0.5" /></a>
              : <span className="line-clamp-2" title={r.title}>{r.title}</span>}
          </td>
          <td className="py-1 text-right font-mono pl-2 whitespace-nowrap"><Reaction r={r} /></td>
        </tr>))}</tbody>
    </table>);
}

export function WorldAnnouncements({ onOpen }: { onOpen: (s: string) => void }) {
  const [region, setRegion] = useState('');
  const [country, setCountry] = useState('');
  const [kind, setKind] = useState('');
  const [days, setDays] = useState(7);
  const [all, setAll] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const q = useJSON<WAResponse>(`/api/v1/mkt/events/announcements?${annQuery({ kind, region, country, days, all })}`);
  const d = q.data;
  const rows = useMemo(() => (d?.rows ?? []).filter((r) => matches(r, text)), [d, text]);
  const refresh = async () => {
    setBusy(true); setErr(null);
    try { await call('/api/v1/mkt/events/announcements/refresh', 'POST'); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const kinds = d ? KIND_ORDER.filter((k) => d.kinds[k]) : [];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select aria-label="Region" value={region} onChange={(e) => setRegion(e.target.value)} className={inp}>
          {REGIONS.map((r) => <option key={r} value={r}>{r || 'All regions'}</option>)}</select>
        <input aria-label="Market code" value={country} onChange={(e) => setCountry(e.target.value)} placeholder="market (JP, GB…)" maxLength={2} className={cn(inp, 'w-32 uppercase')} />
        <select aria-label="Days" value={days} onChange={(e) => setDays(Number(e.target.value))} className={inp}>
          {[3, 7, 14, 30].map((n) => <option key={n} value={n}>last {n} days</option>)}</select>
        <input aria-label="Filter by symbol, name or headline" value={text} onChange={(e) => setText(e.target.value)} placeholder="symbol, name or headline" className={cn(inp, 'w-48')} />
        <label className="inline-flex items-center gap-1 text-[11px] text-text-secondary" title="Include results, buybacks, holdings, dividends, meetings and routine filings, not only the notable types">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />All types</label>
        <button onClick={refresh} disabled={busy} className="ml-auto inline-flex items-center gap-1 px-2 py-1 border border-border text-text-secondary hover:text-text-primary disabled:opacity-50"
          title="Read new announcements from every exchange now (takes a few minutes)"><RefreshCw size={11} className={busy ? 'animate-spin' : ''} />Read now</button>
      </div>
      {err && <p className="text-[11px] text-red">{err}</p>}
      {d && (
        <div className="flex flex-wrap gap-1 text-[10px]">
          <button onClick={() => setKind('')} className={cn('px-1.5 py-0.5 border', !kind ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{all ? 'All types' : 'Notable types'}</button>
          {kinds.map((k) => (
            <button key={k} onClick={() => setKind(kind === k ? '' : k)} title={`${d.kind_counts[k] ?? 0} in the last ${d.days} days, all markets`}
              className={cn('px-1.5 py-0.5 border', kind === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>
              {d.kinds[k]} <span className="font-mono text-text-tertiary">{d.kind_counts[k] ?? 0}</span></button>))}
        </div>)}
      {q.loading && !d && <Loading label="Reading exchange announcements…" />}
      <ErrorBox msg={q.error} onRetry={q.retry} />
      {d && (<>
        {d.biggest_moves.length > 0 && !text && (
          <Panel title={`Biggest price reactions · ${Math.min(d.biggest_moves.length, 10)}`}>
            <div className="overflow-x-auto"><Rows rows={d.biggest_moves.slice(0, 10)} onOpen={onOpen} /></div>
          </Panel>)}
        <Panel title={`Announcements · ${rows.length}${d.count > d.rows.length ? ` of ${d.count.toLocaleString()}` : ''}`}
          right={<span className="text-[10px] text-text-tertiary">{d.by_market.slice(0, 8).map(([c, n]) => `${c} ${n}`).join(' · ')}</span>}>
          {rows.length ? <div className="overflow-x-auto max-h-[70vh] overflow-y-auto"><Rows rows={rows} onOpen={onOpen} /></div>
            : <EmptyState title="No announcements match" detail="Widen the days, tick All types, or clear the filters." />}
        </Panel>
        <Panel title="Coverage">
          <div className="overflow-x-auto"><table className="w-full text-2xs">
            <thead><tr className="text-text-tertiary"><th className={th}>Exchange service</th><th className={th}>Markets</th>
              <th className={thr} title="Stocks in the global universe listed there">Stocks</th><th className={thr} title="Universe companies with at least one announcement kept">With news</th>
              <th className={thr}>Kept</th><th className={thr}>Newest</th><th className={thr}>Last read</th></tr></thead>
            <tbody>{d.coverage.map((c) => (
              <tr key={c.source} className="border-t border-border-subtle">
                <td className="py-1 pr-2 text-text-primary">{c.label}</td><td className="pr-2 text-text-secondary">{c.markets}</td>
                <td className="text-right font-mono pl-2">{c.stocks}</td><td className="text-right font-mono pl-2">{c.companies}</td>
                <td className="text-right font-mono pl-2">{c.announcements.toLocaleString()}</td>
                <td className="text-right font-mono pl-2 text-text-tertiary">{c.newest ?? '—'}</td>
                <td className="text-right font-mono pl-2 text-text-tertiary">{c.read_at ? c.read_at.replace('T', ' ').slice(0, 16) : '—'}</td>
              </tr>))}</tbody></table></div>
        </Panel>
        <p className="text-[10px] text-text-tertiary">{d.note} * the day after the reaction hasn&rsquo;t closed yet. Source: {d.source}.</p>
      </>)}
    </div>
  );
}
