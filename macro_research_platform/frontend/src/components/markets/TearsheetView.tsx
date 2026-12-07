// Stock tearsheet (TEAR): one printable page on one company — profile, price, fundamentals and factor profile, earnings,
// analysts, short side, ownership and recent filing events — each block with its source, or why it is missing.
import { ExternalLink, Printer } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { ErrorBox, Loading } from './shared';
import { useJSON } from './shared.lib';
import { fmtUsd } from './EventFeeds.lib';
import { type Section, type Tearsheet, benchName, linePath, metricText, missing, pct, pctTone, ratingChange, targetMove } from './Tearsheet.lib';

const LABEL: Record<string, string> = {
  company: 'Company', price: 'Price', fundamentals: 'Fundamentals', estimates: 'Estimates', earnings: 'Earnings', analysts: 'Analysts',
  short_side: 'Short side', positioning: 'Positioning', ownership: 'Ownership', events: 'Recent filings',
};
const PRINT_CSS = `@media print {
  body.print-tearsheet * { visibility: hidden !important; }
  body.print-tearsheet #tearsheet, body.print-tearsheet #tearsheet * { visibility: visible !important; }
  body.print-tearsheet #tearsheet { position: absolute; left: 0; top: 0; width: 100%; padding: 12mm; background: white; color: black; }
  body.print-tearsheet #tearsheet .no-print { display: none !important; }
  @page { size: A4; margin: 8mm; }
}`;

