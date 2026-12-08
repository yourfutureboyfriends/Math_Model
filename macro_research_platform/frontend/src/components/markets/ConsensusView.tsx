// Daily consensus snapshots (CONS): the analyst consensus for the largest stocks in 49 markets, recorded every weekday
// — coverage by country, the world's largest estimate revisions with breadth per country, and one stock's history.
import { useState } from 'react';
import { RefreshCw, Search } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { EmptyState, ErrorBox, Loading, MarketStatCard, Panel } from './shared';
import { useJSON } from './shared.lib';
import { call } from './MyTools.lib';
import { linePath } from './Tearsheet.lib';
import {
  BASIS_LABEL, type Basis, type ConsensusHistory, type ConsensusOverview, PERIOD_LABEL, type Period, type RevisionRow,
  type RevisionsResult, byRegion, compact, series, totals,
} from './Consensus.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';
const REGIONS = ['', 'Americas', 'Europe', 'Asia-Pacific', 'Middle East & Africa'];
const tone = (v: number) => (v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary');

function RevTable({ rows, onOpen, onHistory }: { rows: RevisionRow[]; onOpen: (s: string) => void; onHistory: (s: string) => void }) {
  return (
    <table className="w-full text-2xs">
      <thead><tr className="text-text-tertiary">
        <th className="text-left font-normal pb-1 pr-2">Symbol</th><th className="text-left font-normal pr-2">Company</th><th className="text-left font-normal pr-2">Mkt</th>
        <th className="text-right font-normal pl-2">Change</th><th className="text-right font-normal pl-2 hidden lg:table-cell">EPS now</th>
        <th className="text-right font-normal pl-2 hidden lg:table-cell">Before</th><th className="text-right font-normal pl-2" title="Analysts covering · revising up / down in 30 days">Analysts</th>
      </tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.symbol} className="border-t border-border-subtle hover:bg-surface-3">
          <td className="py-1 pr-2 whitespace-nowrap"><button onClick={() => onOpen(r.symbol)} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button></td>
          <td className="pr-2 text-text-secondary max-w-[13rem] truncate"><button onClick={() => onHistory(r.symbol)} className="hover:text-bloomberg truncate max-w-full text-left" title="Show the recorded history">{r.name}</button></td>
          <td className="pr-2 text-text-tertiary">{r.country}</td>
          <td className={cn('text-right font-mono pl-2', tone(r.change))}>{r.change > 0 ? '+' : ''}{fixedDp(r.change * 100, 1)}%{r.unconfirmed && <span className="text-amber" title="No analyst revised in this direction in 30 days — the set of analysts probably changed">?</span>}</td>
          <td className="text-right font-mono pl-2 hidden lg:table-cell">{compact(r.eps_now)} <span className="text-text-tertiary">{r.currency}</span></td>
          <td className="text-right font-mono pl-2 hidden lg:table-cell text-text-tertiary">{compact(r.eps_before)}</td>
          <td className="text-right font-mono pl-2 whitespace-nowrap">{r.analysts ?? '—'} <span className="text-green">{r.up_30d ?? 0}</span>/<span className="text-red">{r.down_30d ?? 0}</span></td>
        </tr>))}</tbody>
    </table>
  );
}

function History({ symbol, onOpen }: { symbol: string; onOpen: (s: string) => void }) {
  const h = useJSON<ConsensusHistory>(`/api/v1/mkt/consensus/history/${encodeURIComponent(symbol)}`);
  if (h.loading && !h.data) return <Loading label={`Reading ${symbol}…`} />;
  if (h.error) return <ErrorBox msg={h.error} />;
  if (!h.data) return null;
  const d = h.data;
  const last = d.targets[d.targets.length - 1];
  return (
    <div className="space-y-2">
      <div className="text-xs text-text-primary"><button onClick={() => onOpen(d.symbol)} className="font-mono hover:text-bloomberg">{d.symbol}</button> {d.name} <span className="text-text-tertiary">· {d.country} · {d.sector ?? '—'} · {d.days} day{d.days === 1 ? '' : 's'} recorded</span></div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {(['0y', '+1y', '0q', '+1q'] as Period[]).map((p) => {
          const s = series(d.estimates[p]);
          const lastPt = d.estimates[p][d.estimates[p].length - 1];
          return (
            <div key={p} className="border border-border-subtle p-2">
              <div className="flex justify-between text-[11px]"><span className="text-text-tertiary">{PERIOD_LABEL[p]}{lastPt?.end_date ? ` (to ${lastPt.end_date})` : ''}</span>
                <span className="font-mono text-text-primary">{s.length ? compact(s[s.length - 1].value) : '—'} <span className="text-text-tertiary">{lastPt?.currency ?? ''}</span></span></div>
              {s.length >= 2
                ? <svg viewBox="0 0 200 40" className="w-full h-10" preserveAspectRatio="none" role="img" aria-label={`${PERIOD_LABEL[p]} EPS estimate over time`}>
                    <path d={linePath(s.map((x) => x.value), 200, 40)} fill="none" stroke="currentColor" className="text-bloomberg" strokeWidth="1.2" vectorEffect="non-scaling-stroke" /></svg>
                : <div className="text-[10px] text-text-tertiary mt-1">{s.length ? 'One day recorded — the line appears from the second.' : 'No estimate.'}</div>}
              {lastPt && <div className="text-[10px] text-text-tertiary">{lastPt.eps_n ?? '—'} analysts · revenue {compact(lastPt.rev_avg)}</div>}
            </div>);
        })}
      </div>
      {last && <div className="text-[11px] text-text-secondary">Target {last.target_mean != null ? compact(last.target_mean) : '—'} vs price {last.price != null ? compact(last.price) : '—'} · rating {last.rec_mean != null ? fixedDp(last.rec_mean, 2) : '—'} (1 strong buy – 5 strong sell) ·
        {' '}{last.strong_buy ?? 0}/{last.buy ?? 0}/{last.hold ?? 0}/{last.sell ?? 0}/{last.strong_sell ?? 0} strong buy / buy / hold / sell / strong sell</div>}
    </div>
  );
}

