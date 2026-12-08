// Thematic filing search (THEME): which companies talk about a theme in their SEC filings, who started recently and
// how the theme has trended quarter by quarter (EDGAR full-text search). Mentions are not exposure: read the passage.
import { Fragment, useState } from 'react';
import { ExternalLink, Search } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { FactorBars } from './FactorProfile';
import { fmtSignedPct, fmtUsd } from './EventFeeds.lib';
import {
  FORM_LABEL, type FormSet, type SortKey, type ThemeMeta, type ThemeResult, type ThemeTrend,
  highlight, queryProblem, queryTerms, sortCompanies, yearOnYear,
} from './ThemeSearch.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const SHOW = 200;

function Snippets({ url, q }: { url: string; q: string }) {
  const s = useJSON<{ snippets: string[] }>(`/api/v1/mkt/theme/snippet?${new URLSearchParams({ url, q })}`);
  const terms = queryTerms(q);
  if (s.loading && !s.data) return <span className="text-[10px] text-text-tertiary">Reading the filing…</span>;
  if (s.error) return <span className="text-[10px] text-red">{s.error}</span>;
  if (!s.data?.snippets.length) return <span className="text-[10px] text-text-tertiary">The words matched in a part of the document that couldn&rsquo;t be quoted (a table or exhibit); open the filing.</span>;
  return (
    <ul className="space-y-1">{s.data.snippets.map((t, i) => (
      <li key={i} className="text-[11px] text-text-secondary leading-snug">{highlight(t, terms).map((p, j) =>
        p.hit ? <mark key={j} className="bg-bloomberg/25 text-text-primary">{p.text}</mark> : <span key={j}>{p.text}</span>)}</li>))}
    </ul>
  );
}

function Trend({ tr }: { tr: ThemeTrend }) {
  const max = Math.max(...tr.quarters.map((q) => q.per_1000 ?? 0), 0.01);
  const yoy = yearOnYear(tr);
  return (
    <Panel title="Mentions per 1,000 filings, by quarter" right={yoy ? <span className={cn('text-[11px]', yoy.change > 0 ? 'text-green' : 'text-red')}>{yoy.quarter} vs a year earlier {fmtSignedPct(yoy.change, 0)}</span> : undefined}>
      <div className="flex items-end gap-1 h-28" role="img" aria-label="Mentions per quarter">
        {tr.quarters.map((q) => (
          <div key={q.quarter} className="flex-1 min-w-0 flex flex-col items-center justify-end h-full"
            title={`${q.quarter}: ${q.documents.toLocaleString()}${q.documents_capped ? '+' : ''} matching documents; ${q.yardstick.toLocaleString()} mention “risk factors”${q.partial ? ' (quarter in progress)' : ''}`}>
            <span className="text-[9px] text-text-tertiary font-mono">{q.per_1000 == null ? '—' : fixedDp(q.per_1000, q.per_1000 < 10 ? 1 : 0)}</span>
            <div className={cn('w-full', q.partial ? 'bg-bloomberg/40' : 'bg-bloomberg/80')} style={{ height: `${Math.max(2, ((q.per_1000 ?? 0) / max) * 80)}%` }} />
            <span className="text-[9px] text-text-tertiary mt-0.5 truncate w-full text-center">{q.quarter.replace(/^20/, '')}</span>
          </div>))}
      </div>
      <p className="text-[10px] text-text-tertiary mt-2">{tr.note}</p>
    </Panel>
  );
}