function Block({ title, s, children, className }: { title: string; s: Section<unknown>; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn('border border-border-subtle p-3 break-inside-avoid', className)}>
      <h3 className="text-[11px] uppercase tracking-wide text-text-tertiary mb-2 flex justify-between gap-2">
        <span>{title}</span><span className="normal-case tracking-normal text-[9px] text-right">{s.source}</span></h3>
      {s.ok ? children : <p className="text-[11px] text-text-tertiary">{s.reason}</p>}
    </section>
  );
}
const Row = ({ k, v, tone }: { k: string; v: React.ReactNode; tone?: string }) => (
  <div className="flex justify-between gap-3 text-[11px] leading-5"><span className="text-text-tertiary">{k}</span><span className={cn('font-mono text-right', tone ?? 'text-text-primary')}>{v}</span></div>
);
const signTone = (v: number | null | undefined) => (v == null ? 'text-text-tertiary' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary');

export function TearsheetView({ symbol }: { symbol: string }) {
  const q = useJSON<Tearsheet>(`/api/v1/mkt/tearsheet/${encodeURIComponent(symbol)}`);
  const t = q.data;
  if (q.loading && !t) return <Loading label={`Assembling the ${symbol} tearsheet…`} />;
  if (q.error && !t) return <ErrorBox msg={q.error} onRetry={q.retry} />;
  if (!t) return null;
  const { company: co, price: pr, fundamentals: fu, estimates: es, earnings: ea, analysts: an, short_side: sh, positioning: po, ownership: ow, events: ev } = t.sections;
  const print = () => {
    document.body.classList.add('print-tearsheet');
    const done = () => { document.body.classList.remove('print-tearsheet'); window.removeEventListener('afterprint', done); };
    window.addEventListener('afterprint', done);
    window.print();
  };
  const last = pr.data?.quote?.price ?? pr.data?.last ?? null;
  const move = targetMove(an.data?.target_mean, last);
  const chart = pr.data?.chart ?? [];
  const miss = missing(t);
  return (
    <div id="tearsheet" className="space-y-3">
      <style>{PRINT_CSS}</style>
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-xl font-semibold text-text-primary">{t.name} <span className="font-mono text-text-tertiary text-base">{t.symbol}</span></h2>
          <p className="text-[11px] text-text-secondary">{[co.data?.sector ?? fu.data?.sector, co.data?.industry ?? fu.data?.industry, co.data?.country, co.data?.exchange].filter(Boolean).join(' · ')}
            {co.data?.employees ? ` · ${co.data.employees.toLocaleString()} employees` : ''}</p>
        </div>
        <div className="text-right">
          {last != null && <div className="font-mono text-xl text-text-primary">{fixedDp(last, 2)} <span className="text-xs text-text-tertiary">{pr.data?.quote?.currency ?? co.data?.currency ?? ''}</span></div>}
          {pr.data?.quote?.change_pct != null && <div className={cn('font-mono text-xs', signTone(pr.data.quote.change_pct))}>{pct(pr.data.quote.change_pct, true, 2)} today</div>}
          <button onClick={print} className="no-print mt-1 inline-flex items-center gap-1 px-2 py-1 text-[11px] border border-border text-text-secondary hover:text-bloomberg"><Printer size={11} />Print / save PDF</button>
        </div>
      </header>

      {t.highlights.length > 0 && (
        <section className="border border-border-subtle p-3">
          <h3 className="text-[11px] uppercase tracking-wide text-text-tertiary mb-1">Highlights</h3>
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-0.5">{t.highlights.map((h) => (
            <li key={h.text} className={cn('text-[12px]', h.tone === 'positive' ? 'text-green' : h.tone === 'negative' ? 'text-red' : 'text-text-secondary')}>
              <span aria-hidden>{h.tone === 'positive' ? '▲ ' : h.tone === 'negative' ? '▼ ' : '• '}</span>{h.text}</li>))}</ul>
        </section>)}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <Block title="Company" s={co} className="lg:col-span-2">
          <p className="text-[12px] text-text-secondary leading-relaxed">{co.data?.description || 'No business description.'}</p>
          {co.data?.website && <a href={co.data.website} target="_blank" rel="noreferrer" className="no-print mt-1 inline-flex items-center gap-0.5 text-[10px] text-text-tertiary hover:text-bloomberg">{co.data.website}<ExternalLink size={9} /></a>}
        </Block>
        <Block title="Price" s={pr}>
          {pr.data && <>
            <svg viewBox="0 0 200 50" className="w-full h-14" role="img" aria-label={`One year of closes to ${pr.data.as_of}`} preserveAspectRatio="none">
              <path d={linePath(chart.map((c) => c.close), 200, 50)} fill="none" stroke="currentColor" strokeWidth="1.2" className={signTone(pr.data.returns['12m']?.stock)} vectorEffect="non-scaling-stroke" />
            </svg>
            {(['1m', '3m', 'ytd', '12m'] as const).filter((k) => pr.data!.returns[k]).map((k) => (
              <Row key={k} k={k.toUpperCase()} v={<>{pct(pr.data!.returns[k].stock, true)} <span className="text-text-tertiary">({pct(pr.data!.returns[k].vs_bench, true, 0)} vs {benchName(pr.data!.benchmark)})</span></>} tone={signTone(pr.data!.returns[k].stock)} />))}
            <Row k="52-week range" v={`${fixedDp(pr.data.low_52w, 2)} – ${fixedDp(pr.data.high_52w, 2)}`} />
            <Row k="From 52-week high" v={pct(pr.data.off_high, true, 0)} tone={signTone(pr.data.off_high)} />
          </>}
        </Block>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <Block title="Fundamentals" s={fu} className="lg:col-span-2">
          {fu.data && <>
            <div className="flex flex-wrap gap-x-5 gap-y-1 mb-2">
              {fu.data.factors.map((f) => (
                <div key={f.key} className="text-[11px]"><span className="text-text-tertiary">{f.label} </span>
                  <span className={cn('font-mono', f.score == null ? 'text-text-tertiary' : f.score >= 67 ? 'text-green' : f.score <= 33 ? 'text-red' : 'text-text-primary')}>{f.score == null ? '—' : fixedDp(f.score, 0)}</span></div>))}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6">
              {fu.data.metrics.map((m) => { const tone = pctTone(m); return (
                <Row key={m.key} k={m.label} v={<>{metricText(m)}{m.sector_pct != null && <span className={cn('ml-1 text-[9px]', tone === 'good' ? 'text-green' : tone === 'bad' ? 'text-red' : 'text-text-tertiary')}>{fixedDp(m.sector_pct, 0)}</span>}</>} />); })}
            </div>
            <p className="text-[10px] text-text-tertiary mt-1">Market value {fmtUsd(fu.data.market_cap)} · EV {fmtUsd(fu.data.enterprise_value)} · {fu.data.basis === 'world' ? `trailing figures as of ${fu.data.as_of ?? '—'}` : `figures to ${fu.data.period_end ?? '—'}`}{fu.data.currency && fu.data.currency !== 'USD' ? ` (reported in ${fu.data.currency})` : ''}. Factor scores and small figures are percentiles within {fu.data.sector}{fu.data.basis === 'world' ? ' worldwide' : ''} ({fu.data.peers?.toLocaleString() ?? '?'} companies); descriptive, not a forecast.</p>
          </>}
        </Block>
        <div className="space-y-3">
          <Block title="Analysts" s={an}>
            {an.data && <>
              <Row k="Rating" v={`${an.data.recommendation ?? '—'}${an.data.analysts ? ` (${an.data.analysts})` : ''}`} />
              <Row k="Target mean" v={an.data.target_mean != null ? <>{fixedDp(an.data.target_mean, 2)} <span className={signTone(move)}>{pct(move, true, 0)}</span></> : '—'} />
              <Row k="Target range" v={an.data.target_low != null ? `${fixedDp(an.data.target_low, 0)} – ${fixedDp(an.data.target_high ?? 0, 0)}` : '—'} />
              {an.data.changes.slice(0, 3).map((c, i) => <div key={i} className="text-[10px] text-text-tertiary truncate">{c.date?.slice(0, 10)} {c.Firm}: {ratingChange(c)}</div>)}
            </>}
          </Block>
          <Block title="Earnings" s={ea}>
            {ea.data && <>
              <Row k="Next report" v={ea.data.next ? `${ea.data.next.date.slice(0, 10)}${ea.data.next.eps_estimate != null ? ` · est ${fixedDp(ea.data.next.eps_estimate, 2)}` : ''}` : '—'} />
              <Row k="Beat rate" v={ea.data.beat_rate != null ? `${fixedDp(ea.data.beat_rate * 100, 0)}% of ${ea.data.sample}` : '—'} />
              {ea.data.history.map((h) => <Row key={h.date} k={h.date.slice(0, 10)} v={h.surprise_pct != null ? `${h.surprise_pct > 0 ? '+' : ''}${fixedDp(h.surprise_pct, 1)}% surprise` : '—'} tone={signTone(h.surprise_pct)} />)}
            </>}
          </Block>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Block title="Estimates (recorded daily)" s={es}>
          {es.data && <>
            {(['0y', '+1y'] as const).filter((p) => es.data!.periods[p]).map((p) => { const e = es.data!.periods[p]; return (
              <div key={p} className="mb-1">
                <Row k={`${p === '0y' ? 'This' : 'Next'} fiscal year${e.end_date ? ` (to ${e.end_date})` : ''}`} v={<>{e.eps != null ? fixedDp(e.eps, 2) : '—'} <span className="text-text-tertiary">{e.currency ?? ''}</span></>} />
                <Row k="30-day change" v={e.change_30d != null ? pct(e.change_30d, true) : '—'} tone={signTone(e.change_30d)} />
                <Row k="Analysts · up / down in 30 days" v={<>{e.analysts ?? '—'} · <span className="text-green">{e.up_30d ?? 0}</span>/<span className="text-red">{e.down_30d ?? 0}</span></>} />
              </div>); })}
            <p className="text-[10px] text-text-tertiary">{es.data.days} day{es.data.days === 1 ? '' : 's'} recorded by the platform; the 30-day change uses Yahoo&rsquo;s figure until our own history is long enough. History: CONS.</p>
          </>}
        </Block>
        <Block title="Positioning" s={po}>
          {po.data && <>
            <Row k="Crowded long score" v={po.data.long != null ? fixedDp(po.data.long, 0) : '—'} tone={(po.data.long ?? 0) >= 80 ? 'text-amber' : undefined} />
            <Row k="Crowded short score" v={po.data.short != null ? fixedDp(po.data.short, 0) : 'no short data'} tone={(po.data.short ?? 0) >= 80 ? 'text-red' : undefined} />
            {po.data.label && <div className="text-[11px] text-amber">{po.data.label}</div>}
            <div className="text-[10px] text-text-tertiary mt-1">Driven by {po.data.long_top.map((x) => `${x.label.toLowerCase()} ${Math.round(x.rank)}`).join(', ') || '—'}. Ranked within {po.data.rank_group.replace('region:', '')}; positioning risk, not a forecast. More: CRWD.</div>
          </>}
        </Block>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <Block title="Short side" s={sh}>
          {sh.data && <>
            {sh.data.score != null && <Row k="Short-screen score" v={`${fixedDp(sh.data.score, 0)} · rank ${sh.data.rank?.toLocaleString()} of ${sh.data.of?.toLocaleString()}`} tone={sh.data.score >= 75 ? 'text-red' : undefined} />}
            <Row k="Short interest" v={sh.data.short?.below_threshold != null ? `below ${fixedDp(sh.data.short.below_threshold * 100, 1)}% (none disclosed)`
              : sh.data.short?.pct_shares != null ? `${fixedDp(sh.data.short.pct_shares * 100, 1)}% of shares` : '—'} />
            <Row k="Days to cover" v={sh.data.short?.days_to_cover != null ? fixedDp(sh.data.short.days_to_cover, 1) : '—'} />
            <Row k="Borrow fee" v={sh.data.borrow?.fee != null ? `${fixedDp(sh.data.borrow.fee, sh.data.borrow.fee < 10 ? 2 : 0)}% (${sh.data.borrow.tier})` : 'not at IBKR'} />
            <p className="text-[10px] text-text-tertiary mt-1">Short interest as of {sh.data.short_interest_date ?? '—'}{sh.data.borrow_as_of ? `; borrow as of ${sh.data.borrow_as_of}` : ''}.</p>
          </>}
        </Block>
        <Block title="Ownership" s={ow}>
          {ow.data && <>
            {ow.data.institutions_pct != null && <Row k="Institutions own" v={pct(ow.data.institutions_pct, false, 0)} />}
            {ow.data.insiders_pct != null && <Row k="Insiders own" v={pct(ow.data.insiders_pct, false, 1)} />}
            {ow.data.insiders && <>
              <Row k="Insider buys, 6 months" v={`${fmtUsd(ow.data.insiders.open_market_buys_6m)} (${ow.data.insiders.buyers_6m ?? 0})`} tone={(ow.data.insiders.open_market_buys_6m ?? 0) > 0 ? 'text-green' : undefined} />
              <Row k="Insider sales, 6 months" v={`${fmtUsd(ow.data.insiders.open_market_sales_6m)} (${ow.data.insiders.sellers_6m ?? 0})`} />
            </>}
            {(ow.data.insiders != null || ow.data.funds.length > 0) && <>
              <div className="text-[11px] text-text-tertiary mt-1">Tracked funds holding it:</div>
              {ow.data.funds.length ? ow.data.funds.slice(0, 6).map((f) => <Row key={f.name} k={f.name} v={pct(f.weight)} />)
                : <div className="text-[11px] text-text-tertiary">None of the 21 tracked funds in its top 60</div>}</>}
          </>}
        </Block>
        <Block title={ev.data?.announcements ? 'Recent announcements (30 days)' : 'Recent filings (30 days)'} s={ev}>
          {ev.data?.announcements && (() => { const e = ev.data; const a = e.announcements ?? []; return (<>
            {a.map((r, i) => (
              <div key={`a${i}`} className="text-[11px] leading-5 flex gap-2">
                <span className="text-text-tertiary font-mono shrink-0">{r.day.slice(5)}</span>
                <span className={cn('shrink-0', r.kind === 'risk' ? 'text-red' : r.sensitive ? 'text-amber' : 'text-text-tertiary')}>{r.kind_label}</span>
                {r.url ? <a href={r.url} target="_blank" rel="noreferrer" className="text-text-secondary hover:text-text-primary truncate" lang={r.lang} title={r.title}>{r.title}</a>
                  : <span className="text-text-secondary truncate" lang={r.lang} title={r.title}>{r.title}</span>}
                {(r.repeats ?? 1) > 1 && <span className="text-text-tertiary shrink-0" title={`Filed ${r.repeats} times in 30 days; latest shown`}>×{r.repeats}</span>}
                {r.reaction && <span className={cn('font-mono shrink-0 ml-auto', signTone(r.reaction.excess_return))} title={`Close before to close after, minus ${r.reaction.benchmark}`}>{pct(r.reaction.excess_return, true)}</span>}
              </div>))}
            {a.length === 0 && <div className="text-[11px] text-text-tertiary">No announcements beyond routine filings</div>}
            <p className="text-[10px] text-text-tertiary mt-1">{e.announcements_total ?? 0} announcements{(e.announcements_total ?? 0) > a.length ? `, latest ${a.length} headlines shown` : ''}; {e.routine_left_out ?? 0} routine filings left out. Headlines as filed.</p>
          </>); })()}
          {ev.data && !ev.data.announcements && (() => { const e = ev.data; const any = e.insiders.length + e.activists.length + e.red_flags.length + e.earnings.length + e.fund_adds.length + (e.revision ? 1 : 0); return (<>
            {e.insiders.map((r, i) => <div key={`i${i}`} className="text-[11px] text-green">{r.buyers} insider{r.buyers > 1 ? 's' : ''} bought {fmtUsd(r.value)} (to {r.last_date})</div>)}
            {e.activists.map((r) => <div key={r.url} className="text-[11px] text-text-secondary">13D stake: {r.filer} ({r.filed})</div>)}
            {e.red_flags.map((r) => <div key={r.url} className="text-[11px] text-red">{r.labels.join('; ')} ({r.filed})</div>)}
            {e.earnings.map((r) => <div key={r.url} className={cn('text-[11px]', signTone(r.excess_return_3d))}>Earnings reaction {pct(r.excess_return_3d, true)} vs SPY ({r.reaction_day}){r.drift_since != null ? `, since ${pct(r.drift_since, true)}` : ''}</div>)}
            {e.revision && <div className={cn('text-[11px]', signTone(e.revision.revision_pct))}>Next-year EPS estimate {e.revision.revision_pct > 0 ? '+' : ''}{fixedDp(e.revision.revision_pct, 1)}% in 30 days</div>}
            {any === 0 && <div className="text-[11px] text-text-tertiary">Nothing notable in the filings read</div>}
            <p className="text-[10px] text-text-tertiary mt-1">Filings read {e.coverage.first ?? '—'} → {e.coverage.last ?? '—'} ({e.coverage.days_read ?? 0} of {e.coverage.business_days ?? 0} business days).</p>
          </>); })()}
        </Block>
      </div>

      <footer className="text-[10px] text-text-tertiary space-y-0.5">
        {miss.length > 0 && <p>Missing: {miss.map((m) => `${LABEL[m.key] ?? m.key} — ${m.reason}`).join(' · ')}</p>}
        <p>{t.disclaimer} Generated {new Date(t.generated_at).toLocaleString()}.</p>
      </footer>
    </div>
  );
}
