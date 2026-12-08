// Crowding (CRWD): how one-sided positioning is in the largest stocks of 49 markets — crowded longs (everyone owns and
// likes it), crowded shorts (heavily shorted, costly to borrow) and contested names — ranked within each market.
// Describes positioning risk; not a forecast of direction.
import { Fragment, useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { type CrowdResult, type CrowdRow, type Side, labelTone, marketsByRegion, pctText, scoreTone, topParts } from './Crowding.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const SIDES: [Side, string, string][] = [
  ['long', 'Crowded longs', 'Analysts nearly all on buy, strong run-up, stretched above the 200-day average, widely owned, little short interest'],
  ['short', 'Crowded shorts', 'Heavily shorted, many days to cover, costly to borrow, weak 12-month return'],
  ['contested', 'Contested', 'Crowded on both sides at once'],
];

function Detail({ r, d }: { r: CrowdRow; d: CrowdResult }) {
  const i = r.inputs;
  const src = i.short_market ? d.short_sources[i.short_market] : null;
  const part = (lbl: string, v: number | null) => (
    <div key={lbl} className="flex justify-between gap-2"><span className="text-text-tertiary">{lbl}</span><span className={cn('font-mono', scoreTone(v))}>{v == null ? '—' : Math.round(v)}</span></div>);
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-[11px] max-w-5xl">
      <div><div className="text-text-tertiary mb-1">Long side (rank within {r.rank_group.replace('region:', '')})</div>
        {Object.entries(d.long_parts).map(([k, lbl]) => part(lbl, r.long_parts[k]))}</div>
      <div><div className="text-text-tertiary mb-1">Short side</div>
        {r.short == null ? <div className="text-text-tertiary">{i.short_market ? 'No short position published for this listing today.' : 'No free short-position data for this market.'}</div>
          : Object.entries(d.short_parts).map(([k, lbl]) => part(lbl, r.short_parts[k]))}</div>
      <div><div className="text-text-tertiary mb-1">Inputs</div>
        <div>Analysts on buy {pctText(i.buy_share)}{i.ratings ? ` of ${i.ratings}` : ''}</div>
        <div>12-month return {pctText(i.change_52w, 0, true)} · vs 200-day avg {pctText(i.stretch, 0, true)}</div>
        <div>Institutions own {pctText(i.held_institutions)}</div>
        <div>Short interest {pctText(i.short_pct, 1)}{i.days_to_cover != null ? ` · ${fixedDp(i.days_to_cover, 1)} days to cover` : ''}{i.borrow_fee != null ? ` · borrow ${fixedDp(i.borrow_fee, i.borrow_fee < 10 ? 2 : 0)}%` : ''}</div>
        {src && <div className="text-text-tertiary mt-1">{src.source}{src.as_of ? `, as of ${src.as_of}` : ''}</div>}
      </div>
    </div>
  );
}

