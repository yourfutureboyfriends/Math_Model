// Worldwide event panels for EVNT: estimate revisions, price reactions to reports, EPS surprises and the reporting
// calendar for the largest stocks in 49 markets (from the platform's nightly consensus snapshot).
import { useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EmptyState, ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { compact } from './Consensus.lib';
import { benchName } from './Tearsheet.lib';
import {
  REGIONS, type WCalendar, type WReactions, type WRevisions, type WSurprises, beatRecord, byDay, signedPct, worldQuery,
} from './WorldEvents.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const th = 'text-left font-normal pb-1 pr-2 whitespace-nowrap';
const thr = 'text-right font-normal pb-1 pl-2 whitespace-nowrap';
const tone = (v: number | null | undefined) => (v == null ? 'text-text-tertiary' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary');

function Where({ region, setRegion, country, setCountry }: { region: string; setRegion: (s: string) => void; country: string; setCountry: (s: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <select aria-label="Region" value={region} onChange={(e) => setRegion(e.target.value)} className={inp}>
        {REGIONS.map((r) => <option key={r} value={r}>{r || 'All regions'}</option>)}</select>
      <input aria-label="Market code" value={country} onChange={(e) => setCountry(e.target.value)} placeholder="market (JP, DE…)" maxLength={2} className={cn(inp, 'w-32 uppercase')} />
    </div>
  );
}
const Sym = ({ s, onOpen }: { s: string; onOpen: (s: string) => void }) => (
  <td className="py-1 pr-2 whitespace-nowrap"><button onClick={() => onOpen(s)} className="font-mono text-text-primary hover:text-bloomberg">{s}</button></td>);
const Name = ({ n }: { n: string | null }) => <td className="pr-2 text-text-secondary max-w-[14rem] truncate" title={n ?? ''}>{n}</td>;

export function WorldRevisions({ onOpen }: { onOpen: (s: string) => void }) {
  const [region, setRegion] = useState('');
  const [country, setCountry] = useState('');
  const q = useJSON<WRevisions>(`/api/v1/mkt/events/world?${worldQuery('revisions', region, country.length === 2 ? country : '')}`);
  const d = q.data;
  const table = (rows: WRevisions['up']) => (
    <table className="w-full text-2xs"><thead><tr className="text-text-tertiary"><th className={th}>Symbol</th><th className={th}>Company</th><th className={th}>Mkt</th>
      <th className={thr}>30-day change</th><th className={cn(thr, 'hidden lg:table-cell')}>EPS now</th><th className={thr} title="Analysts · up / down in 30 days">Analysts</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.symbol} className="border-t border-border-subtle hover:bg-surface-3"><Sym s={r.symbol} onOpen={onOpen} /><Name n={r.name} />
          <td className="pr-2 text-text-tertiary">{r.country}</td>
          <td className={cn('text-right font-mono pl-2', tone(r.change))}>{signedPct(r.change)}{r.unconfirmed && <span className="text-amber" title="No analyst revised in this direction — the set of analysts probably changed">?</span>}</td>
          <td className="text-right font-mono pl-2 hidden lg:table-cell">{compact(r.eps_now)} <span className="text-text-tertiary">{r.currency}</span></td>
          <td className="text-right font-mono pl-2 whitespace-nowrap">{r.analysts ?? '—'} <span className="text-green">{r.up_30d ?? 0}</span>/<span className="text-red">{r.down_30d ?? 0}</span></td>
        </tr>))}</tbody></table>);
  return (
    <div className="space-y-3">
      <Where region={region} setRegion={setRegion} country={country} setCountry={setCountry} />
      {q.loading && !d && <Loading label="Ranking revisions worldwide…" />}
      <ErrorBox msg={q.error} onRetry={q.retry} />
      {d && (<>
        <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">
          <Panel title={`Estimates raised most · ${d.up.length}`}>{d.up.length ? <div className="overflow-x-auto">{table(d.up)}</div> : <EmptyState title="None" detail="No stock in this selection." />}</Panel>
          <Panel title={`Estimates cut most · ${d.down.length}`}>{d.down.length ? <div className="overflow-x-auto">{table(d.down)}</div> : <EmptyState title="None" detail="No stock in this selection." />}</Panel>
        </div>
        <div className="flex flex-wrap gap-1">{d.breadth.map((b) => (
          <span key={b.country} title={`${b.up} raised, ${b.down} cut, ${b.n} stocks`} className={cn('px-1.5 py-0.5 border text-[10px] font-mono', (b.breadth ?? 0) > 0.1 ? 'border-green/50 text-green' : (b.breadth ?? 0) < -0.1 ? 'border-red/50 text-red' : 'border-border text-text-secondary')}>
            {b.country} {b.breadth != null ? `${b.breadth > 0 ? '+' : ''}${fixedDp(b.breadth * 100, 0)}` : '—'}</span>))}</div>
        <p className="text-[10px] text-text-tertiary">This fiscal year&rsquo;s consensus EPS, {d.count.toLocaleString()} stocks in 49 markets, snapshot {d.date}. {d.note} Chips: revision breadth by market (raised − cut, as a share of stocks). History per stock: CONS.</p>
      </>)}
    </div>
  );
}

