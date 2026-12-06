// Event-driven idea feeds (EVNT): what insiders, activists, companies and funds just did, market-wide, from SEC filings
// and free price and estimate data. Each feed shows the evidence for acting on it. A list to research, not a call.
import { Fragment, useEffect, useMemo, useState } from 'react';
import { ExternalLink, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { call } from './MyTools.lib';
import { FactorBars } from './FactorProfile';
import {
  type Company, type EarningsRow, type EventFeedsResponse, FEEDS, FLAG_SHORT, type FeedEvidence, type FeedKey, type InsiderRow,
  type RevisionRow, daysAgo, evidenceSummary, feedCounts, filterRows, fmtBp, fmtSignedPct, fmtUsd, withoutListingOnly,
} from './EventFeeds.lib';

const th = 'text-left font-normal pb-1 pr-2 whitespace-nowrap';
const thr = 'text-right font-normal pb-1 pl-2 whitespace-nowrap';
const tdr = 'text-right font-mono pl-2 whitespace-nowrap';
const tone = (v: number | null | undefined) => (v == null ? 'text-text-tertiary' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary');

function SymbolCell({ r, onOpen }: { r: Company; onOpen: (s: string) => void }) {
  return (
    <td className="py-1 pr-2 whitespace-nowrap">
      {r.symbol
        ? <button onClick={() => onOpen(r.symbol!)} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button>
        : <span className="font-mono text-text-tertiary" title="No listed ticker found for this filer">—</span>}
    </td>
  );
}
function NameCell({ r }: { r: Company }) {
  return <td className="pr-2 text-text-secondary max-w-[15rem] truncate" title={[r.name, r.sector].filter(Boolean).join(' — ')}>{r.name}</td>;
}
function ProfileCell({ r }: { r: Company }) {
  return <td className="pr-2 hidden md:table-cell"><FactorBars scores={r.profile ?? null} /></td>;
}
function Link({ url, label = 'Filing' }: { url: string; label?: string }) {
  return <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-text-tertiary hover:text-bloomberg">{label}<ExternalLink size={9} /></a>;
}

function Evidence({ e }: { e: FeedEvidence | undefined }) {
  const s = evidenceSummary(e);
  return (
    <div className="border border-border-subtle px-3 py-2 text-[11px] space-y-1">
      <div className={cn(s.tone === 'good' ? 'text-green' : s.tone === 'mixed' ? 'text-amber' : 'text-text-secondary')}>{s.text}</div>
      {e && <div className="text-text-tertiary">{e.research}</div>}
    </div>
  );
}

function InsidersTable({ rows, onOpen }: { rows: InsiderRow[]; onOpen: (s: string) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <table className="w-full text-2xs">
      <thead><tr className="text-text-tertiary">
        <th className={th}>Symbol</th><th className={th}>Company</th><th className={cn(th, 'hidden md:table-cell')} title="Value · Quality · Growth · Momentum · Low volatility within the sector">Profile</th>
        <th className={thr} title="Officers and directors buying (10% holders not counted)">Buyers</th><th className={thr}>Bought</th>
        <th className={cn(thr, 'hidden lg:table-cell')} title="Purchases as a share of market value">Of mkt cap</th>
        <th className={cn(thr, 'hidden lg:table-cell')} title="Insider sales of the same company in the window">Sold</th><th className={thr}>Last buy</th>
      </tr></thead>
      <tbody>{rows.map((r) => (<Fragment key={r.id}>
        <tr className="border-t border-border-subtle hover:bg-surface-3 cursor-pointer" onClick={() => setOpen(open === r.id ? null : r.id)}>
          <SymbolCell r={r} onOpen={onOpen} /><NameCell r={r} /><ProfileCell r={r} />
          <td className={tdr}>{r.buyers}{r.kind === 'cluster' ? '' : <span className="ml-1 text-[9px] text-text-tertiary">large</span>}{r.senior_buyer && <span className="ml-1 text-[9px] text-bloomberg" title="The CEO, CFO, president or chair is among the buyers">CEO/CFO</span>}</td>
          <td className={tdr}>{fmtUsd(r.value)}</td>
          <td className={cn(tdr, 'hidden lg:table-cell')}>{fmtBp(r.value_to_market_cap)}</td>
          <td className={cn(tdr, 'hidden lg:table-cell', r.sales_same_window ? 'text-red' : 'text-text-tertiary')}>{r.sales_same_window ? fmtUsd(r.sales_same_window) : '—'}</td>
          <td className={cn(tdr, 'text-text-tertiary')}>{r.last_date}</td>
        </tr>
        {open === r.id && (
          <tr className="bg-surface-2"><td colSpan={8} className="px-2 py-2">
            <ul className="space-y-0.5">{r.detail.map((b) => (
              <li key={b.name} className="flex flex-wrap gap-x-3 text-[10px] text-text-secondary">
                <span className="text-text-primary min-w-[10rem]">{b.name}</span><span className="text-text-tertiary min-w-[10rem]">{b.role}{b.ten_pct_only ? ' (not counted)' : ''}</span>
                <span className="font-mono">{fmtUsd(b.value)}</span>
                <span className="text-text-tertiary">{b.holding_increase == null ? 'first purchase / no prior holding reported' : `holding +${fixedDp(b.holding_increase * 100, 0)}%`}</span>
                <span className="text-text-tertiary">{b.first === b.last ? b.first : `${b.first} → ${b.last}`}</span><Link url={b.url} />
              </li>))}</ul>
          </td></tr>)}
      </Fragment>))}</tbody>
    </table>
  );
}

function EarningsTable({ rows, onOpen }: { rows: EarningsRow[]; onOpen: (s: string) => void }) {
  return (
    <table className="w-full text-2xs">
      <thead><tr className="text-text-tertiary">
        <th className={th}>Symbol</th><th className={th}>Company</th><th className={cn(th, 'hidden md:table-cell')}>Profile</th>
        <th className={thr} title="Close the day before the reaction → close the day after, minus SPY">3-day vs SPY</th>
        <th className={thr} title="Excess return since the 3-day window ended">Drift since</th>
        <th className={cn(thr, 'hidden lg:table-cell')} title="Reaction-day volume ÷ 50-day average">Volume</th>
        <th className={thr} title="First session whose prices could reflect the release (after a 4 pm filing, the next one)">Reaction day</th><th className={thr} />
      </tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.id} className="border-t border-border-subtle hover:bg-surface-3">
          <SymbolCell r={r} onOpen={onOpen} /><NameCell r={r} /><ProfileCell r={r} />
          <td className={cn(tdr, tone(r.excess_return_3d))}>{fmtSignedPct(r.excess_return_3d)}{!r.window_complete && <span className="text-[9px] text-text-tertiary" title="The day after hasn't closed yet"> *</span>}</td>
          <td className={cn(tdr, tone(r.drift_since))}>{fmtSignedPct(r.drift_since)}</td>
          <td className={cn(tdr, 'hidden lg:table-cell text-text-secondary')}>{r.volume_ratio == null ? '—' : `${fixedDp(r.volume_ratio, 1)}×`}</td>
          <td className={cn(tdr, 'text-text-tertiary')}>{r.reaction_day}</td>
          <td className="text-right pl-2 whitespace-nowrap"><Link url={r.url} label="8-K" /></td>
        </tr>))}</tbody>
    </table>
  );
}

