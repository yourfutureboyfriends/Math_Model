// Short-side screen (SHRT): US stocks ranked on deteriorating fundamentals, balance-sheet stress, valuation and weak
// trend within their sector, with short interest, borrow cost, insider selling and 8-K red flags alongside.
// A list to research, not a recommendation; the combined score is untested.
import { Fragment, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { FactorBars } from './FactorProfile';
import { fmtSignedPct, fmtUsd } from './EventFeeds.lib';
import { testsSummary, verdictText } from './FundamentalScreener.lib';
import {
  CAP_OPTIONS, DEFAULT_FILTERS, PART_KEYS, type PartKey, type ShortFilters, type ShortResult, type ShortRow, type SortKey,
  cautions, feeText, scoreTone, shortText, toQuery,
} from './ShortScreen.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const PAGE = 100;
const PART_SHORT: Record<PartKey, string> = { deteriorating: 'Det', balance_sheet: 'BS', expensive: 'Exp', trend: 'Trend' };

function Detail({ r, parts }: { r: ShortRow; parts: ShortResult['parts'] }) {
  const warn = cautions(r);
  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 text-[11px] max-w-5xl">
      <div className="max-w-[18rem]">
        <div className="text-text-tertiary mb-1">Why it scores</div>
        {PART_KEYS.map((k) => (
          <div key={k} className="flex justify-between gap-2"><span className="text-text-secondary" title={r.basis === 'world' ? parts[k]?.desc_world : parts[k]?.desc}>{parts[k]?.label ?? k}</span>
            <span className={cn('font-mono', scoreTone(r.parts[k]))}>{r.parts[k] == null ? '—' : fixedDp(r.parts[k]!, 0)}</span></div>))}
        <div className="mt-1 flex items-center gap-2 text-text-tertiary">Profile <FactorBars scores={r.profile} /></div>
      </div>
      <div>
        <div className="text-text-tertiary mb-1">Short interest and borrow</div>
        {r.short ? <div className="text-text-secondary">{r.short.shares_short != null && <>{(r.short.shares_short / 1e6).toLocaleString(undefined, { maximumFractionDigits: 1 })}m shares short · </>}
          {r.short.below_threshold != null ? `below ${fixedDp(r.short.below_threshold * 100, 1)}% of shares (none disclosed)` : r.short.pct_shares != null ? `${fixedDp(r.short.pct_shares * 100, 1)}% of shares` : ''}
          {r.short.days_to_cover != null && <> · {fixedDp(r.short.days_to_cover, 1)} days to cover</>}
          {r.short.change_pct != null && <> · {r.short.change_pct > 0 ? '+' : ''}{fixedDp(r.short.change_pct, 0)}% vs prior report</>}</div>
          : <div className="text-text-tertiary">{r.basis === 'world' ? 'No public short-position figure for this market' : 'No FINRA short-interest record'}</div>}
        <div className="text-text-secondary">Borrow: {feeText(r.borrow)}{r.borrow?.tier ? ` (${r.borrow.tier})` : ''}{r.borrow?.available_label ? ` · ${r.borrow.available_label} shares lendable` : ''}</div>
        {warn.length > 0 && <ul className="mt-1 space-y-0.5">{warn.map((w) => <li key={w} className="text-amber">⚠ {w}</li>)}</ul>}
      </div>
      <div>
        <div className="text-text-tertiary mb-1">Events, last 30 days</div>
        {r.basis === 'world' && <div className="text-text-tertiary">Insider and 8-K events come from SEC filings — US-listed companies only.</div>}
        {r.insider_selling ? <div className="text-text-secondary">Insiders sold {fmtUsd(r.insider_selling.value)} ({r.insider_selling.sellers} {r.insider_selling.sellers === 1 ? 'person' : 'people'}),
          {' '}{fmtUsd(r.insider_selling.unplanned_value)} not under a 10b5-1 plan · <a href={r.insider_selling.url} target="_blank" rel="noreferrer" className="hover:text-bloomberg">Form 4</a></div>
          : r.basis !== 'world' && <div className="text-text-tertiary">No open-market insider sales</div>}
        {r.red_flags.map((f) => (
          <div key={f.url} className="text-red">{f.labels.join('; ')} · {f.filed} · <a href={f.url} target="_blank" rel="noreferrer" className="hover:text-bloomberg">8-K</a></div>))}
        {!r.red_flags.length && r.basis !== 'world' && <div className="text-text-tertiary">No 8-K red flags</div>}
      </div>
    </div>
  );
}