export function WorldEarnings({ onOpen }: { onOpen: (s: string) => void }) {
  const [region, setRegion] = useState('');
  const [country, setCountry] = useState('');
  const c = country.length === 2 ? country : '';
  const rx = useJSON<WReactions>(`/api/v1/mkt/events/world?${worldQuery('reactions', region, c)}`);
  const su = useJSON<WSurprises>(`/api/v1/mkt/events/world?${worldQuery('surprises', region, c)}`);
  const ca = useJSON<WCalendar>(`/api/v1/mkt/events/world?${worldQuery('calendar', region, c, { days: '14' })}`);
  const sTable = (rows: WSurprises['beats']) => (
    <table className="w-full text-2xs"><thead><tr className="text-text-tertiary"><th className={th}>Symbol</th><th className={th}>Company</th><th className={th}>Mkt</th>
      <th className={thr}>Surprise</th><th className={cn(thr, 'hidden lg:table-cell')}>Actual / est.</th><th className={thr} title="Quarters beaten of the last four">Beat record</th><th className={cn(thr, 'hidden md:table-cell')}>Quarter</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.symbol} className="border-t border-border-subtle hover:bg-surface-3"><Sym s={r.symbol} onOpen={onOpen} /><Name n={r.name} />
          <td className="pr-2 text-text-tertiary">{r.country}</td>
          <td className={cn('text-right font-mono pl-2', tone(r.surprise))}>{signedPct(r.surprise)}</td>
          <td className="text-right font-mono pl-2 hidden lg:table-cell">{compact(r.eps_actual)} / {compact(r.eps_estimate)}</td>
          <td className="text-right font-mono pl-2">{beatRecord(r.beats_4, r.quarters)}</td>
          <td className="text-right pl-2 text-text-tertiary hidden md:table-cell">{r.last_quarter}</td>
        </tr>))}</tbody></table>);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2"><div className="text-[11px] text-text-secondary">Worldwide — largest stocks in 49 markets</div>
        <Where region={region} setRegion={setRegion} country={country} setCountry={setCountry} /></div>
      <Panel title="Price reactions to reports, last 3 weeks (outside the US)">
        {rx.loading && !rx.data && <Loading label="Measuring reactions…" />}
        <ErrorBox msg={rx.error} onRetry={rx.retry} />
        {rx.data && (rx.data.count ? (
          <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">{([['Best', rx.data.up], ['Worst', rx.data.down]] as const).map(([lbl, rows]) => (
            <div key={lbl} className="overflow-x-auto"><div className="text-[11px] text-text-tertiary mb-1">{lbl}</div>
              <table className="w-full text-2xs"><thead><tr className="text-text-tertiary"><th className={th}>Symbol</th><th className={th}>Company</th><th className={thr}>vs index</th><th className={thr}>Since</th><th className={thr}>Day</th></tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.symbol} className="border-t border-border-subtle hover:bg-surface-3"><Sym s={r.symbol} onOpen={onOpen} /><Name n={r.name} />
                    <td className={cn('text-right font-mono pl-2', tone(r.excess_return))} title={`vs ${benchName(r.benchmark)}`}>{signedPct(r.excess_return)}{!r.window_complete && ' *'}</td>
                    <td className={cn('text-right font-mono pl-2', tone(r.drift_since))}>{signedPct(r.drift_since)}</td>
                    <td className="text-right pl-2 text-text-tertiary">{r.reaction_day}</td>
                  </tr>))}</tbody></table></div>))}</div>
        ) : <p className="text-[11px] text-text-tertiary">{rx.data.note}</p>)}
        {rx.data && rx.data.count > 0 && <p className="text-[10px] text-text-tertiary mt-2">{rx.data.note} * the day after hasn&rsquo;t closed yet. US reactions: the table above, from 8-K filings.</p>}
      </Panel>
      <Panel title={su.data ? `Latest EPS surprises · ${su.data.count.toLocaleString()} stocks${su.data.beat_share != null ? ` · ${fixedDp(su.data.beat_share * 100, 0)}% beat` : ''}` : 'Latest EPS surprises'}>
        {su.loading && !su.data && <Loading label="Reading surprises…" />}
        <ErrorBox msg={su.error} onRetry={su.retry} />
        {su.data && (<>
          <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">
            <div className="overflow-x-auto"><div className="text-[11px] text-text-tertiary mb-1">Biggest beats</div>{sTable(su.data.beats)}</div>
            <div className="overflow-x-auto"><div className="text-[11px] text-text-tertiary mb-1">Biggest misses</div>{sTable(su.data.misses)}</div>
          </div>
          <p className="text-[10px] text-text-tertiary mt-2">{su.data.note}{su.data.excluded_large.length > 0 && ` Set aside: ${su.data.excluded_large.slice(0, 15).join(', ')}${su.data.excluded_large.length > 15 ? ` and ${su.data.excluded_large.length - 15} more` : ''}.`}</p>
        </>)}
      </Panel>
      <Panel title={ca.data ? `Reporting in the next 14 days · ${ca.data.count.toLocaleString()}` : 'Reporting in the next 14 days'}>
        {ca.loading && !ca.data && <Loading label="Reading the calendar…" />}
        <ErrorBox msg={ca.error} onRetry={ca.retry} />
        {ca.data && (ca.data.count ? (
          <div className="space-y-2">{byDay(ca.data.rows).map(([day, rows]) => (
            <div key={day}><div className="text-[11px] text-text-tertiary">{day} · {rows.length}</div>
              <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]">{rows.slice(0, 40).map((r) => (
                <button key={r.symbol} onClick={() => onOpen(r.symbol)} className="hover:text-bloomberg text-left" title={`${r.name ?? ''} · consensus ${r.eps_estimate != null ? compact(r.eps_estimate) : '—'} ${r.currency ?? ''} from ${r.analysts ?? '?'} analysts · beat ${beatRecord(r.beats_4, r.quarters)}`}>
                  <span className="font-mono text-text-primary">{r.symbol}</span> <span className="text-text-tertiary">{r.country}</span></button>))}
                {rows.length > 40 && <span className="text-text-tertiary">+{rows.length - 40} more</span>}</div></div>))}
            <p className="text-[10px] text-text-tertiary">{ca.data.note} Hover a name for its consensus and beat record.</p></div>
        ) : <EmptyState title="Nobody reports in the next 14 days" detail="Try a wider region." />)}
      </Panel>
    </div>
  );
}
