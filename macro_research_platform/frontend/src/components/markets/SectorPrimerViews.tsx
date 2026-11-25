// PRMR — sector primers: notes on how each US sector works (written for this platform, dated) beside live data —
// performance against SPY, measured sensitivities to rates, oil, the dollar and credit, valuation, the largest
// holdings, the data series to watch, the macro model's regime tilt and headlines. Data: /api/v1/mkt/prmr.
import { useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { type PrimerResponse, type Series, sensWords, sparkPath } from './SectorPrimerViews.lib';

const pc = (v: number | null | undefined, dp = 1) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`);
const n1 = (v: number | null | undefined, dp = 1) => (v == null ? '—' : fixedDp(v, dp));
const tone = (v: number | null | undefined) => (v == null ? '' : v > 0 ? 'text-up' : v < 0 ? 'text-down' : '');
const bn = (v: number | null | undefined) => (v == null ? '—' : v >= 1e12 ? `${fixedDp(v / 1e12, 2)}tn` : `${fixedDp(v / 1e9, 0)}bn`);

function Stat({ label, value, sub, cls }: { label: string; value: React.ReactNode; sub?: React.ReactNode; cls?: string }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className={cn('text-lg font-mono text-text-primary', cls)}>{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

function List({ title, items }: { title: string; items: string[] }) {
  return <div><div className="text-[10px] uppercase tracking-wide text-text-tertiary mb-1">{title}</div>
    <ul className="list-disc pl-4 space-y-0.5 text-[11px] text-text-primary">{items.map((x) => <li key={x}>{x}</li>)}</ul></div>;
}

function SeriesRow({ s }: { s: Series }) {
  const d = sparkPath(s.spark);
  return <tr className="border-t border-border/50">
    <td className="py-1 pr-2"><span className="text-text-primary">{s.label}</span> <span className="text-text-tertiary font-mono">{s.id}</span></td>
    {s.error ? <td colSpan={4} className="text-text-tertiary">unavailable: {s.error}</td> : <>
      <td className="text-right font-mono">{n1(s.value, 2)}</td>
      <td className={cn('text-right font-mono', tone(s.change_1y))}>{s.change_kind === 'pct' ? pc(s.change_1y) : s.change_1y == null ? '—' : `${s.change_1y > 0 ? '+' : ''}${fixedDp(s.change_1y, 2)}`}</td>
      <td className="text-text-tertiary font-mono pl-2">{s.as_of}</td>
      <td className="pl-2">{d && <svg width="80" height="20" aria-hidden="true"><path d={d} fill="none" stroke="currentColor" className="text-bloomberg" strokeWidth="1.2" /></svg>}</td></>}
  </tr>;
}

export function SectorPrimerView({ initial = 'tech' }: { initial?: string }) {
  const [sid, setSid] = useState(initial);
  const { data: d, error, loading } = useJSON<PrimerResponse>(`/api/v1/mkt/prmr/${encodeURIComponent(sid)}`, 3_600_000);
  const { data: all } = useJSON<{ sectors: PrimerResponse['sectors'] }>('/api/v1/mkt/prmr');
  const list = all?.sectors ?? d?.sectors;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1 text-[11px]" role="tablist" aria-label="Sector">
        {(list ?? [{ id: sid, etf: '', name: '…' }]).map((s) => (
          <button key={s.id} type="button" role="tab" aria-selected={sid === s.id} onClick={() => setSid(s.id)}
            className={cn('px-2 py-0.5 border', sid === s.id ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{s.name}</button>))}
      </div>
      {loading && (!d || d.id !== sid) && <Loading label="Reading the sector's prices, holdings and data series (up to 20 s the first time)…" />}
      {error && !d && <ErrorBox msg={error} />}
      {d && d.id === sid && <PrimerBody d={d} />}
    </div>
  );
}

function PrimerBody({ d }: { d: PrimerResponse }) {
  const p = d.performance, v = d.valuation, s = d.sensitivities;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label={`${d.name} (${d.etf}) · 1 year`} value={pc(p?.sector['1y'])} cls={tone(p?.sector['1y'])}
          sub={`SPY ${pc(p?.spy['1y'])} · YTD ${pc(p?.sector.ytd)} vs ${pc(p?.spy.ytd)}`} />
        <Stat label="Last 1 and 3 months" value={`${pc(p?.sector['1m'])} / ${pc(p?.sector['3m'])}`} sub={`SPY ${pc(p?.spy['1m'])} / ${pc(p?.spy['3m'])}`} />
        <Stat label="P/E (trailing)" value={n1(v?.sector_pe)} sub={<>{`SPY ${n1(v?.spy_pe)} · top-10 forward P/E median ${n1(v?.top10_forward_pe_median)}`}
          {d.notes.valuation_note && <span className="block text-amber">{d.notes.valuation_note}</span>}</>} />
        <Stat label="Macro regime" value={d.regime.available ? d.regime.stance ?? '—' : '—'}
          sub={d.regime.available ? `${d.regime.regime}: ${d.regime.rationale ?? ''}` : d.regime.reason} />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title={`How the sector works (notes written ${d.notes_date})`}>
          <div className="space-y-2">
            <p className="text-[12px] text-text-primary leading-relaxed">{d.notes.summary}</p>
            <div className="grid sm:grid-cols-2 gap-3"><List title="What drives it" items={d.notes.drivers} /><List title="What to watch" items={d.notes.watch} /></div>
            <div className="grid sm:grid-cols-2 gap-3"><List title="Main risks" items={d.notes.risks} /><List title="Industries" items={d.notes.industries} /></div>
          </div>
        </Panel>
        <Panel title="What has moved it against the market (3 years, weekly)">
          {s ? <>
            <table className="w-full text-[11px] font-mono"><thead className="text-text-tertiary"><tr><th className="text-left font-normal">Move</th>
              <th className="text-right font-normal">Sector vs SPY</th><th className="text-right font-normal">t</th></tr></thead>
              <tbody>{s.rows.map((r) => <tr key={r.factor} className={cn('border-t border-border/50', !r.significant && 'text-text-tertiary')} title={sensWords(r)}>
                <td className="py-0.5">{r.label}</td><td className={cn('text-right', r.significant && tone(r.effect))}>{pc(r.effect, 2)}</td><td className="text-right">{n1(r.t)}</td></tr>)}</tbody></table>
            <div className="text-[10px] text-text-tertiary mt-1">Beta to SPY {n1(s.market_beta, 2)} · R² {n1(s.r2, 2)} over {s.weeks} weeks. {s.reading}</div>
          </> : <div className="text-[11px] text-text-tertiary">{d.errors.prices ?? 'No price history.'}</div>}
          <div className="mt-3"><div className="text-[10px] uppercase tracking-wide text-text-tertiary mb-1">Data to watch</div>
            <table className="w-full text-[11px]"><tbody>{d.series.map((x) => <SeriesRow key={x.id} s={x} />)}</tbody></table>
            <div className="text-[10px] text-text-tertiary mt-1">Change is over a year: % for levels like prices, points for rates.</div></div>
        </Panel>
      </div>
      <Panel title={d.holdings ? `Largest holdings of ${d.etf} (top 10 = ${pc(d.holdings.top10_weight, 0).replace('+', '')} of ${d.holdings.count})` : 'Largest holdings'}>
        {d.holdings ? <div className="overflow-x-auto"><table className="w-full text-[11px] font-mono">
          <thead className="text-text-tertiary"><tr><th className="text-left font-normal">Company</th><th className="text-right font-normal">Weight</th>
            <th className="text-right font-normal">Market cap</th><th className="text-right font-normal">Fwd P/E</th><th className="text-right font-normal">Op. margin</th>
            <th className="text-right font-normal">Rev. growth</th><th className="text-right font-normal">Today</th></tr></thead>
          <tbody>{d.holdings.top.map((h) => <tr key={h.symbol} className="border-t border-border/50">
            <td className="py-0.5"><a className="text-bloomberg hover:underline" href={`#mkt/des/${encodeURIComponent(h.symbol)}`}>{h.symbol}</a> <span className="text-text-tertiary font-sans">{h.name}</span></td>
            <td className="text-right">{pc(h.weight).replace('+', '')}</td><td className="text-right">{bn(h.market_cap)}</td><td className="text-right">{n1(h.forward_pe)}</td>
            <td className="text-right">{h.op_margin == null ? '—' : `${fixedDp(h.op_margin, 1)}%`}</td>
            <td className={cn('text-right', tone(h.rev_growth))}>{h.rev_growth == null ? '—' : `${fixedDp(h.rev_growth, 1)}%`}</td>
            <td className={cn('text-right', tone(h.change_pct))}>{h.change_pct == null ? '—' : `${fixedDp(h.change_pct, 2)}%`}</td></tr>)}</tbody>
        </table></div> : <div className="text-[11px] text-text-tertiary">{d.errors.holdings ?? 'Holdings unavailable.'}</div>}
      </Panel>
      <Panel title="Headlines">
        {d.news.length ? <ul className="space-y-1 text-[11px]">{d.news.map((n) => <li key={n.title}>
          {n.url ? <a className="text-text-primary hover:text-bloomberg" href={n.url} target="_blank" rel="noopener noreferrer">{n.title}</a> : n.title}
          <span className="text-text-tertiary"> · {n.source}{n.time ? ` · ${String(n.time).slice(0, 10)}` : ''}</span></li>)}</ul>
          : <div className="text-[11px] text-text-tertiary">No recent headlines matched.</div>}
      </Panel>
      {Object.keys(d.errors).length > 0 && <div className="text-[10px] text-amber">Unavailable now: {Object.entries(d.errors).map(([k, e]) => `${k} (${e})`).join('; ')}</div>}
      <div className="text-[10px] text-text-tertiary">{d.source}{d.regime.note ? ` ${d.regime.note}` : ''}</div>
    </div>
  );
}