export function ThemeSearchView({ onOpen }: { onOpen: (s: string) => void }) {
  const meta = useJSON<ThemeMeta>('/api/v1/mkt/theme/meta').data;
  const [draft, setDraft] = useState('');
  const [forms, setForms] = useState<FormSet>('periodic');
  const [days, setDays] = useState(180);
  const [q, setQ] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [sort, setSort] = useState<SortKey>('filings');
  const [newOnly, setNewOnly] = useState(false);
  const [open, setOpen] = useState<number | null>(null);

  const run = (text = draft) => {
    const p = queryProblem(text);
    setProblem(p);
    if (!p) { setDraft(text); setQ(text.trim().replace(/\s+/g, ' ')); setOpen(null); }
  };
  const res = useJSON<ThemeResult>(q ? `/api/v1/mkt/theme/search?${new URLSearchParams({ q, forms, days: String(days) })}` : null);
  const tr = useJSON<ThemeTrend>(q ? `/api/v1/mkt/theme/trend?${new URLSearchParams({ q, forms })}` : null);
  const d = res.data;
  const rows = d ? sortCompanies(d.companies, sort, newOnly) : [];

  return (
    <div className="space-y-3">
      <Panel title="Thematic filing search — every SEC filer, full text">
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); run(); }}>
          <input aria-label="Theme" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={'e.g. "data center" power  ·  tariff OR tariffs'}
            className={cn(inp, 'flex-1 min-w-[16rem]')} maxLength={200} />
          <select aria-label="Forms" value={forms} onChange={(e) => setForms(e.target.value as FormSet)} className={inp}>
            {(Object.keys(FORM_LABEL) as FormSet[]).map((k) => <option key={k} value={k}>{FORM_LABEL[k]}</option>)}</select>
          <select aria-label="Window" value={days} onChange={(e) => setDays(Number(e.target.value))} className={inp}>
            {(meta?.windows ?? [30, 90, 180, 365]).map((w) => <option key={w} value={w}>Last {w} days</option>)}</select>
          <button type="submit" className="inline-flex items-center gap-1 px-4 py-1.5 text-xs bg-bloomberg text-bg"><Search size={12} />Search</button>
        </form>
        {meta && <div className="mt-2 flex flex-wrap items-center gap-1 text-xs">
          <span className="text-text-tertiary mr-1">Themes</span>
          {meta.presets.map((p) => <button key={p.name} onClick={() => run(p.q)} title={p.q}
            className="px-2 py-0.5 border border-border text-text-secondary hover:text-bloomberg hover:border-bloomberg">{p.name}</button>)}
        </div>}
        <p className="text-[10px] text-text-tertiary mt-2">{meta?.syntax ?? ''} Searches the filings themselves and their exhibits.</p>
      </Panel>
      <ErrorBox msg={problem} />
      {!q && <EmptyState title="Search a theme" detail="Type a theme or pick one above: you get the companies whose filings mention it, which of them are new to it, and how often it has come up each quarter." />}
      {q && res.loading && !d && <Loading label="Searching every SEC filing…" />}
      <ErrorBox msg={res.error} onRetry={res.retry} />
      {d && (<>
        <div className="mkt-summary-grid">
          <MarketStatCard label="Companies" value={d.company_count.toLocaleString()} note={`${d.previous_company_count.toLocaleString()} in the ${d.days} days before`} />
          <MarketStatCard label="New to the theme" value={d.new_count.toLocaleString()} note="no matching filing in the previous window" />
          <MarketStatCard label="Matching documents" value={`${d.documents.toLocaleString()}`} note={d.complete ? `${d.window.start} → ${d.window.end}` : `first ${d.documents_read.toLocaleString()} read — the company list is partial`} />
          <MarketStatCard label="Top sectors" value={d.sectors.slice(0, 2).map(([s, n]) => `${s.split(' ')[0]} ${n}`).join(' · ') || '—'} note="companies covered by the screener" />
        </div>
        {tr.data ? <Trend tr={tr.data} /> : tr.loading ? <Loading label="Counting mentions by quarter…" /> : <ErrorBox msg={tr.error} onRetry={tr.retry} />}
        <Panel title={`${rows.length.toLocaleString()} companies${rows.length > SHOW ? ` · first ${SHOW}` : ''}`} right={
          <div className="flex items-center gap-2 text-[11px]">
            <label className="inline-flex items-center gap-1 text-text-secondary"><input type="checkbox" checked={newOnly} onChange={(e) => setNewOnly(e.target.checked)} />New only</label>
            <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as SortKey)} className={inp}>
              <option value="filings">Most filings</option><option value="latest">Latest mention</option><option value="first">Most recent first mention</option>
              <option value="market_cap">Largest</option><option value="name">Name</option></select>
          </div>}>
          {rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-2xs">
                <thead><tr className="text-text-tertiary">
                  <th className="text-left font-normal pb-1 pr-2">Symbol</th><th className="text-left font-normal pr-2">Company</th>
                  <th className="text-left font-normal pr-2 hidden md:table-cell">Profile</th>
                  <th className="text-right font-normal pl-2" title="Filings matching in the window (a filing's exhibits count once)">Filings</th>
                  <th className="text-right font-normal pl-2 hidden lg:table-cell">Size</th>
                  <th className="text-right font-normal pl-2">First</th><th className="text-right font-normal pl-2">Latest</th><th className="text-right font-normal pl-2" />
                </tr></thead>
                <tbody>{rows.slice(0, SHOW).map((r) => (<Fragment key={r.cik}>
                  <tr className="border-t border-border-subtle hover:bg-surface-3 cursor-pointer" onClick={() => setOpen(open === r.cik ? null : r.cik)} title="Show what the latest filing says">
                    <td className="py-1 pr-2 whitespace-nowrap">{r.symbol
                      ? <button onClick={(e) => { e.stopPropagation(); onOpen(r.symbol!); }} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button>
                      : <span className="text-text-tertiary">—</span>}
                      {r.new && <span className="ml-1 text-[9px] text-green">NEW</span>}</td>
                    <td className="pr-2 text-text-secondary max-w-[16rem] truncate" title={[r.name, r.sector].filter(Boolean).join(' — ')}>{r.name}</td>
                    <td className="pr-2 hidden md:table-cell"><FactorBars scores={r.profile ?? null} /></td>
                    <td className="text-right font-mono pl-2">{r.filings}</td>
                    <td className="text-right font-mono pl-2 hidden lg:table-cell text-text-tertiary">{r.market_cap ? fmtUsd(r.market_cap) : '—'}</td>
                    <td className="text-right pl-2 text-text-tertiary whitespace-nowrap">{r.first}</td>
                    <td className="text-right pl-2 text-text-tertiary whitespace-nowrap">{r.latest}</td>
                    <td className="text-right pl-2"><a href={r.latest_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
                      className="inline-flex items-center gap-0.5 text-text-tertiary hover:text-bloomberg">{r.latest_form ?? 'Filing'}<ExternalLink size={9} /></a></td>
                  </tr>
                  {open === r.cik && <tr className="bg-surface-2"><td colSpan={8} className="px-2 py-2"><Snippets url={r.latest_url} q={d.query} /></td></tr>}
                </Fragment>))}</tbody>
              </table>
            </div>
          ) : <EmptyState title={newOnly ? 'No company is new to this theme' : 'No filings match'} detail="Try a broader query, plurals with OR, a longer window or all forms." />}
          <p className="text-[10px] text-text-tertiary mt-2">{d.note} A mention is not exposure: a risk-factor boilerplate line counts the same as a business driver, so read the passage (select a row). Searched {d.forms_searched}. Source: {d.source}.</p>
        </Panel>
      </>)}
    </div>
  );
}