export function CrowdingView({ onOpen }: { onOpen: (s: string) => void }) {
  const [side, setSide] = useState<Side>('long');
  const [region, setRegion] = useState('');
  const [country, setCountry] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const q = new URLSearchParams({ side, limit: '100', ...(region ? { region } : {}), ...(country ? { country } : {}) });
  const res = useJSON<CrowdResult>(`/api/v1/mkt/crowding?${q}`);
  const d = res.data;
  if (res.loading && !d) return <Loading label="Ranking crowding across markets…" />;
  if (res.error && !d) return <ErrorBox msg={res.error} onRetry={res.retry} />;
  if (!d) return null;
  const regions = marketsByRegion(d.markets);
  const sideMeta = SIDES.find((s) => s[0] === side)!;
  return (
    <div className="space-y-3">
      <div className="text-[11px] text-text-tertiary">Snapshot {d.date} · short data: {Object.entries(d.short_sources).map(([k, v]) => (
        <span key={k} className={cn('ml-1', v.ok ? 'text-text-secondary' : 'text-red')} title={v.error ?? v.source}>{k} {v.as_of ?? (v.ok ? '' : 'unavailable')}</span>))}</div>
      <div className="mkt-summary-grid">
        <MarketStatCard label="Crowded longs" value={d.markets.reduce((a, m) => a + m.crowded_long, 0).toLocaleString()} note="long score 80+" />
        <MarketStatCard label="Crowded shorts" value={d.markets.reduce((a, m) => a + m.crowded_short, 0).toLocaleString()} note="short score 80+ (5 markets)" />
        <MarketStatCard label="Stocks scored" value={d.markets.reduce((a, m) => a + m.long_scored, 0).toLocaleString()} note={`in ${d.markets.filter((m) => m.long_scored).length} markets`} />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <div className="flex border border-border" role="tablist">{SIDES.map(([k, lbl, desc]) => (
          <button key={k} role="tab" aria-selected={side === k} title={desc} onClick={() => { setSide(k); setOpen(null); }}
            className={cn('px-3 py-1', side === k ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary')}>{lbl}</button>))}</div>
        <select aria-label="Region" value={region} onChange={(e) => { setRegion(e.target.value); setCountry(''); }} className={inp}>
          <option value="">All regions</option>{regions.map(([r]) => <option key={r} value={r}>{r}</option>)}</select>
        <select aria-label="Market" value={country} onChange={(e) => setCountry(e.target.value)} className={inp}>
          <option value="">All markets</option>
          {regions.filter(([r]) => !region || r === region).map(([r, ms]) => (
            <optgroup key={r} label={r}>{ms.map((m) => <option key={m.country ?? '?'} value={m.country ?? ''}>{m.country} ({m.stocks})</option>)}</optgroup>))}
        </select>
      </div>
      <p className="text-[11px] text-text-secondary">{sideMeta[2]}.{side !== 'long' && ' Short scores exist only where short positions are published: US, UK, Hong Kong, Japan, Australia.'}</p>
      <Panel title={`${sideMeta[1]} · ${d.matched.toLocaleString()}`}>
        {d.rows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-2xs">
              <thead><tr className="text-text-tertiary">
                <th className="text-left font-normal pb-1 pr-2">Symbol</th><th className="text-left font-normal pr-2">Company</th><th className="text-left font-normal pr-2">Mkt</th>
                <th className="text-right font-normal pl-2">Long</th><th className="text-right font-normal pl-2">Short</th>
                <th className="text-left font-normal pl-2 hidden md:table-cell">Driven by</th>
                <th className="text-right font-normal pl-2 hidden lg:table-cell">Buy %</th><th className="text-right font-normal pl-2 hidden lg:table-cell">12m</th>
                <th className="text-right font-normal pl-2">Short %</th>
              </tr></thead>
              <tbody>{d.rows.map((r) => (<Fragment key={r.symbol}>
                <tr className="border-t border-border-subtle hover:bg-surface-3 cursor-pointer" onClick={() => setOpen(open === r.symbol ? null : r.symbol)}>
                  <td className="py-1 pr-2 whitespace-nowrap"><button onClick={(e) => { e.stopPropagation(); onOpen(r.symbol); }} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button>
                    {r.label && <span className={cn('ml-1 px-1 border text-[9px]', labelTone(r.label))}>{r.label}</span>}</td>
                  <td className="pr-2 text-text-secondary max-w-[14rem] truncate" title={[r.name, r.sector].filter(Boolean).join(' — ')}>{r.name}</td>
                  <td className="pr-2 text-text-tertiary">{r.country}</td>
                  <td className={cn('text-right font-mono pl-2', scoreTone(r.long))}>{r.long == null ? '—' : Math.round(r.long)}</td>
                  <td className={cn('text-right font-mono pl-2', scoreTone(r.short))}>{r.short == null ? '—' : Math.round(r.short)}</td>
                  <td className="pl-2 text-text-tertiary hidden md:table-cell truncate max-w-[16rem]">{topParts(side === 'short' ? r.short_parts : r.long_parts, side === 'short' ? d.short_parts : d.long_parts, 2).join(' · ')}</td>
                  <td className="text-right font-mono pl-2 hidden lg:table-cell">{pctText(r.inputs.buy_share)}</td>
                  <td className="text-right font-mono pl-2 hidden lg:table-cell">{pctText(r.inputs.change_52w, 0, true)}</td>
                  <td className="text-right font-mono pl-2">{pctText(r.inputs.short_pct, 1)}</td>
                </tr>
                {open === r.symbol && <tr className="bg-surface-2"><td colSpan={9} className="px-2 py-2"><Detail r={r} d={d} /></td></tr>}
              </Fragment>))}</tbody>
            </table>
          </div>
        ) : <EmptyState title="Nothing here" detail={side === 'contested' ? 'No stock is crowded on both sides in this selection.' : 'Try another market or region.'} />}
        <p className="text-[10px] text-text-tertiary mt-2">{d.method} Select a row for every part and the raw inputs.</p>
      </Panel>
      <div className="border border-border-subtle px-3 py-2 text-[11px] text-text-secondary">{d.evidence}</div>
      <Panel title="Coverage by market">
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">{regions.map(([r, ms]) => (
          <div key={r}><div className="text-[11px] text-text-tertiary mb-1">{r}</div>
            <table className="w-full text-2xs"><tbody>{ms.map((m) => (
              <tr key={m.country ?? '?'} className="border-t border-border-subtle">
                <td className="py-0.5 font-mono text-text-primary">{m.country}</td>
                <td className="text-right font-mono" title="Stocks with a long score / in the universe">{m.long_scored}/{m.stocks}</td>
                <td className="text-right font-mono text-text-tertiary pl-2" title="Stocks with a short score">{m.short_scored ? `${m.short_scored} short` : '—'}</td>
              </tr>))}</tbody></table></div>))}</div>
        <p className="text-[10px] text-text-tertiary mt-2">Long scored / stocks, and stocks with a short score. Source: {d.source}.</p>
      </Panel>
    </div>
  );
}