export function ConsensusView({ onOpen }: { onOpen: (s: string) => void }) {
  const [poll, setPoll] = useState(0);
  const ov = useJSON<ConsensusOverview>('/api/v1/mkt/consensus', poll);
  const [period, setPeriod] = useState<Period>('0y');
  const [basis, setBasis] = useState<Basis>('yahoo_30d');
  const [region, setRegion] = useState('');
  const [minN, setMinN] = useState(3);
  const [sym, setSym] = useState('');
  const [hist, setHist] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const d = ov.data;
  const running = d?.status.state === 'running';
  const rq = new URLSearchParams({ period, basis, min_analysts: String(minN), limit: '30', ...(region ? { region } : {}) });
  const rev = useJSON<RevisionsResult>(d?.available ? `/api/v1/mkt/consensus/revisions?${rq}` : null);
  const refresh = async () => {
    try { await call('/api/v1/mkt/consensus/refresh', 'POST'); setPoll(15000); ov.retry(); } catch (e) { setErr(errorMessage(e)); }
  };
  if (ov.loading && !d) return <Loading label="Loading consensus snapshots…" />;
  if (ov.error && !d) return <ErrorBox msg={ov.error} onRetry={ov.retry} />;
  if (!d) return null;
  const t = totals(d.countries ?? []);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-text-tertiary">
        {d.latest && <span>Latest snapshot {d.latest.date} · {d.days_recorded} day{d.days_recorded === 1 ? '' : 's'} recorded since {d.first_day}</span>}
        {running ? <span className="text-amber">Recording {d.status.day}: {d.status.done ?? 0} of {d.status.todo ?? '?'} stocks…</span>
          : <button onClick={refresh} className="inline-flex items-center gap-1 hover:text-bloomberg" title="Take today's snapshot now, or fill in stocks that failed (runs every weekday at 23:00 UTC)"><RefreshCw size={11} />Take snapshot now</button>}
        {d.latest?.note && <span className="text-amber">{d.latest.note}</span>}
        {d.status.error && !running && <span className="text-red">{d.status.error}</span>}
      </div>
      <ErrorBox msg={err} />
      {!d.available ? <EmptyState title="No snapshot yet" detail={d.reason ?? ''} /> : (<>
        <div className="mkt-summary-grid">
          <MarketStatCard label="Stocks with estimates" value={t.with_estimates.toLocaleString()} note={`of ${t.universe.toLocaleString()} in the universe`} />
          <MarketStatCard label="Markets" value={String(t.countries)} note="largest stocks in each" />
          <MarketStatCard label="Days recorded" value={String(d.days_recorded ?? 0)} note={`since ${d.first_day ?? '—'}`} />
        </div>

        <Panel title="Largest estimate revisions — world">
          <div className="flex flex-wrap items-center gap-2 text-xs mb-2">
            <select aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value as Period)} className={inp}>
              {(Object.keys(PERIOD_LABEL) as Period[]).map((p) => <option key={p} value={p}>{PERIOD_LABEL[p]}</option>)}</select>
            <select aria-label="Compared with" value={basis} onChange={(e) => setBasis(e.target.value as Basis)} className={inp}>
              {(Object.keys(BASIS_LABEL) as Basis[]).map((b) => <option key={b} value={b}>{BASIS_LABEL[b]}</option>)}</select>
            <select aria-label="Region" value={region} onChange={(e) => setRegion(e.target.value)} className={inp}>
              {REGIONS.map((r) => <option key={r} value={r}>{r || 'All regions'}</option>)}</select>
            <label className="text-[10px] uppercase text-text-tertiary">Min analysts
              <select value={minN} onChange={(e) => setMinN(Number(e.target.value))} className={cn(inp, 'ml-1')}>{[1, 3, 5, 10].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
          </div>
          {rev.loading && !rev.data && <Loading label="Ranking revisions…" />}
          <ErrorBox msg={rev.error} />
          {rev.data && (<>
            <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">
              <div><div className="text-[11px] text-text-tertiary mb-1">Raised most</div><div className="overflow-x-auto"><RevTable rows={rev.data.up} onOpen={onOpen} onHistory={setHist} /></div></div>
              <div><div className="text-[11px] text-text-tertiary mb-1">Cut most</div><div className="overflow-x-auto"><RevTable rows={rev.data.down} onOpen={onOpen} onHistory={setHist} /></div></div>
            </div>
            <div className="mt-3 text-[11px] text-text-tertiary mb-1">Revision breadth by market (raised − cut, as a share of stocks)</div>
            <div className="flex flex-wrap gap-1">{rev.data.breadth.map((b) => (
              <span key={b.country} title={`${b.up} raised, ${b.down} cut, ${b.n} stocks`} className={cn('px-1.5 py-0.5 border text-[10px] font-mono', (b.breadth ?? 0) > 0.1 ? 'border-green/50 text-green' : (b.breadth ?? 0) < -0.1 ? 'border-red/50 text-red' : 'border-border text-text-secondary')}>
                {b.country} {b.breadth != null ? `${b.breadth > 0 ? '+' : ''}${fixedDp(b.breadth * 100, 0)}` : '—'}</span>))}</div>
            <p className="text-[10px] text-text-tertiary mt-2">{rev.data.count.toLocaleString()} stocks compared, snapshot {rev.data.date}{rev.data.compare_date ? ` vs ${rev.data.compare_date}` : ''}. {rev.data.note}
              {rev.data.excluded_inconsistent.length > 0 && ` Left out where Yahoo's trend is on another share basis (after a split or bonus issue): ${rev.data.excluded_inconsistent.slice(0, 12).join(', ')}${rev.data.excluded_inconsistent.length > 12 ? ` and ${rev.data.excluded_inconsistent.length - 12} more` : ''}.`}
              {rev.data.excluded_large.length > 0 && ` Set aside as moves over \u00b1100% — usually a base near zero, a merger or a share-count change rather than analysts revising: ${rev.data.excluded_large.slice(0, 12).join(', ')}${rev.data.excluded_large.length > 12 ? ` and ${rev.data.excluded_large.length - 12} more` : ''}.`}</p>
          </>)}
        </Panel>

        <Panel title="One stock's recorded consensus">
          <form className="flex items-center gap-2 mb-2" onSubmit={(e) => { e.preventDefault(); if (sym.trim()) setHist(sym.trim().toUpperCase()); }}>
            <input aria-label="Symbol" value={sym} onChange={(e) => setSym(e.target.value)} placeholder="e.g. 7203.T, SAP.DE, 2330.TW" className={cn(inp, 'w-48')} />
            <button type="submit" className="inline-flex items-center gap-1 px-3 py-1 text-xs border border-border text-text-secondary hover:text-bloomberg"><Search size={11} />Show</button>
            <span className="text-[10px] text-text-tertiary">or select a company name above</span>
          </form>
          {hist ? <History symbol={hist} onOpen={onOpen} /> : <p className="text-[11px] text-text-tertiary">Each recorded day of a stock&rsquo;s EPS and revenue estimates, price target and ratings.</p>}
        </Panel>

        <Panel title="Coverage by market">
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">
            {byRegion(d.countries ?? []).map(([reg, rows]) => (
              <div key={reg}>
                <div className="text-[11px] text-text-tertiary mb-1">{reg}</div>
                <table className="w-full text-2xs"><tbody>{rows.map((r) => (
                  <tr key={r.country} className="border-t border-border-subtle">
                    <td className="py-0.5 font-mono text-text-primary">{r.country}</td>
                    <td className="text-right font-mono" title={`${r.with_estimates} of ${r.universe} stocks have estimates`}>{r.with_estimates}/{r.universe}</td>
                    <td className="text-right font-mono text-text-tertiary pl-2" title="Average analysts per stock (this fiscal year's EPS)">{r.avg_analysts != null ? fixedDp(r.avg_analysts, 0) : '—'}</td>
                  </tr>))}</tbody></table>
              </div>))}
          </div>
          <p className="text-[10px] text-text-tertiary mt-2">Stocks with estimates / stocks in the universe, and average analysts per stock. {d.method} Source: {d.source}.</p>
        </Panel>
      </>)}
    </div>
  );
}