export function ShortScreenView({ onOpen }: { onOpen: (s: string) => void }) {
  const [f, setF] = useState<ShortFilters>(DEFAULT_FILTERS);
  const [draft, setDraft] = useState<ShortFilters>(DEFAULT_FILTERS);
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const q = useJSON<ShortResult>(`/api/v1/mkt/short-screen?${toQuery(f, offset, PAGE)}`);
  const d = q.data;
  const apply = (next: Partial<ShortFilters> = {}) => { const n = { ...draft, ...next }; setDraft(n); setF(n); setOffset(0); setOpen(null); };
  const sortBy = (s: SortKey) => apply({ sort: s });

  if (q.loading && !d) return <Loading label="Scoring every covered US stock…" />;
  if (q.error && !d) return <ErrorBox msg={q.error} onRetry={q.retry} />;
  if (!d) return null;
  const ev = d.evidence;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-text-tertiary">
        <span>US: SEC figures {d.built_at ? new Date(d.built_at).toLocaleDateString() : '—'} · prices {d.price_date ?? '—'} · FINRA short interest settled {d.short_interest_date ?? '—'} · borrow {d.borrow_as_of ?? '—'} · other markets: Yahoo figures {d.world_date ?? '—'}</span>
        {d.notes.map((n) => <span key={n} className="text-amber">{n}</span>)}
      </div>
      <Panel title="Short-side screen — largest stocks in 49 markets">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="text-[10px] uppercase text-text-tertiary">Size
            <select value={draft.minCap} onChange={(e) => apply({ minCap: Number(e.target.value) })} className={cn(inp, 'ml-1')}>
              {CAP_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label className="text-[10px] uppercase text-text-tertiary" title="Leave out stocks costlier than this to borrow, or not in IBKR's loan file">Max borrow %
            <input value={draft.maxFee} onChange={(e) => setDraft({ ...draft, maxFee: e.target.value })} placeholder="any" className={cn(inp, 'ml-1 w-16')} /></label>
          <label className="text-[10px] uppercase text-text-tertiary" title="Shares sold short as a % of shares outstanding">Min short %
            <input value={draft.minShortPct} onChange={(e) => setDraft({ ...draft, minShortPct: e.target.value })} placeholder="any" className={cn(inp, 'ml-1 w-16')} /></label>
          <label className="inline-flex items-center gap-1 text-[11px] text-text-secondary"><input type="checkbox" checked={draft.exFin} onChange={(e) => apply({ exFin: e.target.checked })} />Exclude financials &amp; real estate</label>
          <label className="inline-flex items-center gap-1 text-[11px] text-text-secondary" title="Only stocks with an 8-K red flag or insider sales outside a 10b5-1 plan in the last 30 days">
            <input type="checkbox" checked={draft.eventsOnly} onChange={(e) => apply({ eventsOnly: e.target.checked })} />With recent events</label>
          <button onClick={() => apply()} className="px-4 py-1.5 text-xs bg-bloomberg text-bg">Apply</button>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1 text-2xs">
          <span className="text-text-tertiary mr-1 text-xs">Sectors</span>
          {d.sectors.map((s) => { const on = draft.sectors.includes(s); return (
            <button key={s} onClick={() => apply({ sectors: on ? draft.sectors.filter((x) => x !== s) : [...draft.sectors, s] })}
              className={cn('px-2 py-0.5 border', on ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{s}</button>); })}
          {draft.sectors.length > 0 && <button onClick={() => apply({ sectors: [] })} className="text-text-tertiary hover:text-text-primary ml-1">All sectors</button>}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1 text-2xs">
          <span className="text-text-tertiary mr-1 text-xs">Regions</span>
          {Object.keys(d.markets ?? {}).map((reg) => { const on = draft.regions.includes(reg); return (
            <button key={reg} onClick={() => apply({ regions: on ? draft.regions.filter((x) => x !== reg) : [...draft.regions, reg], countries: [] })}
              className={cn('px-2 py-0.5 border', on ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{reg}</button>); })}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-1 text-2xs">
          <span className="text-text-tertiary mr-1 text-xs">Markets</span>
          {Object.entries(d.markets ?? {}).filter(([reg]) => !draft.regions.length || draft.regions.includes(reg)).flatMap(([, cs]) => cs).map(([c, n]) => { const on = draft.countries.includes(c); return (
            <button key={c} title={`${n} stocks scored`} onClick={() => apply({ countries: on ? draft.countries.filter((x) => x !== c) : [...draft.countries, c] })}
              className={cn('px-1.5 py-0.5 border font-mono', on ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{c}</button>); })}
          {(draft.countries.length > 0 || draft.regions.length > 0) && <button onClick={() => apply({ countries: [], regions: [] })} className="text-text-tertiary hover:text-text-primary ml-1">All markets</button>}
        </div>
      </Panel>

      <div className="border border-border-subtle px-3 py-2 text-[11px] space-y-1">
        <div className="flex flex-wrap gap-1 items-center">
          <span className="text-text-tertiary mr-1">What the lab found for each part&rsquo;s factor (long side):</span>
          {PART_KEYS.map((k) => { const e = ev.parts[k]; return (
            <span key={k} title={testsSummary(e.tests)} className={cn('px-1.5 py-0.5 border text-[10px]', e.verdict === 'supported' ? 'border-green/50 text-green' : e.verdict === 'weak' ? 'border-amber/50 text-amber' : 'border-border text-text-tertiary')}>
              {d.parts[k].label}: {verdictText(e.verdict).replace('Lab: ', '')}</span>); })}
        </div>
        <div className="text-text-secondary">{ev.composite}</div>
        <div className="text-text-tertiary">{ev.short_interest} {ev.borrow}</div>
      </div>

      <div className="mkt-summary-grid">
        <MarketStatCard label="Matching" value={d.matched.toLocaleString()} note={`of ${d.total.toLocaleString()} scored stocks`} />
        <MarketStatCard label="Score 75+" value={d.rows.filter((r) => r.score >= 75).length.toLocaleString()} note="on this page" />
        <MarketStatCard label="With events" value={d.rows.filter((r) => r.red_flags.length || r.insider_selling?.unplanned_value).length.toLocaleString()} note="red flag or unplanned insider sales, this page" />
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
                <th className="text-left font-normal pb-1 pr-2">Symbol</th><th className="text-left font-normal pr-2">Company</th><th className="text-left font-normal pr-2" title="Market · figures from SEC filings (US) or Yahoo (elsewhere)">Mkt</th>
                <th className="text-right font-normal pl-2 cursor-pointer hover:text-text-primary" onClick={() => sortBy('score')} title="Average of the four parts, 0–100 (100 = most short-side features)">Score{f.sort === 'score' ? ' ↓' : ''}</th>
                {PART_KEYS.map((k) => <th key={k} className="text-right font-normal pl-2 hidden md:table-cell cursor-pointer hover:text-text-primary" title={d.parts[k].desc} onClick={() => sortBy(k)}>{PART_SHORT[k]}{f.sort === k ? ' ↓' : ''}</th>)}
                <th className="text-right font-normal pl-2 cursor-pointer hover:text-text-primary" onClick={() => sortBy('short_pct')} title="Shares short ÷ shares outstanding (FINRA)">Short %{f.sort === 'short_pct' ? ' ↓' : ''}</th>
                <th className="text-right font-normal pl-2 cursor-pointer hover:text-text-primary" onClick={() => sortBy('borrow_fee')} title="Annual borrow fee at IBKR">Borrow{f.sort === 'borrow_fee' ? ' ↓' : ''}</th>
                <th className="text-right font-normal pl-2 hidden lg:table-cell cursor-pointer hover:text-text-primary" onClick={() => sortBy('market_cap')}>Size{f.sort === 'market_cap' ? ' ↓' : ''}</th>
                <th className="text-left font-normal pl-2">Events</th>
              </tr></thead>
              <tbody>{d.rows.map((r) => (<Fragment key={r.symbol}>
                <tr className="border-t border-border-subtle hover:bg-surface-3 cursor-pointer" onClick={() => setOpen(open === r.symbol ? null : r.symbol)}>
                  <td className="py-1 pr-2 whitespace-nowrap"><button onClick={(e) => { e.stopPropagation(); onOpen(r.symbol); }} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button></td>
                  <td className="pr-2 text-text-secondary max-w-[14rem] truncate" title={[r.name, r.sector, r.industry].filter(Boolean).join(' — ')}>{r.name}</td>
                  <td className="pr-2 text-text-tertiary whitespace-nowrap" title={r.basis === 'world' ? 'Yahoo figures, ranked within the global sector' : 'SEC filings, ranked among US filers'}>{r.country}</td>
                  <td className={cn('text-right font-mono pl-2', scoreTone(r.score))}>{fixedDp(r.score, 0)}</td>
                  {PART_KEYS.map((k) => <td key={k} className={cn('text-right font-mono pl-2 hidden md:table-cell', scoreTone(r.parts[k]))}>{r.parts[k] == null ? '—' : fixedDp(r.parts[k]!, 0)}</td>)}
                  <td className="text-right font-mono pl-2" title={r.short?.below_threshold != null ? 'Below the level the regulator publishes' : undefined}>{shortText(r.short)}</td>
                  <td className={cn('text-right font-mono pl-2 whitespace-nowrap', !r.borrow || (r.borrow.fee ?? 0) >= 5 ? 'text-amber' : 'text-text-secondary')}>{feeText(r.borrow)}</td>
                  <td className="text-right font-mono pl-2 hidden lg:table-cell text-text-tertiary">{fmtUsd(r.market_cap)}</td>
                  <td className="pl-2 whitespace-nowrap">
                    {r.red_flags.length > 0 && <span className="mr-1 px-1 border border-red/60 text-red text-[9px]" title={r.red_flags.map((x) => x.labels.join('; ')).join(' | ')}>8-K</span>}
                    {(r.insider_selling?.unplanned_value ?? 0) > 0 && <span className="px-1 border border-amber/50 text-amber text-[9px]" title={`Insiders sold ${fmtUsd(r.insider_selling!.unplanned_value)} outside 10b5-1 plans`}>Insider sales</span>}
                    {cautions(r).length > 0 && <span className="ml-1 text-amber" title={cautions(r).join(' · ')}>⚠</span>}
                  </td>
                </tr>
                {open === r.symbol && <tr className="bg-surface-2"><td colSpan={12} className="px-2 py-2"><Detail r={r} parts={d.parts} />
                  {r.basis === 'world'
                    ? <div className="mt-2 text-[10px] text-text-tertiary">12-month return {fmtSignedPct(r.metrics.change_52w ?? null, 0)} · Yahoo figures recorded {d.world_date ?? '—'}, ranked within the global sector</div>
                    : <div className="mt-2 text-[10px] text-text-tertiary">12-1 month return {fmtSignedPct(r.metrics.ret_12_1 ?? null, 0)} · figures as of {r.period_end ?? '—'} · <a href={`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${r.cik}&type=&dateb=&owner=include&count=40`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 hover:text-bloomberg">Filings<ExternalLink size={9} /></a></div>}</td></tr>}
              </Fragment>))}</tbody>
            </table>
          </div>
        ) : <EmptyState title="Nothing matches" detail="Lower the size floor, raise the borrow limit or clear the sector and event filters." />}
        <p className="text-[10px] text-text-tertiary mt-2">{d.method} Select a row for the reasons, costs and events. A high score is a reason to research a short, not to place one: costs, crowding and catalysts decide the trade. Source: {d.source}.</p>
      </Panel>
    </div>
  );
}