function RevisionsTable({ rows, onOpen }: { rows: RevisionRow[]; onOpen: (s: string) => void }) {
  return (
    <table className="w-full text-2xs">
      <thead><tr className="text-text-tertiary">
        <th className={th}>Symbol</th><th className={th}>Company</th><th className={cn(th, 'hidden md:table-cell')}>Profile</th>
        <th className={thr} title="Change in the consensus next-fiscal-year EPS over 30 days">30-day change</th>
        <th className={cn(thr, 'hidden lg:table-cell')}>EPS now</th><th className={cn(thr, 'hidden lg:table-cell')}>30 days ago</th>
        <th className={thr} title="Analysts revising up / down in 30 days">Up / down</th>
      </tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.symbol} className="border-t border-border-subtle hover:bg-surface-3">
          <SymbolCell r={r} onOpen={onOpen} /><NameCell r={r} /><ProfileCell r={r} />
          <td className={cn(tdr, tone(r.revision_pct))}>{r.revision_pct > 0 ? '+' : ''}{fixedDp(r.revision_pct, 1)}%</td>
          <td className={cn(tdr, 'hidden lg:table-cell')}>{r.eps_next_fy == null ? '—' : fixedDp(r.eps_next_fy, 2)}</td>
          <td className={cn(tdr, 'hidden lg:table-cell text-text-tertiary')}>{r.eps_30d_ago == null ? '—' : fixedDp(r.eps_30d_ago, 2)}</td>
          <td className={tdr}><span className="text-green">{r.analysts_up_30d ?? '—'}</span> / <span className="text-red">{r.analysts_down_30d ?? '—'}</span></td>
        </tr>))}</tbody>
    </table>
  );
}

function Split<T>({ up, down, upTitle, downTitle, render }: { up: T[]; down: T[]; upTitle: string; downTitle: string; render: (rows: T[]) => React.ReactNode }) {
  return (
    <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">
      <Panel title={`${upTitle} · ${up.length}`}>{up.length ? <div className="overflow-x-auto">{render(up)}</div> : <EmptyState title="None" detail="Nothing in this window matches the filters." />}</Panel>
      <Panel title={`${downTitle} · ${down.length}`}>{down.length ? <div className="overflow-x-auto">{render(down)}</div> : <EmptyState title="None" detail="Nothing in this window matches the filters." />}</Panel>
    </div>
  );
}

export function EventFeedsView({ onOpen }: { onOpen: (s: string) => void }) {
  const [poll, setPoll] = useState(0);
  const q = useJSON<EventFeedsResponse>('/api/v1/mkt/events/feeds', poll);
  const d = q.data;
  const running = d?.status.state === 'running';
  useEffect(() => { setPoll(running ? 10000 : 0); }, [running]);
  const [tab, setTab] = useState<FeedKey>('insiders');
  const [sectors, setSectors] = useState<string[]>([]);
  const [coveredOnly, setCoveredOnly] = useState(false);
  const [query, setQuery] = useState('');
  const [hideListing, setHideListing] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const f = d?.feeds;
  const counts = feedCounts(f);
  const allSectors = useMemo(() => {
    const s = new Set<string>();
    if (f) [...f.insiders, ...f.activists, ...f.red_flags, ...f.earnings.up, ...f.earnings.down, ...f.funds.names, ...f.revisions.up, ...f.revisions.down]
      .forEach((r) => { if (r.sector) s.add(r.sector); });
    return [...s].sort();
  }, [f]);
  const opts = { sectors, coveredOnly, query };
  const refresh = async () => {
    try { await call('/api/v1/mkt/events/feeds/refresh', 'POST'); setPoll(10000); q.retry(); } catch (e) { setErr(errorMessage(e)); }
  };

  if (q.loading && !d) return <Loading label="Loading the event feeds…" />;
  if (q.error && !d) return <ErrorBox msg={q.error} onRetry={q.retry} />;
  if (!d) return null;
  const st = d.status;
  const statusLine = (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-text-tertiary">
      {d.coverage && <span>Filings {d.coverage.first ?? '—'} → <span className="text-text-secondary">{d.coverage.last ?? '—'}</span> · {d.coverage.form4_filings.toLocaleString()} Form 4s, {d.coverage.eightk_filings.toLocaleString()} 8-Ks, {d.coverage.d13_filings} 13Ds read
        {d.coverage.missing_days.length > 0 && <span className="text-amber" title={d.coverage.missing_days.join(', ')}> · {d.coverage.missing_days.length} days not read yet</span>}</span>}
      {d.built_at && <span>built {new Date(d.built_at).toLocaleString()}</span>}
      {running
        ? <span className="text-amber">Reading SEC filings: day {st.days_done ?? 0} of {st.days_todo ?? '?'} ({(st.filings_read ?? 0).toLocaleString()} filings)…</span>
        : <button onClick={refresh} className="inline-flex items-center gap-1 hover:text-bloomberg" title="Read any new days of SEC filings and recompute (runs every weekday morning)"><RefreshCw size={11} />Update now</button>}
      {st.error && <span className="text-red">Last build failed: {st.error}</span>}
    </div>
  );
  if (!d.available || !f) return (
    <div className="space-y-3">{statusLine}<ErrorBox msg={err} />
      <EmptyState title={running ? 'Reading the last 30 days of SEC filings…' : 'The event feeds haven’t been built yet'} detail={d.reason ?? 'Select “Update now” above.'} />
    </div>
  );

  const feed = FEEDS.find((x) => x.key === tab)!;
  const ev = d.evidence?.[tab];
  return (
    <div className="space-y-3">
      {statusLine}
      <ErrorBox msg={err} />
      <div className="mkt-summary-grid">
        <MarketStatCard label="Insider clusters" value={String(f.insiders.filter((r) => r.kind === 'cluster').length)} note={`plus ${f.insiders.filter((r) => r.kind === 'large').length} large single buys`} />
        <MarketStatCard label="New 13D stakes" value={String(f.activists.length)} note={`last ${d.coverage?.window_days ?? 30} days`} />
        <MarketStatCard label="8-K red flags" value={String(f.red_flags.length)} note={`${f.red_flags.filter((r) => r.items.includes('4.02')).length} restatements`} />
        <MarketStatCard label="Earnings releases" value={String(f.earnings.count ?? 0)} note={`priced through ${f.earnings.price_date ?? '—'}`} />
      </div>
      <div className="mkt-controls flex flex-wrap gap-1 text-xs" role="tablist">
        {FEEDS.map((x) => (
          <button key={x.key} role="tab" aria-selected={tab === x.key} onClick={() => setTab(x.key)} title={x.desc}
            className={cn('px-2.5 py-1 border', tab === x.key ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>
            {x.label} <span className="text-text-tertiary">{counts[x.key]}</span></button>))}
      </div>
      <div className="flex flex-wrap items-center gap-1 text-2xs">
        <input aria-label="Filter by symbol or name" placeholder="Symbol or name" value={query} onChange={(e) => setQuery(e.target.value)}
          className="bg-surface-1 border border-border px-2 py-0.5 text-xs font-mono text-text-primary w-40 mr-2" />
        {allSectors.map((s) => { const on = sectors.includes(s); return (
          <button key={s} onClick={() => setSectors(on ? sectors.filter((x) => x !== s) : [...sectors, s])}
            className={cn('px-2 py-0.5 border', on ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>{s}</button>); })}
        {sectors.length > 0 && <button onClick={() => setSectors([])} className="text-text-tertiary hover:text-text-primary ml-1">All sectors</button>}
        <label className="ml-3 inline-flex items-center gap-1 text-[11px] text-text-secondary" title="Only companies in the fundamental screener (US-listed SEC filers with current statements), which have a sector and factor profile">
          <input type="checkbox" checked={coveredOnly} onChange={(e) => setCoveredOnly(e.target.checked)} />With fundamentals only</label>
      </div>
      <p className="text-[11px] text-text-secondary">{feed.desc}</p>
      <Evidence e={ev} />

      {tab === 'insiders' && (() => { const rows = filterRows(f.insiders, opts); return (
        <Panel title={`Insider buying · ${rows.length}`}>{rows.length
          ? <div className="overflow-x-auto"><InsidersTable rows={rows} onOpen={onOpen} /></div>
          : <EmptyState title="No insider buying matches" detail="Clear the filters, or wait for more days of filings to be read." />}
          <p className="text-[10px] text-text-tertiary mt-2">Open-market or private purchases (Form 4 code P) by officers and directors, filed in the window; a trade reported by several related owners counts once. Select a row for each buyer. Purchases rarely follow pre-set 10b5-1 plans; sales often do.</p>
        </Panel>); })()}

      {tab === 'activists' && (() => { const rows = filterRows(f.activists, opts); return (
        <Panel title={`New Schedule 13D filings · ${rows.length}`}>{rows.length ? (
          <div className="overflow-x-auto"><table className="w-full text-2xs">
            <thead><tr className="text-text-tertiary"><th className={th}>Symbol</th><th className={th}>Company</th><th className={cn(th, 'hidden md:table-cell')}>Profile</th><th className={th}>Filed by</th><th className={thr}>Filed</th><th className={thr} /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="border-t border-border-subtle hover:bg-surface-3">
                <SymbolCell r={r} onOpen={onOpen} /><NameCell r={r} /><ProfileCell r={r} />
                <td className="pr-2 text-text-primary max-w-[16rem] truncate" title={r.filer ?? ''}>{r.filer}</td>
                <td className={cn(tdr, 'text-text-tertiary')}>{r.filed}<span className="ml-1 text-[9px]">{daysAgo(r.filed)}d</span></td>
                <td className="text-right pl-2 whitespace-nowrap"><Link url={r.url} label="13D" /></td>
              </tr>))}</tbody></table></div>
        ) : <EmptyState title="No new 13D stakes match" detail="Clear the filters." />}
          <p className="text-[10px] text-text-tertiary mt-2">First filings only (amendments left out). Many 13Ds come from founders, strategic buyers or lenders rather than activists: read the filer and its stated purpose (Item 4).</p>
        </Panel>); })()}

      {tab === 'red_flags' && (() => {
        const all = filterRows(f.red_flags, opts);
        const rows = hideListing ? withoutListingOnly(all) : all;
        const hidden = all.length - rows.length;
        return (
        <Panel title={`8-K red flags · ${rows.length}`} right={
          <label className="inline-flex items-center gap-1 text-[11px] text-text-secondary" title="Notices that the company fails a listing rule (often a share price under $1) and nothing else — frequent among microcaps">
            <input type="checkbox" checked={hideListing} onChange={(e) => setHideListing(e.target.checked)} />Hide listing notices{hidden ? ` (${hidden})` : ''}</label>}>{rows.length ? (
          <div className="overflow-x-auto"><table className="w-full text-2xs">
            <thead><tr className="text-text-tertiary"><th className={th}>Symbol</th><th className={th}>Company</th><th className={cn(th, 'hidden md:table-cell')}>Profile</th><th className={th}>What was reported</th><th className={thr}>Filed</th><th className={thr} /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="border-t border-border-subtle hover:bg-surface-3">
                <SymbolCell r={r} onOpen={onOpen} /><NameCell r={r} /><ProfileCell r={r} />
                <td className="pr-2">{r.items.map((c, i) => (
                  <span key={c} className={cn('inline-block mr-1 mb-0.5 px-1 border text-[10px] whitespace-nowrap', r.severity <= 2 && i === 0 ? 'border-red/60 text-red' : 'border-amber/50 text-amber')} title={`Item ${c}: ${r.labels[i]}`}>{FLAG_SHORT[c] ?? r.labels[i]}</span>))}</td>
                <td className={cn(tdr, 'text-text-tertiary')}>{r.filed}</td>
                <td className="text-right pl-2 whitespace-nowrap"><Link url={r.url} label="8-K" /></td>
              </tr>))}</tbody></table></div>
        ) : <EmptyState title="No red flags match" detail={hidden ? 'Only listing notices matched \u2014 untick \u201cHide listing notices\u201d.' : 'Clear the filters.'} />}
          <p className="text-[10px] text-text-tertiary mt-2">From the item numbers the company tagged on its 8-K. Delisting notices are frequent among small caps (a share price under $1 for 30 days triggers one); an impairment or restructuring can be routine at a large company.</p>
        </Panel>); })()}

      {tab === 'earnings' && <Split up={filterRows(f.earnings.up, opts)} down={filterRows(f.earnings.down, opts)}
        upTitle="Best reactions" downTitle="Worst reactions" render={(rows) => <EarningsTable rows={rows} onOpen={onOpen} />} />}
      {tab === 'earnings' && <p className="text-[10px] text-text-tertiary">US-listed stocks over $5 trading at least $5m a day, from the Massive daily price store. * the day after the reaction hasn&rsquo;t closed yet, so the window is shorter. {f.earnings.error ? `Prices unavailable: ${f.earnings.error}` : ''}</p>}

      {tab === 'funds' && (() => { const rows = filterRows(f.funds.names, opts); return (
        <Panel title={`New in fundamental funds’ latest 13F · ${rows.length}`}>{rows.length ? (
          <div className="overflow-x-auto"><table className="w-full text-2xs">
            <thead><tr className="text-text-tertiary"><th className={th}>Symbol</th><th className={th}>Company</th><th className={cn(th, 'hidden md:table-cell')}>Profile</th><th className={th}>Funds adding (weight in portfolio)</th><th className={thr}>Funds</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="border-t border-border-subtle hover:bg-surface-3">
                <SymbolCell r={r} onOpen={onOpen} /><NameCell r={r} /><ProfileCell r={r} />
                <td className="pr-2 text-text-secondary">{r.funds.map((x) => (
                  <span key={x.name} className="mr-2 whitespace-nowrap" title={`Quarter ${x.period}, filed ${x.filed}${x.certainly_new ? '' : ' — may have grown into the top 60 rather than be new'}`}>{x.name} <span className="font-mono text-text-tertiary">{fixedDp(x.weight * 100, 1)}%</span>{!x.certainly_new && <span className="text-text-tertiary">?</span>}</span>))}</td>
                <td className={tdr}>{r.n_funds}</td>
              </tr>))}</tbody></table></div>
        ) : <EmptyState title="No new fund positions" detail={f.funds.note ?? f.funds.error ?? 'No tracked fund filed a new 13F in the last 120 days.'} />}
          <p className="text-[10px] text-text-tertiary mt-2">Quarter-end holdings filed up to 45 days later; the fund may have sold since. Only each filing&rsquo;s 60 largest positions are compared, so ? marks a fund with more holdings than that, where the name may have grown into its top 60. {f.funds.funds?.length ? `Funds read: ${f.funds.funds.map((x) => `${x.name} (${x.period})`).join(', ')}.` : ''}</p>
        </Panel>); })()}

      {tab === 'revisions' && (f.revisions.error
        ? <ErrorBox msg={`Estimate revisions unavailable: ${f.revisions.error}`} />
        : <Split up={filterRows(f.revisions.up, opts)} down={filterRows(f.revisions.down, opts)} upTitle="Estimates rising" downTitle="Estimates falling"
            render={(rows) => <RevisionsTable rows={rows} onOpen={onOpen} />} />)}
      {tab === 'revisions' && !f.revisions.error && <p className="text-[10px] text-text-tertiary">S&amp;P 500 members, Yahoo Finance consensus{f.revisions.computed_at ? ` as of ${new Date(f.revisions.computed_at).toLocaleString()}` : ''}. A change from a tiny base (EPS near zero) looks large; check the levels.</p>}

      <p className="text-[10px] text-text-tertiary">Profile bars: value, quality, growth, momentum and low volatility within the sector, from the fundamental screener (FSCR) — descriptive, not a forecast. {d.method} Source: {d.source}.</p>
    </div>
  );
}
