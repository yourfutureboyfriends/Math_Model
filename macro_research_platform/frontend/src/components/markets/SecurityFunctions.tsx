import { WorkflowOpinion } from '@/components/ml/WorkflowOpinion';
import { StreetView } from './StreetView';
import {AnalystScenarios,DevelopedMarketContext} from './AnalystScenarios';
// Security function screens: ERN, ANR, HDS, DVD, OMON, RV, HP, BETA, DCF.
import { useMemo, useRef, useState } from 'react';
import { Download } from 'lucide-react';
import { cn } from '@/lib/utils';
import { LineChart } from '@/components/ui/LineChart';
import { Donut } from '@/components/ui/Donut';
import { CATEGORICAL } from '@/lib/chartPalette';
import { EChart } from '@/components/charts/EChart';
import { axisStyle } from '../charts/EChart.lib';
import { useChartTheme } from '../charts/EChart.lib';
import { alpha } from '../charts/EChart.lib';
import { color } from '../charts/EChart.lib';
import { Chg, ErrorBox, Loading, Panel } from './shared';
import { fmtBig } from './shared.lib';
import { fmtPct } from './shared.lib';
import { fmtPrice } from './shared.lib';
import { useJSON } from './shared.lib';

import { ExpectationsPanel } from './ExpectationsPanel';
import { download } from '../pe/peShared.lib';
import { valuationResearch } from './valuationResearch';
import { DcfScenarioLab } from './DcfScenarioLab';
import { earningsInsights } from '@/lib/earningsInsights';
import { fixedDp } from '@/lib/format';
import type { AnrResponse, BetaResponse, DvdResponse, ErnResponse, FundResponse, HdsResponse, HolderRow, HpResponse, OmonResponse, OmonTermResponse, OptionContract, PeerMedian, PeerMetrics, PeerRow, RvResponse } from '@/types/markets/security';
import type { DcfResponse, DdmDcfResponse, ExcessReturnDcfResponse, PriceOutlookData } from '@/types/markets/valuation';

const enc = encodeURIComponent;
const GRADES = ['strongBuy', 'buy', 'hold', 'sell', 'strongSell'] as const;
const GRADE_LABEL: Record<(typeof GRADES)[number], string> = { strongBuy: 'strong buy', buy: 'buy', hold: 'hold', sell: 'sell', strongSell: 'strong sell' };
type ChainColumn = 'bid' | 'ask' | 'iv' | 'delta' | 'gamma' | 'theta' | 'vega' | 'open_interest' | 'volume';
type RvColumn = 'market_cap_usd' | keyof PeerMetrics;
type PeerMultiple = 'ev_ebitda' | 'pe' | 'forward_pe' | 'price_to_sales' | 'price_to_book';
type PeerQuality = 'operating_margin' | 'roe' | 'revenue_growth' | 'gross_margin';
/** A peer on the valuation map: both plotted metrics present. */
type MapPoint = PeerRow & Record<PeerMultiple | PeerQuality, number>;
const n2 = (v: number | null | undefined, d = 2) => (v == null || !Number.isFinite(v) ? '—' : fixedDp(v, d));

function Stat({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: 'up' | 'down' | null }) {
  return (
    <div className="mkt-stat-card px-3 py-2 bg-surface-1 border border-border min-w-0">
      <div className="text-[10px] uppercase tracking-wider text-text-tertiary truncate">{label}</div>
      <div className={cn('font-mono text-base tabular-nums', tone === 'up' ? 'text-green' : tone === 'down' ? 'text-red' : 'text-text-primary')}>{value}</div>
      {sub && <div className="text-[10px] text-text-tertiary truncate">{sub}</div>}
    </div>
  );
}

function Bars({ data, height = 160, fmt = (v: number) => fixedDp(v, 2) }: { data: { label: string; a: number | null; b?: number | null }[]; height?: number; fmt?: (v: number) => string }) {
  const t = useChartTheme();
  const paired = data.some((d) => d.b != null);
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const accent = color('rgb(var(--c-bloomberg))', t.accent), est = alpha(t.mutedText, 0.55);
    const grad = (c: string) => ({ type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: c }, { offset: 1, color: alpha(c, 0.55) }] });
    return {
      legend: paired ? { top: 0, left: 0, data: ['Reported', 'Estimate'] } : { show: false }, toolbox: { show: false },
      grid: { left: 8, right: 8, top: paired ? 26 : 10, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: alpha(t.textStrong, 0.04) } },
        formatter: (ps: { dataIndex: number }[]) => { const d = data[ps[0].dataIndex]; let s = `<b>${d.label}</b>`;
          if (d.a != null) s += `<br/>${paired ? 'Reported ' : ''}${fmt(d.a)}`; if (d.b != null) s += `<br/>Estimate ${fmt(d.b)}`;
          if (d.a != null && d.b != null && d.b !== 0) s += `<br/><b style="color:${d.a >= d.b ? t.green : t.red}">${d.a >= d.b ? 'Beat' : 'Missed'} by ${fixedDp(Math.abs((d.a / d.b - 1) * 100), 1)}%</b>`;
          return s; } },
      xAxis: { type: 'category', data: data.map((d) => d.label), ...ax, splitLine: { show: false }, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, interval: 0, hideOverlap: true } },
      yAxis: { type: 'value', ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => fmt(v) } },
      series: [
        ...(paired ? [{ name: 'Estimate', type: 'bar', barMaxWidth: 22, barGap: '12%', itemStyle: { color: est, borderRadius: 3 }, data: data.map((d) => d.b ?? null) }] : []),
        { name: 'Reported', type: 'bar', barMaxWidth: 26, itemStyle: { borderRadius: 3, color: paired ? t.green : accent },
          data: data.map((d) => (d.a == null ? null : { value: d.a, itemStyle: { color: grad(d.b != null ? (d.a >= d.b ? t.green : t.red) : accent),
            borderRadius: d.a >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3] } })) },
      ],
    };
  }, [data, fmt, paired, t]);
  if (!data.some((d) => d.a != null || d.b != null)) return <div className="text-2xs text-text-tertiary">No data.</div>;
  return <EChart option={option} height={height + (paired ? 40 : 24)} ariaLabel="Bar chart" />;
}

// ── ERN ──────────────────────────────────────────────────────────────────────
export function ErnView({ symbol }: { symbol: string }) {
  const { data, error, loading } = useJSON<ErnResponse>(`/api/v1/mkt/ern/${enc(symbol)}`);
  if (loading && !data) return <Loading label="Loading earnings…" />;
  if (error) return <ErrorBox msg={error} />;
  if (!data) return null;
  const hist = [...data.history].reverse().slice(-12);
  const up = data.upcoming?.[0];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Next report" value={up ? up.date : '—'} sub={up?.eps_estimate != null ? `EPS estimate ${n2(up.eps_estimate)} ${data.currency ?? ''}` : 'No date announced'} />
        <Stat label="Beat rate" value={data.beat_rate != null ? fmtPct(data.beat_rate, 0).replace('+', '') : '—'} sub={data.history.length ? `of ${data.surprise_sample ?? data.history.filter((h) => h.surprise_pct != null).length} reports with surprise data` : 'No recent reports'} />
        <Stat label="Average surprise" value={data.avg_surprise_pct != null ? `${data.avg_surprise_pct > 0 ? '+' : ''}${fixedDp(data.avg_surprise_pct, 1)}%` : '—'}
          tone={(data.avg_surprise_pct ?? 0) > 0 ? 'up' : (data.avg_surprise_pct ?? 0) < 0 ? 'down' : null} />
        <Stat label="Last report" value={hist.length ? hist[hist.length - 1].date : '—'} sub={hist.length ? `EPS ${n2(hist[hist.length - 1].eps_reported)} vs ${n2(hist[hist.length - 1].eps_estimate)} est.` : ''} />
      </div>
      {data.note && <div className="text-2xs text-amber">{data.note}</div>}
      <Panel title="Earnings expectations · 30-day changes">
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2">
          {earningsInsights(data.estimates).map((r) => <div key={r.period} className="p-3 border border-border rounded-lg">
            <div className="font-mono text-sm text-text-primary">{r.period} · {r.analysts ?? '—'} analysts</div>
            <div className="text-xs mt-2">EPS revision: {r.change == null ? 'Unavailable' : `${r.change > 0 ? '+' : ''}${fixedDp(r.change, 1)}%`}</div>
            <div className="text-xs">Revision balance: {r.breadth == null ? 'Unavailable' : `${fixedDp(r.breadth, 0)}%`}</div>
            <div className="text-xs">Estimate range / |mean|: {r.dispersion == null ? 'Unavailable' : `${fixedDp(r.dispersion, 0)}%`}</div>
            {r.analysts != null && r.analysts < 5 && <div className="text-amber text-xs mt-1">Limited analyst coverage</div>}
          </div>)}
        </div>
        {!data.estimates?.eps?.length && <p className="text-xs text-text-tertiary">No consensus sample available.</p>}
        <p className="text-[10px] text-text-tertiary mt-2">EPS revision = (current − 30-day estimate) / |30-day estimate|. Revision balance = (up − down) / (up + down); counts may overlap and are not unique analysts. Range measures disagreement, not a confidence interval. Provider snapshots are not a point-in-time archive.</p>
      </Panel>

      {hist.length > 0 && <Panel title="Reported EPS vs estimate — green = beat, red = miss (grey = estimate)">
        <Bars data={hist.map((h) => ({ label: h.date.slice(2, 7), a: h.eps_reported, b: h.eps_estimate }))} />
      </Panel>}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="Consensus estimates">
          <EstTable rows={data.estimates.eps} cols={[['avg', 'EPS (avg)'], ['low', 'Low'], ['high', 'High'], ['yearAgoEps', 'Year ago'], ['growth', 'Growth', 'pct'], ['numberOfAnalysts', 'Analysts', 'int']]} />
          <div className="mt-3"><EstTable rows={data.estimates.revenue} cols={[['avg', 'Revenue (avg)', 'big'], ['low', 'Low', 'big'], ['high', 'High', 'big'], ['growth', 'Growth', 'pct'], ['numberOfAnalysts', 'Analysts', 'int']]} /></div>
        </Panel>
        <Panel title="How estimates are moving">
          <EstTable rows={data.estimates.eps_trend} cols={[['current', 'Now'], ['7daysAgo', '7 days ago'], ['30daysAgo', '30 days'], ['60daysAgo', '60 days'], ['90daysAgo', '90 days']]} />
          <div className="mt-3"><EstTable rows={data.estimates.eps_revisions} cols={[['upLast7days', 'Up 7d', 'int'], ['upLast30days', 'Up 30d', 'int'], ['downLast7Days', 'Down 7d', 'int'], ['downLast30days', 'Down 30d', 'int']]} /></div>
          <div className="text-[10px] text-text-tertiary mt-2">Periods: 0q = current quarter, +1q = next, 0y = this fiscal year, +1y = next.</div>
        </Panel>
      </div>
      <div className="text-[10px] text-text-tertiary">{data.source}</div>
    </div>
  );
}

function EstTable({ rows, cols }: { rows: ({ period: string } & Record<string, unknown>)[] | undefined; cols: [string, string, string?][] }) {
  if (!rows?.length) return <div className="text-2xs text-text-tertiary">Not available.</div>;
  const f = (v: number | null | undefined, kind?: string) => v == null ? '—' : kind === 'pct' ? fmtPct(v, 1) : kind === 'big' ? fmtBig(v) : kind === 'int' ? String(Math.round(v)) : n2(v);
  return (
    <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-2xs font-mono">
      <thead><tr className="text-text-tertiary"><th className="text-left font-normal">Period</th>{cols.map(([, l]) => <th key={l} className="text-right font-normal">{l}</th>)}</tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.period} className="border-t border-border-subtle"><td className="text-text-secondary">{r.period}</td>
          {cols.map(([k, l, kind]) => <td key={l} className="text-right">{f(r[k] as number | null | undefined, kind)}</td>)}</tr>))}</tbody>
    </table></div>
  );
}

// ── ANR ──────────────────────────────────────────────────────────────────────
export function AnrView({ symbol }: { symbol: string }) {
  const { data, error, loading } = useJSON<AnrResponse>(`/api/v1/mkt/anr/${enc(symbol)}`);
  if (loading && !data) return <Loading label="Loading analyst data…" />;
  if (error) return <ErrorBox msg={error} />;
  if (!data) return null;
  const t: Partial<NonNullable<AnrResponse['targets']>> = data.targets ?? {};
  const now = data.summary?.[0];
  const total = now ? GRADES.reduce((a, k) => a + (now[k] ?? 0), 0) : 0;
  const up = t.mean && t.current ? t.mean / t.current - 1 : null;
  const pos = (v: number) => (t.high && t.low && t.high > t.low ? ((v - t.low) / (t.high - t.low)) * 100 : 50);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Consensus" value={(data.recommendation ?? '—').replace('_', ' ')} sub={`${data.analysts ?? total} analysts`} />
        <Stat label="Mean target" value={fmtPrice(t.mean)} sub={data.currency} />
        <Stat label="Implied move" value={up != null ? fmtPct(up, 1) : '—'} tone={up != null ? (up > 0 ? 'up' : 'down') : null} sub="mean target vs price" />
        <Stat label="Target range" value={t.low != null ? `${fmtPrice(t.low)} – ${fmtPrice(t.high)}` : '—'} />
      </div>
      {t.low != null && t.current != null && (
        <Panel title="Price vs analyst target range">
          <div className="relative h-10 mx-2">
            <div className="absolute top-4 left-0 right-0 h-1.5 bg-surface-3" />
            {[['Low', t.low], ['Mean', t.mean], ['High', t.high]].map(([l, v]) => v != null && (
              <div key={l as string} className="absolute top-2 -translate-x-1/2 text-center" style={{ left: `${pos(v as number)}%` }}>
                <div className="w-0.5 h-5 bg-text-tertiary mx-auto" /><div className="text-[10px] text-text-tertiary whitespace-nowrap">{l} {fmtPrice(v as number)}</div></div>))}
            <div className="absolute top-1 -translate-x-1/2" style={{ left: `${Math.max(0, Math.min(100, pos(t.current)))}%` }} title={`Price ${fmtPrice(t.current)}`}>
              <div className="w-3 h-3 rotate-45 bg-bloomberg mt-1.5" /></div>
          </div>
          <div className="text-[10px] text-text-tertiary mt-3">◆ = current price {fmtPrice(t.current)}</div>
        </Panel>
      )}
      <div className="grid grid-cols-1 lg:grid-cols-[1fr_1.4fr] gap-3">
        <Panel title="Ratings over the last 4 months">
          <div className="space-y-2">{(data.summary ?? []).map((r) => {
            const tot = GRADES.reduce((a, k) => a + (r[k] ?? 0), 0) || 1;
            const segs: [string, number, string][] = [['Strong buy', r.strongBuy, 'rgb(var(--c-green))'], ['Buy', r.buy, 'rgb(var(--c-green) / 0.55)'],
              ['Hold', r.hold, 'var(--text-tertiary)'], ['Sell', r.sell, 'rgb(var(--c-red) / 0.6)'], ['Strong sell', r.strongSell, 'rgb(var(--c-red))']];
            return (
              <div key={r.period} className="grid grid-cols-[3rem_1fr_2rem] items-center gap-2 text-2xs">
                <span className="text-text-tertiary">{r.period === '0m' ? 'Now' : r.period.replace('-', '−').replace('m', ' mo')}</span>
                <div className="flex h-3 overflow-hidden">{segs.map(([l, v, c]) => v ? <div key={l} title={`${l}: ${v}`} style={{ width: `${(v / tot) * 100}%`, background: c }} /> : null)}</div>
                <span className="font-mono text-text-tertiary text-right">{tot}</span>
              </div>);
          })}</div>
          <div className="flex flex-wrap gap-3 mt-2 text-[10px] text-text-tertiary">
            <span><i className="inline-block w-2 h-2 mr-1" style={{ background: 'rgb(var(--c-green))' }} />Strong buy</span>
            <span><i className="inline-block w-2 h-2 mr-1" style={{ background: 'rgb(var(--c-green) / 0.55)' }} />Buy</span>
            <span><i className="inline-block w-2 h-2 mr-1" style={{ background: 'var(--text-tertiary)' }} />Hold</span>
            <span><i className="inline-block w-2 h-2 mr-1" style={{ background: 'rgb(var(--c-red))' }} />Sell</span>
          </div>
        </Panel>
        <Panel title="Recent rating and target changes">
          <div className="max-h-80 overflow-y-auto"><table className="w-full text-2xs">
            <thead className="sticky top-0 bg-surface-1"><tr className="text-text-tertiary"><th className="text-left font-normal">Date</th><th className="text-left font-normal">Firm</th>
              <th className="text-left font-normal">Rating</th><th className="text-right font-normal pr-3">Target</th></tr></thead>
            <tbody>{data.changes.map((c, i) => (
              <tr key={i} className="border-t border-border-subtle">
                <td className="font-mono text-text-tertiary py-1 whitespace-nowrap pr-2">{c.date}</td><td className="text-text-primary truncate max-w-[9rem]" title={c.Firm}>{c.Firm}</td>
                <td className="text-text-secondary">{c.FromGrade && c.FromGrade !== c.ToGrade ? <>{c.FromGrade} → </> : null}
                  <span className={/up/i.test(c.Action) ? 'text-green' : /down/i.test(c.Action) ? 'text-red' : ''}>{c.ToGrade}</span></td>
                <td className="text-right font-mono whitespace-nowrap pr-3">{c.currentPriceTarget ? <>{c.priorPriceTarget ? <span className="text-text-tertiary">{fmtPrice(c.priorPriceTarget)} → </span> : null}
                  <span className={c.currentPriceTarget > (c.priorPriceTarget ?? c.currentPriceTarget) ? 'text-green' : c.currentPriceTarget < (c.priorPriceTarget ?? 0) ? 'text-red' : ''}>{fmtPrice(c.currentPriceTarget)}</span></> : '—'}</td>
              </tr>))}</tbody>
          </table></div>
        </Panel>
      </div>
      {((data.analyst_actions?.length ?? 0) > 0 || data.fmp) && (
        <div className="grid grid-cols-1 lg:grid-cols-[1.4fr_1fr] gap-3">
          {data.analyst_actions && data.analyst_actions.length > 0 && (
            <Panel title="Analyst actions — firm and analyst (Benzinga)">
              <div className="max-h-80 overflow-y-auto"><table className="w-full text-2xs">
                <thead className="sticky top-0 bg-surface-1"><tr className="text-text-tertiary"><th className="text-left font-normal">Date</th><th className="text-left font-normal">Firm · analyst</th>
                  <th className="text-left font-normal">Action</th><th className="text-right font-normal pr-3">Target</th></tr></thead>
                <tbody>{data.analyst_actions.map((a, i) => (
                  <tr key={i} className="border-t border-border-subtle">
                    <td className="font-mono text-text-tertiary py-1 whitespace-nowrap pr-2">{a.date}</td>
                    <td className="text-text-primary truncate max-w-[14rem]" title={`${a.firm}${a.analyst ? ` · ${a.analyst}` : ''}`}>{a.firm}{a.analyst ? <span className="text-text-tertiary"> · {a.analyst}</span> : null}</td>
                    <td className={/upgrade/i.test(a.action) ? 'text-green' : /downgrade/i.test(a.action) ? 'text-red' : 'text-text-secondary'}>
                      {a.action}{a.rating ? `: ${a.rating_prior && a.rating_prior !== a.rating ? `${a.rating_prior} → ` : ''}${a.rating}` : ''}</td>
                    <td className="text-right font-mono whitespace-nowrap pr-3">{a.pt ? <>{a.pt_prior ? <span className="text-text-tertiary">{fmtPrice(a.pt_prior)} → </span> : null}
                      <span className={(a.pt_change ?? 0) > 0 ? 'text-green' : (a.pt_change ?? 0) < 0 ? 'text-red' : ''}>{fmtPrice(a.pt)}</span></> : '—'}</td>
                  </tr>))}</tbody>
              </table></div>
            </Panel>)}
          {data.fmp && (
            <Panel title="Target trend and grade consensus (FMP)">
              <div className="grid grid-cols-3 gap-2 text-2xs">
                {data.fmp.target_trend.map((t) => (
                  <div key={t.window} className="border border-border-subtle p-2"><div className="text-text-tertiary">Avg new target, {t.window}</div>
                    <div className="font-mono text-sm text-text-primary">{fmtPrice(t.average)}</div><div className="text-text-tertiary">{t.count ?? 0} targets</div></div>))}
              </div>
              <div className="text-2xs text-text-secondary mt-2">Target consensus {fmtPrice(data.fmp.target?.consensus)} (median {fmtPrice(data.fmp.target?.median)}, range {fmtPrice(data.fmp.target?.low)}–{fmtPrice(data.fmp.target?.high)})</div>
              <div className="text-2xs text-text-secondary mt-1">Grades: {GRADES.map((k) => `${GRADE_LABEL[k]} ${data.fmp?.consensus?.[k] ?? 0}`).join(' · ')} → <span className="text-text-primary">{data.fmp.consensus?.label ?? '—'}</span></div>
              <div className="text-[10px] text-text-tertiary mt-1">A falling average of new targets (month below quarter below year) means analysts are cutting.</div>
            </Panel>)}
        </div>)}
    </div>
  );
}

// ── HDS ──────────────────────────────────────────────────────────────────────
export function HdsView({ symbol }: { symbol: string }) {
  const { data, error, loading } = useJSON<HdsResponse>(`/api/v1/mkt/hds/${enc(symbol)}`);
  if (loading && !data) return <Loading label="Loading holders…" />;
  if (error) return <ErrorBox msg={error} />;
  if (!data) return null;
  const b = data.breakdown;
  const inst = b.institutionsPercentHeld, ins = b.insidersPercentHeld;
  const other = inst != null && ins != null ? Math.max(0, 1 - inst - ins) : null;
  const table = (rows: HolderRow[]) => (
    <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-2xs">
      <thead><tr className="text-text-tertiary"><th className="text-left font-normal">Holder</th><th className="text-right font-normal">% held</th>
        <th className="text-right font-normal">Shares</th><th className="text-right font-normal">Value{data.value_currency ? ` (${data.value_currency})` : ''}</th><th className="text-right font-normal">Change</th></tr></thead>
      <tbody>{rows.map((r, i) => (
        <tr key={i} className="border-t border-border-subtle"><td className="py-1 text-text-primary truncate max-w-[14rem]">{r.Holder}</td>
          <td className="text-right font-mono">{fmtPct(r.pctHeld, 2).replace('+', '')}</td><td className="text-right font-mono">{fmtBig(r.Shares)}</td>
          <td className="text-right font-mono">{fmtBig(r.Value)}</td><td className="text-right"><Chg v={r.pctChange} d={1} /></td></tr>))}</tbody>
    </table></div>);
  return (
    <div className="space-y-3">
      {data.note && <div className="text-2xs text-amber border border-amber/40 bg-amber/5 px-2 py-1">{data.note}</div>}
      <div className="grid grid-cols-1 lg:grid-cols-[280px_1fr] gap-3">
        <Panel title="Who owns it">
          {inst != null ? <Donut data={ins != null ? [{ label: 'Institutions', value: inst }, { label: 'Insiders', value: ins }, { label: 'Retail & other', value: other ?? 0 }]
              : [{ label: 'Institutions', value: inst }, { label: 'Not split (insider share not reported)', value: Math.max(0, 1 - inst) }]}
            fmt={(v) => `${fixedDp((v * 100), 1)}%`} centerValue={b.institutionsCount ? Math.round(b.institutionsCount).toLocaleString() : undefined} centerLabel="institutions" />
            : <div className="text-2xs text-text-tertiary">No ownership split available.</div>}
        </Panel>
        <Panel title="Top institutions (13F)">{data.institutions.length ? table(data.institutions) : <div className="text-2xs text-text-tertiary">None reported.</div>}</Panel>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="Top mutual funds">{data.funds.length ? table(data.funds) : <div className="text-2xs text-text-tertiary">None reported.</div>}</Panel>
        <Panel title="Insider transactions (Form 4)">
          {data.insiders.length ? <div className="max-h-80 overflow-y-auto"><table className="w-full text-2xs">
            <thead className="sticky top-0 bg-surface-1"><tr className="text-text-tertiary"><th className="text-left font-normal">Date</th><th className="text-left font-normal">Insider</th>
              <th className="text-left font-normal">Transaction</th><th className="text-right font-normal">Shares</th><th className="text-right font-normal pr-3">Value</th></tr></thead>
            <tbody>{data.insiders.map((r, i) => (
              <tr key={i} className="border-t border-border-subtle" title={r.Text ?? ''}>
                <td className="font-mono text-text-tertiary py-1">{r['Start Date']}</td><td className="text-text-primary truncate max-w-[10rem]">{r.Insider}<span className="text-text-tertiary"> · {r.Position}</span></td>
                <td className={cn(/sale|sell/i.test(r.Text ?? r.Transaction ?? '') ? 'text-red' : /purchase|buy/i.test(r.Text ?? r.Transaction ?? '') ? 'text-green' : 'text-text-secondary')}>
                  {r.Transaction || (r.Text ?? '').split(' at ')[0]}</td>
                <td className="text-right font-mono">{fmtBig(r.Shares)}</td><td className="text-right font-mono pr-3">{fmtBig(r.Value)}</td></tr>))}</tbody>
          </table></div> : <div className="text-2xs text-text-tertiary">No recent insider filings.</div>}
        </Panel>
      </div>
      <div className="text-[10px] text-text-tertiary">{data.source}. 13F holdings are reported quarterly with up to a 45-day lag.</div>
    </div>
  );
}

// ── DVD ──────────────────────────────────────────────────────────────────────
export function DvdView({ symbol }: { symbol: string }) {
  const { data, error, loading } = useJSON<DvdResponse>(`/api/v1/mkt/dvd/${enc(symbol)}`);
  if (loading && !data) return <Loading label="Loading dividends…" />;
  if (error) return <ErrorBox msg={error} />;
  if (!data) return null;
  if (!data.payments.length) return <Panel title="Dividends"><div className="text-2xs text-text-tertiary">{symbol} has not paid dividends in Yahoo's records.</div></Panel>;
  const g = data.growth;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        <Stat label="Yield" value={data.dividend_yield != null ? fmtPct(data.dividend_yield, 2).replace('+', '') : '—'}
          sub={data.ttm_dividends ? `${n2(data.ttm_dividends)} ${data.currency} last 12 months${data.forward_rate ? ` · ${n2(data.forward_rate)} indicated` : ''}` : data.forward_rate ? `${n2(data.forward_rate)} ${data.currency} / yr` : ''} />
        <Stat label="Payout ratio" value={data.payout_ratio != null ? fmtPct(data.payout_ratio, 0).replace('+', '') : '—'} sub="of earnings" />
        <Stat label="Growth 5y / yr" value={g['5y'] != null ? fmtPct(g['5y'], 1) : '—'} tone={(g['5y'] ?? 0) > 0 ? 'up' : (g['5y'] ?? 0) < 0 ? 'down' : null} sub={g['10y'] != null ? `10y ${fmtPct(g['10y'], 1)}` : ''} />
        <Stat label="Consecutive increases" value={`${data.consecutive_increases} yrs`} sub={data.consecutive_increases >= 50 ? 'Dividend King' : data.consecutive_increases >= 25 ? 'Dividend Aristocrat territory' : ''} />
        <Stat label="Last payment" value={`${n2(data.payments[0].amount, 4)}`} sub={data.payments[0].date} />
      </div>
      <Panel title={`Dividends per share by year (${data.currency})`}>
        <Bars data={data.annual.map((a) => ({ label: String(a.year).slice(2), a: a.total }))} fmt={(v) => fixedDp(v, 3)} />
      </Panel>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="Payment history">
          <div className="max-h-72 overflow-y-auto"><table className="w-full text-2xs font-mono"><tbody>{data.payments.map((p) => (
            <tr key={p.date} className="border-t border-border-subtle"><td className="text-text-tertiary py-0.5">{p.date}</td><td className="text-right">{n2(p.amount, 4)}</td></tr>))}</tbody></table></div>
        </Panel>
        <Panel title="Stock splits">
          {data.splits.length ? <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-2xs font-mono"><tbody>{data.splits.map((s) => (
            <tr key={s.date} className="border-t border-border-subtle"><td className="text-text-tertiary py-0.5">{s.date}</td><td className="text-right">{s.ratio >= 1 ? `${s.ratio}-for-1` : `1-for-${fixedDp((1 / s.ratio), 0)}`}</td></tr>))}</tbody></table></div>
            : <div className="text-2xs text-text-tertiary">No splits.</div>}
        </Panel>
      </div>
      <div className="text-[10px] text-text-tertiary">{data.source}. Amounts are split-adjusted. Increase streak uses each year's median payment.</div>
    </div>
  );
}

// ── OMON ─────────────────────────────────────────────────────────────────────
/** Open interest by strike — calls up, puts down — with the underlying and max pain marked:
 *  where positioning (and often pinning into expiry) is concentrated. */
function OpenInterest({ data, rows }: { data: OmonResponse; rows: { k: number; c?: OptionContract; p?: OptionContract }[] }) {
  const t = useChartTheme();
  const pts = rows.filter((r) => (r.c?.open_interest ?? 0) + (r.p?.open_interest ?? 0) > 0);
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const strikes = pts.map((r) => r.k);
    const near = (v: number | null | undefined) => (v == null ? null : strikes.reduce((b, k, i) => (Math.abs(k - v) < Math.abs(strikes[b] - v) ? i : b), 0));
    const accent = color('rgb(var(--c-bloomberg))', t.accent);
    const marks = [
      near(data.underlying) != null && { xAxis: near(data.underlying), lineStyle: { color: accent }, label: { formatter: `spot ${fmtPrice(data.underlying)}`, color: accent } },
      data.max_pain != null && data.max_pain !== data.underlying && near(data.max_pain) != null && { xAxis: near(data.max_pain), lineStyle: { color: t.text }, label: { formatter: `max pain ${fmtPrice(data.max_pain)}`, color: t.text, position: 'start' } },
    ].filter(Boolean);
    return {
      legend: { top: 0, left: 0, data: ['Calls', 'Puts'] }, toolbox: { show: false },
      grid: { left: 8, right: 8, top: 40, bottom: 18, containLabel: true },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: number) => fmtBig(Math.abs(v)) },
      xAxis: { type: 'category', data: strikes.map((k) => fmtPrice(k)), ...ax, splitLine: { show: false }, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, hideOverlap: true } },
      yAxis: { type: 'value', ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => fmtBig(Math.abs(v)) } },
      series: [
        { name: 'Calls', type: 'bar', stack: 'oi', barCategoryGap: '25%', itemStyle: { color: alpha(t.green, 0.8), borderRadius: [2, 2, 0, 0] }, data: pts.map((r) => r.c?.open_interest ?? 0),
          markLine: { symbol: 'none', silent: true, lineStyle: { type: [3, 3] }, label: { position: 'end', fontSize: 9 }, data: marks } },
        { name: 'Puts', type: 'bar', stack: 'oi', itemStyle: { color: alpha(t.red, 0.8), borderRadius: [0, 0, 2, 2] }, data: pts.map((r) => -(r.p?.open_interest ?? 0)) },
      ],
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, data, t]);
  if (pts.length < 3) return null;
  const oc = pts.reduce((a, r) => a + (r.c?.open_interest ?? 0), 0), op = pts.reduce((a, r) => a + (r.p?.open_interest ?? 0), 0);
  return (
    <Panel title={`Open interest by strike · ${data.expiry}`} right={<span className="text-[10px] text-text-tertiary">calls {fmtBig(oc)} · puts {fmtBig(op)} (strikes shown)</span>}>
      <EChart option={option} height={250} ariaLabel="Open interest by strike: calls above, puts below" />
    </Panel>
  );
}

export function OmonView({ symbol }: { symbol: string }) {
  const [expiry, setExpiry] = useState<string | null>(null);
  const [range, setRange] = useState(10);
  const { data, error, loading } = useJSON<OmonResponse>(`/api/v1/mkt/omon/${enc(symbol)}${expiry ? `?expiry=${expiry}` : ''}`, 300_000);
  const term = useJSON<OmonTermResponse>(`/api/v1/mkt/omon/${enc(symbol)}/term`);
  const rows = useMemo(() => {
    if (!data) return [];
    const strikes = Array.from(new Set([...data.calls, ...data.puts].map((r) => r.strike))).sort((a, b) => a - b) as number[];
    const atm = strikes.reduce((b, k) => (Math.abs(k - data.underlying) < Math.abs(b - data.underlying) ? k : b), strikes[0]);
    const i = strikes.indexOf(atm);
    const shown = strikes.slice(Math.max(0, i - range), i + range + 1);
    const above = shown.find((k) => k >= data.underlying);         // the spot line sits just above this strike
    return shown.map((k) => ({ k, c: data.calls.find((x) => x.strike === k), p: data.puts.find((x) => x.strike === k), atm: k === atm, spot: k === above && k !== shown[0] }));
  }, [data, range]);
  if (loading && !data) return <Loading label="Loading option chain…" />;
  if (error) return <ErrorBox msg={error} />;
  if (!data) return null;
  const cell = (r: OptionContract | undefined, k: ChainColumn, d = 2) => r?.[k] == null ? '—' : k === 'iv' ? `${fixedDp((r[k] * 100), 1)}%` : k === 'open_interest' || k === 'volume' ? fmtBig(r[k]) : n2(r[k], d);
  const cols: [ChainColumn, string, number?][] = [['bid', 'Bid'], ['ask', 'Ask'], ['iv', 'IV'], ['delta', 'Δ', 3], ['gamma', 'Γ', 4], ['theta', 'Θ/day', 3], ['vega', 'Vega', 3], ['open_interest', 'OI'], ['volume', 'Vol']];
  return (
    <div className="space-y-3">
      {data.warning && <div className="px-3 py-2 border border-amber/50 bg-amber/5 text-2xs text-amber">{data.warning}</div>}
      <div className="mkt-controls flex flex-wrap items-center gap-2">
        <label className="text-2xs text-text-tertiary">Expiry
          <select value={data.expiry} onChange={(e) => setExpiry(e.target.value)} className="ml-2 bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary">
            {data.expirations.map((e: string) => <option key={e} value={e}>{e}</option>)}</select></label>
        <label className="text-2xs text-text-tertiary">Strikes around the money
          <select value={range} onChange={(e) => setRange(Number(e.target.value))} className="ml-2 bg-surface-1 border border-border px-2 py-1 text-xs text-text-primary">
            {[5, 10, 20, 50].map((n) => <option key={n} value={n}>±{n}</option>)}</select></label>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
        <Stat label="Underlying" value={fmtPrice(data.underlying)} sub={data.currency} />
        <Stat label="Days to expiry" value={data.days} sub={data.sessions != null ? `${+fixedDp(Number(data.sessions), 1)} trading sessions` : undefined} />
        <Stat label="ATM implied vol" value={data.atm_iv != null ? `${fixedDp((data.atm_iv * 100), 1)}%` : '—'} />
        <Stat label="Expected move" value={data.expected_move != null ? `±${fmtPrice(data.expected_move)}` : '—'} sub={data.expected_move ? `±${fixedDp(((data.expected_move / data.underlying) * 100), 1)}% by expiry (1σ)` : ''} />
        <Stat label="Put / call (OI)" value={n2(data.put_call_oi)} sub={`volume ${n2(data.put_call_volume)}`} />
        <Stat label="Max pain" value={fmtPrice(data.max_pain)} sub="strike with least option payout" />
      </div>
      <Panel title={`Chain — calls left, puts right · ${data.expiry}`}>
        <div className="overflow-x-auto"><table className="w-full text-[11px] font-mono tabular-nums">
          <thead><tr className="text-text-tertiary">
            {cols.map(([, l]) => <th key={`c${l}`} className="font-normal text-right px-1.5">{l}</th>)}
            <th className="font-normal text-center px-2 text-text-primary">Strike</th>
            {cols.map(([, l]) => <th key={`p${l}`} className="font-normal text-right px-1.5">{l}</th>)}</tr></thead>
          <tbody>{rows.map(({ k, c, p, atm, spot }) => (
            <tr key={k} title={spot ? `Underlying ${fmtPrice(data.underlying)} lies between this strike and the one above` : undefined}
              className={cn('border-t', spot ? 'border-t-2 border-t-bloomberg/70' : 'border-border-subtle', atm && 'bg-surface-2/60')}>
              {cols.map(([key, l, d]) => <td key={`c${l}`} className={cn('text-right px-1.5 py-0.5', c?.itm && 'bg-blue/5')}>{cell(c, key, d)}</td>)}
              <td className="text-center px-2 font-semibold text-text-primary bg-surface-2">{n2(k)}</td>
              {cols.map(([key, l, d]) => <td key={`p${l}`} className={cn('text-right px-1.5 py-0.5', p?.itm && 'bg-blue/5')}>{cell(p, key, d)}</td>)}
            </tr>))}</tbody>
        </table></div>
        <div className="text-[10px] text-text-tertiary mt-2">Shaded = in the money. The orange line marks the underlying price. Θ is per trading day (time measured in trading sessions); Vega per 1 vol point. {data.source}</div>
      </Panel>
      <OpenInterest data={data} rows={rows} />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="Volatility smile (out-of-the-money IV by strike)">
          {data.smile.length > 2 ? <div className="mkt-chart-surface"><LineChart rows={data.smile.map((s) => ({ ...s, x: fixedDp(s.strike, 0) }))} x="x" height={200}
            lines={[{ key: 'iv', label: 'IV', color: CATEGORICAL[0] }]} fmt={(v) => `${fixedDp((v * 100), 1)}%`} /></div> : <div className="text-2xs text-text-tertiary">Not enough quotes.</div>}
        </Panel>
        <Panel title="Term structure (ATM IV by expiry)">
          {term.data && term.data.term.length > 1 ? <div className="mkt-chart-surface"><LineChart rows={term.data.term.map((t) => ({ ...t, x: t.expiry }))} x="x" height={200}
            lines={[{ key: 'atm_iv', label: 'ATM IV', color: CATEGORICAL[1] }]} fmt={(v) => `${fixedDp((v * 100), 1)}%`} /></div>
            : term.loading ? <Loading /> : <div className="text-2xs text-text-tertiary">Not enough expiries priced.</div>}
        </Panel>
      </div>
    </div>
  );
}

// ── RV ───────────────────────────────────────────────────────────────────────
export function RvView({ symbol, onOpen }: { symbol: string; onOpen: (s: string) => void }) {
  const { data, error, loading } = useJSON<RvResponse>(`/api/v1/mkt/rv/${enc(symbol)}`);
  const [sort, setSort] = useState<RvColumn>('market_cap_usd');
  const [area, setArea] = useState<string>('all');
  if (loading && !data) return <Loading label="Finding peers in 17 markets…" />;
  if (error) return <ErrorBox msg={error} />;
  if (!data) return null;
  const cols: [RvColumn, string, 'x' | 'pct' | 'big'][] = [['market_cap_usd', 'Mkt cap $', 'big'], ['pe', 'P/E', 'x'], ['forward_pe', 'Fwd P/E', 'x'], ['ev_ebitda', 'EV/EBITDA', 'x'],
    ['price_to_book', 'P/B', 'x'], ['price_to_sales', 'P/S', 'x'], ['gross_margin', 'Gross mgn', 'pct'], ['operating_margin', 'Op mgn', 'pct'], ['roe', 'ROE', 'pct'],
    ['revenue_growth', 'Rev growth (qtr y/y)', 'pct'], ['dividend_yield', 'Yield', 'pct']];
  const f = (v: number | null | undefined, kind: string) => v == null ? <span className="text-text-tertiary">n/m</span> : kind === 'big' ? fmtBig(v) : kind === 'pct' ? `${fixedDp((v * 100), 1)}%` : fixedDp(v, 1);
  const regions: string[] = data.regions ?? ['All'];
  const rmed: Record<string, PeerMedian> = data.region_median ?? {};
  const subj = data.rows.find((r) => r.subject);
  const srt = (rs: PeerRow[]) => [...rs].sort((a, b) => (b[sort] ?? -1e18) - (a[sort] ?? -1e18));
  const shown = area === 'all' ? regions : [area];
  const Row = ({ r, med }: { r: PeerRow; med: PeerMedian | undefined }) => (
    <tr onClick={() => !r.subject && onOpen(r.symbol)} className={cn('border-t border-border-subtle', r.subject ? 'bg-bloomberg/10' : 'cursor-pointer hover:bg-surface-3')} tabIndex={0} onKeyDown={e=>{if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();e.currentTarget.click();}}}>
      <td className="py-1 pr-2"><span className="font-mono text-text-primary">{r.symbol}</span> <span className="text-text-secondary">{r.name}</span>
        {r.country && <span className="text-text-tertiary"> · {r.country}</span>}</td>
      {cols.map(([k, , kind]) => {
        const v = r[k], m = k === 'market_cap_usd' ? undefined : med?.[k];
        const better = m != null && v != null && k !== 'market_cap_usd' ? (kind === 'x' ? v < m : v > m) : null;
        return <td key={k} className={cn('text-right font-mono px-1.5', better === true && 'text-green', better === false && 'text-text-secondary')}>{f(v, kind)}</td>;
      })}
    </tr>);
  const MedRow = ({ label, med, strong }: { label: string; med: PeerMedian | undefined; strong?: boolean }) => (
    <tr className={cn('border-t', strong ? 'border-t-2 border-border font-semibold' : 'border-border-subtle bg-surface-2/60')}>
      <td className="py-1 text-text-secondary">{label}{med?.n != null && <span className="text-text-tertiary font-normal"> ({med.n})</span>}</td>
      {cols.map(([k, , kind]) => <td key={k} className="text-right font-mono px-1.5 text-text-primary">{k === 'market_cap_usd' ? '' : f(med?.[k], kind)}</td>)}</tr>);
  const imp = data.implied_price ?? {};
  const impKeys: [PeerMultiple, string][] = [['pe', 'P/E'], ['forward_pe', 'Forward P/E'], ['ev_ebitda', 'EV/EBITDA'], ['price_to_book', 'P/B'], ['price_to_sales', 'P/S']];
  return (
    <div className="space-y-3">
    <Panel title={`${data.industry} peers by region — click a column to sort, a row to open`} right={<div className="flex gap-1 text-[11px]">
      {['all', ...regions].map((a) => <button key={a} onClick={() => setArea(a)} className={cn('px-2 py-0.5 border rounded-sm', area === a ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>
        {a === 'all' ? 'All regions' : a}{a === data.home_region ? ' ★' : ''}</button>)}</div>}>
      <div className="overflow-x-auto"><table className="w-full text-2xs">
        <thead><tr className="text-text-tertiary"><th className="text-left font-normal py-1">Company</th>
          {cols.map(([k, l]) => <th key={k} onClick={() => setSort(k)} className={cn('text-right font-normal cursor-pointer hover:text-text-primary px-1.5', sort === k && 'text-bloomberg')}>{l}</th>)}</tr></thead>
        <tbody>
          {subj && <Row r={subj} med={(subj.region ? rmed[subj.region] : undefined) ?? data.peer_median} />}
          {shown.map((a) => {
            const rs = srt(data.rows.filter((r) => !r.subject && (r.region === a || !data.regions)));
            return [
              <tr key={`h${a}`}><td colSpan={cols.length + 1} className="pt-3 pb-1 text-[10px] uppercase tracking-wider text-bloomberg font-semibold">{a}{a === data.home_region ? ' — home region' : ''}</td></tr>,
              ...rs.map((r) => <Row key={r.symbol} r={r} med={rmed[a] ?? data.peer_median} />),
              rmed[a] && <MedRow key={`m${a}`} label={`${a} median`} med={rmed[a]} />,
            ];
          })}
          <MedRow label="Global peer median" med={data.peer_median} strong />
        </tbody>
      </table></div>
      <div className="text-[10px] text-text-tertiary mt-2">Green = cheaper (multiples) or stronger (margins, growth) than that region’s median. n/m = not meaningful (losses, negative book, or an extreme value). {data.multiples_note} {data.source}</div>
    </Panel>
    {subj && Object.keys(imp).length > 0 && <Panel title={`${symbol} at its peers’ multiples — implied share price (${data.price_currency ?? ''})`}>
      <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-2xs font-mono">
        <thead><tr className="text-text-tertiary"><th className="text-left font-normal py-1">Multiple</th><th className="text-right font-normal">{symbol} today</th>
          {['global', ...regions].map((a) => <th key={a} className="text-right font-normal px-1.5">{a === 'global' ? 'Global median' : a}</th>)}</tr></thead>
        <tbody>{impKeys.filter(([k]) => imp[k]).map(([k, l]) => (
          <tr key={k} className="border-t border-border-subtle"><td className="py-1 font-sans text-text-secondary">{l}</td><td className="text-right">{fixedDp(subj[k], 1) ?? '—'}×</td>
            {['global', ...regions].map((a) => { const v = imp[k][a];
              return <td key={a} className="text-right px-1.5 text-text-primary">{v != null && v > 0 ? v.toLocaleString(undefined, { maximumFractionDigits: v < 100 ? 2 : 0 }) : '—'}</td>; })}</tr>))}</tbody>
      </table></div>
      <div className="text-[10px] text-text-tertiary mt-1">Price × (peer median multiple ÷ {symbol}’s multiple). EV/EBITDA keeps {symbol}’s own net debt. A quick relative-value cross-check for the DCF — regions differ in growth, rates and accounting, so the home region is usually the fairest yardstick.</div>
    </Panel>}
    <ValuationMap rows={data.rows} onOpen={onOpen} />
    </div>
  );
}

/** Peers on a valuation map: a multiple against what usually justifies it (margin, ROE, growth),
 *  with a least-squares line — a point well below the line is cheap for its quality. */
function ValuationMap({ rows, onOpen }: { rows: PeerRow[]; onOpen: (s: string) => void }) {
  const Y: [PeerMultiple, string][] = [['ev_ebitda', 'EV/EBITDA'], ['pe', 'P/E'], ['forward_pe', 'Fwd P/E'], ['price_to_sales', 'P/S'], ['price_to_book', 'P/B']];
  const X: [PeerQuality, string][] = [['operating_margin', 'Operating margin'], ['roe', 'ROE'], ['revenue_growth', 'Revenue growth'], ['gross_margin', 'Gross margin']];
  const [yk, setYk] = useState<PeerMultiple>('ev_ebitda');
  const [xk, setXk] = useState<PeerQuality>('operating_margin');
  const t = useChartTheme();
  const openRef = useRef(onOpen);
  openRef.current = onOpen;
  const label = (k: string, L: [string, string][]) => L.find(([x]) => x === k)?.[1] ?? k;
  const fit = useMemo(() => {
    const pts = rows.filter((r): r is MapPoint => r[xk] != null && r[yk] != null && r[yk] > 0 && r[yk] < 200 && Math.abs(r[xk]) < 3);
    // outliers (above 3× the median multiple, e.g. Tesla) are pinned to the top edge and left out of the fit
    const sortedY = pts.map((p) => p[yk]).sort((a, b) => a - b);
    const medY = sortedY[Math.floor(sortedY.length / 2)];
    const isOut = (p: MapPoint) => p[yk] > 3 * medY;
    const inl = pts.filter((p) => !isOut(p));
    const xs = pts.map((p) => p[xk]);
    const x0 = Math.min(...xs, 0), x1 = Math.max(...xs), y1 = Math.max(...inl.map((p) => p[yk])) * 1.15;
    // least squares on the peers (subject excluded so it is judged against them)
    const peers = inl.filter((p) => !p.subject);
    const n = peers.length, mx = peers.reduce((a, p) => a + p[xk], 0) / n, my = peers.reduce((a, p) => a + p[yk], 0) / n;
    const sxx = peers.reduce((a, p) => a + (p[xk] - mx) ** 2, 0);
    const b = sxx > 0 ? peers.reduce((a, p) => a + (p[xk] - mx) * (p[yk] - my), 0) / sxx : 0, a0 = my - b * mx;
    const subj = pts.find((p) => p.subject);
    return { pts, isOut, x0, x1, y1, n, b, a0, subj, fair: subj ? a0 + b * subj[xk] : null };
  }, [rows, xk, yk]);
  const option = useMemo(() => {
    const { pts, isOut, x0, x1, y1, b, a0 } = fit;
    const ax = axisStyle(t);
    const accent = color('rgb(var(--c-bloomberg))', t.accent), blue = color('rgb(var(--c-blue))', t.series[0]);
    const pt = (p: MapPoint) => ({ value: [p[xk], isOut(p) ? y1 : p[yk]], name: p.symbol, p,
      symbolSize: p.subject ? 13 : 8, itemStyle: p.subject ? { color: accent, borderColor: t.surface1, borderWidth: 2 } : { color: alpha(blue, 0.75), borderColor: t.surface1, borderWidth: 1 },
      label: { show: true, position: 'right', fontSize: 9, color: p.subject ? accent : t.text, formatter: `${String(p.symbol).split('.')[0]}${isOut(p) ? ` ↑${fixedDp(p[yk], 0)}` : ''}` } });
    return {
      legend: { show: false }, toolbox: { show: false },
      grid: { left: 8, right: 30, top: 24, bottom: 8, containLabel: true },
      tooltip: { trigger: 'item', formatter: (q: { data?: { p?: MapPoint } }) => q.data?.p ? `<b>${q.data.p.name}</b><br/>${label(yk, Y)} ${fixedDp(q.data.p[yk], 1)}<br/>${label(xk, X)} ${fixedDp((q.data.p[xk] * 100), 1)}%${q.data.p.subject ? '' : '<br/><span style="opacity:.6">click to open</span>'}` : '' },
      xAxis: { type: 'value', min: x0, max: x1, name: `${label(xk, X)} →`, nameLocation: 'end', nameGap: 4, ...ax, nameTextStyle: { ...ax.nameTextStyle, verticalAlign: 'top', padding: [14, 0, 0, 0], align: 'right' }, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => `${fixedDp((v * 100), 0)}%` } },
      yAxis: { type: 'value', min: 0, max: Math.ceil(y1), name: `↑ ${label(yk, Y)}`, nameLocation: 'end', ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono } },
      series: [
        { type: 'line', data: [[x0, a0 + b * x0], [x1, a0 + b * x1]], showSymbol: false, silent: true, lineStyle: { color: accent, type: [5, 4], width: 1.2 }, z: 1 },
        { type: 'scatter', data: pts.map(pt), z: 3, cursor: 'pointer', labelLayout: { hideOverlap: true }, emphasis: { scale: 1.4 } },
      ],
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fit, t]);
  if (fit.pts.length < 3) return null;
  const { subj, fair, n } = fit;
  const sel = 'bg-surface-1 border border-border px-1.5 py-0.5 text-[11px] text-text-primary';
  return (
    <Panel title="Valuation map" right={<span className="flex gap-1 items-center text-[10px] text-text-tertiary">
      <select value={yk} onChange={(e) => setYk(e.target.value as PeerMultiple)} className={sel}>{Y.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select> vs
      <select value={xk} onChange={(e) => setXk(e.target.value as PeerQuality)} className={sel}>{X.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></span>}>
      <EChart option={option} height={320} ariaLabel="Peer valuation scatter"
        onReady={(c) => c.on('click', (q) => { const p = (q.data as { p?: MapPoint } | undefined)?.p; if (p && !p.subject) openRef.current(p.symbol); })} />
      {subj && fair != null && fair > 0 && <div className="text-2xs text-text-secondary mt-1">
        At its {label(xk, X).toLowerCase()} of {fixedDp((subj[xk] * 100), 1)}%, the peer line implies {label(yk, Y)} ≈ <span className="font-mono text-text-primary">{fixedDp(fair, 1)}</span>;
        it trades at <span className="font-mono text-text-primary">{fixedDp(subj[yk], 1)}</span> — <span className={subj[yk] < fair ? 'text-green' : 'text-red'}>{Math.abs(subj[yk] / fair - 1) * 100 < 5 ? 'in line' : `${fixedDp((Math.abs(subj[yk] / fair - 1) * 100), 0)}% ${subj[yk] < fair ? 'below' : 'above'}`}</span> the line.</div>}
      <div className="text-[10px] text-text-tertiary mt-1">Dashed line = least-squares fit across the peers ({n}); outliers above 3× the median are pinned to the top and excluded. Below the line = cheaper than peers of similar quality. Negative or extreme multiples are left out.</div>
    </Panel>
  );
}

// ── HP ───────────────────────────────────────────────────────────────────────
export function HpView({ symbol }: { symbol: string }) {
  const [period, setPeriod] = useState('1y');
  const [interval, setInterval_] = useState('1d');
  const { data, error, loading } = useJSON<HpResponse>(`/api/v1/mkt/hp/${enc(symbol)}?period=${period}&interval=${interval}`);
  const csv = () => {
    if (!data) return;
    const lines = ['date,open,high,low,close,volume', ...data.rows.map((r) => [r.date, r.open, r.high, r.low, r.close, r.volume].join(','))];
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
    a.download = `${symbol}_${period}_${interval}.csv`;
    a.click();
  };
  return (
    <Panel title="Historical prices" right={<div className="flex items-center gap-2">
      <select value={period} onChange={(e) => setPeriod(e.target.value)} className="bg-surface-1 border border-border px-1.5 py-0.5 text-2xs text-text-primary">
        {['1mo', '3mo', '6mo', '1y', '2y', '5y', '10y', 'max'].map((p) => <option key={p}>{p}</option>)}</select>
      <select value={interval} onChange={(e) => setInterval_(e.target.value)} className="bg-surface-1 border border-border px-1.5 py-0.5 text-2xs text-text-primary">
        <option value="1d">Daily</option><option value="1wk">Weekly</option><option value="1mo">Monthly</option></select>
      <button onClick={csv} disabled={!data} className="inline-flex items-center gap-1 px-2 py-0.5 text-2xs border border-border hover:border-bloomberg disabled:opacity-40"><Download className="w-3 h-3" />CSV</button>
    </div>}>
      {loading && !data ? <Loading /> : error ? <ErrorBox msg={error} /> : data && (
        <>
          <div className="max-h-[32rem] overflow-y-auto"><table className="w-full text-2xs font-mono tabular-nums">
            <thead className="sticky top-0 bg-surface-1"><tr className="text-text-tertiary">{['Date', 'Open', 'High', 'Low', 'Close', 'Change', 'Volume'].map((h) => <th key={h} className={cn('font-normal py-1', h === 'Date' ? 'text-left' : 'text-right')}>{h}</th>)}</tr></thead>
            <tbody>{data.rows.map((r) => (
              <tr key={r.date} className="border-t border-border-subtle"><td className="text-text-secondary py-0.5">{r.date}</td>
                <td className="text-right">{fmtPrice(r.open)}</td><td className="text-right">{fmtPrice(r.high)}</td><td className="text-right">{fmtPrice(r.low)}</td>
                <td className="text-right text-text-primary">{fmtPrice(r.close)}</td><td className="text-right"><Chg v={r.change_pct} /></td><td className="text-right">{fmtBig(r.volume)}</td></tr>))}</tbody>
          </table></div>
          <div className="text-[10px] text-text-tertiary mt-2">{data.note} {data.currency}.</div>
        </>
      )}
    </Panel>
  );
}

// ── BETA ─────────────────────────────────────────────────────────────────────
export function BetaView({ symbol }: { symbol: string }) {
  // '' = the security's home index (Bloomberg's default); typed benchmarks apply on Enter
  const [bench, setBench] = useState('');
  const [typed, setTyped] = useState('');
  const [period, setPeriod] = useState('2y');
  const [freq, setFreq] = useState('W');
  const { data, error, loading } = useJSON<BetaResponse>(`/api/v1/mkt/beta/${enc(symbol)}?period=${period}&freq=${freq}${bench ? `&benchmark=${enc(bench)}` : ''}`);
  const pickB = (b: string) => { setBench(b); setTyped(b); };
  return (
    <div className="space-y-3">
      <div className="mkt-controls flex flex-wrap gap-2 items-center text-2xs text-text-tertiary">
        <label>Benchmark <input value={typed} placeholder={data?.benchmark ?? 'home index'} onChange={(e) => setTyped(e.target.value.toUpperCase())}
          onKeyDown={(e) => { if (e.key === 'Enter') setBench(typed.trim()); }} onBlur={() => setBench(typed.trim())}
          className="ml-1 w-24 bg-surface-1 border border-border px-2 py-1 font-mono text-xs text-text-primary" /></label>
        <span className="flex gap-1"><button onClick={() => pickB('')} className={cn('px-1.5 py-0.5 border', !bench ? 'border-bloomberg text-bloomberg' : 'border-border')}>Home index</button>
          {['^GSPC', '^NDX', '^STOXX50E', '^N225', 'ACWI'].map((b) => <button key={b} onClick={() => pickB(b)} className={cn('px-1.5 py-0.5 border', bench === b ? 'border-bloomberg text-bloomberg' : 'border-border')}>{b}</button>)}</span>
        <select value={period} onChange={(e) => setPeriod(e.target.value)} className="bg-surface-1 border border-border px-2 py-1 text-xs text-text-primary">{['1y', '2y', '3y', '5y', '10y'].map((p) => <option key={p}>{p}</option>)}</select>
        <select value={freq} onChange={(e) => setFreq(e.target.value)} className="bg-surface-1 border border-border px-2 py-1 text-xs text-text-primary"><option value="D">Daily</option><option value="W">Weekly</option><option value="M">Monthly</option></select>
      </div>
      {loading && !data ? <Loading /> : error ? <ErrorBox msg={error} /> : data && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
            <Stat label="Raw beta" value={n2(data.beta)} sub={`± ${n2(data.beta_se)} (1 s.e.)`} />
            <Stat label="Adjusted beta" value={n2(data.adjusted_beta)} sub="0.67 × raw + 0.33" />
            <Stat label="R²" value={n2(data.r2)} sub="share of moves explained" />
            <Stat label="Correlation" value={n2(data.correlation)} />
            <Stat label="Alpha / yr" value={fmtPct(data.alpha_annual, 1)} tone={data.alpha_annual > 0 ? 'up' : 'down'} sub={`${data.observations} observations`} />
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            <Panel title={`Returns: ${symbol} (up) vs ${data.benchmark} (across)`}><Scatter pts={data.scatter} beta={data.beta} alpha={data.alpha_annual / ({ D: 252, W: 52, M: 12 } as Record<string, number>)[freq]} /></Panel>
            <Panel title="Rolling beta">{data.rolling.length > 2 ? <div className="mkt-chart-surface"><LineChart rows={data.rolling} x="date" height={220} baseline={1}
              lines={[{ key: 'beta', label: 'Beta', color: CATEGORICAL[0] }]} fmt={(v) => fixedDp(v, 2)} /></div> : <div className="text-2xs text-text-tertiary">Not enough history.</div>}</Panel>
          </div>
          <div className="text-[10px] text-text-tertiary">{data.note}</div>
        </>
      )}
    </div>
  );
}

function Scatter({ pts, beta, alpha: a }: { pts: { x: number; y: number }[]; beta: number; alpha: number }) {
  const t = useChartTheme();
  const option = useMemo(() => {
    const m = Math.max(...pts.map((p) => Math.abs(p.x)), ...pts.map((p) => Math.abs(p.y)), 0.01) * 1.05;
    const ax = axisStyle(t);
    const pctf = (v: number) => `${fixedDp((v * 100), 1)}%`;
    const axis = (name: string) => ({ type: 'value', min: -m, max: m, name, nameLocation: 'middle', nameGap: 24, ...ax, axisLine: { onZero: true, lineStyle: { color: t.borderStrong } },
      axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => `${fixedDp((v * 100), 0)}%` } });
    const accent = color('rgb(var(--c-bloomberg))', t.accent);
    return {
      legend: { show: false }, toolbox: { show: false },
      grid: { left: 40, right: 52, top: 22, bottom: 34 },
      tooltip: { trigger: 'item', formatter: (q: { seriesIndex: number; value: number[] }) => (q.seriesIndex === 1 ? `market ${pctf(q.value[0])}<br/>stock ${pctf(q.value[1])}` : '') },
      xAxis: axis('market return'), yAxis: axis('stock return'),
      series: [
        { type: 'line', data: [[-m, a + beta * -m], [m, a + beta * m]], showSymbol: false, silent: true, lineStyle: { color: accent, width: 1.75 }, z: 3,
          endLabel: { show: true, formatter: `β ${fixedDp(beta, 2)}`, color: accent, fontSize: 10, fontFamily: t.mono } },
        { type: 'scatter', data: pts.map((p) => [p.x, p.y]), symbolSize: 4, large: pts.length > 2000, itemStyle: { color: alpha(color('rgb(var(--c-blue))', t.series[0]), 0.45) } },
      ],
    };
  }, [pts, beta, a, t]);
  return <EChart option={option} height={260} ariaLabel="Return scatter with regression line" />;
}

// ── DCF ──────────────────────────────────────────────────────────────────────
// FCFF at WACC (Damodaran / McKinsey). Every assumption is editable; blank = default.
const DCF_FIELDS: [string, string, 'pct' | 'num' | 'int', string][] = [
  ['growth', 'Revenue growth, years 1–3', 'pct', 'Then fades to terminal growth. Default: analyst consensus (this year, then next year).'],
  ['target_margin', 'Target operating margin', 'pct', 'EBIT margin reached by the last year. Default: today’s (normalised); industry margin for loss-makers; mid-cycle for cyclicals at a peak.'],
  ['years', 'Projection years', 'int', 'Years before the terminal value (3–30).'],
  ['terminal_growth', 'Terminal growth', 'pct', 'Long-run growth. Default: the risk-free rate (Damodaran) — never above it.'],
  ['sales_to_capital', 'Sales-to-capital', 'num', 'Revenue added per unit of reinvestment. Default: firm and industry averaged.'],
  ['ronic', 'Return on new capital (terminal)', 'pct', 'Return on growth investment after year N. = WACC means growth adds no value.'],
  ['beta', 'Beta', 'num', 'Default: bottom-up — industry unlevered beta relevered at the firm’s debt/equity.'],
  ['erp', 'Equity risk premium', 'pct', 'Default: Damodaran’s latest implied ERP + the home country’s risk premium.'],
  ['discount', 'Override discount rate', 'pct', 'Leave blank to use the computed WACC.'],
];

const FIN_FIELDS: [string, string, 'pct' | 'num' | 'int', string][] = [
  ['roe', 'ROE now', 'pct', 'Return on equity today. Default: TTM net income ÷ book equity.'],
  ['terminal_roe', 'Stable ROE', 'pct', 'ROE reached by the last year and kept. Default: half of today’s excess over the cost of equity persists.'],
  ['payout', 'Payout ratio now', 'pct', 'Share of earnings paid out; converges to the payout stable growth needs.'],
  ['years', 'Projection years', 'int', 'Years before stable growth (3–30).'],
  ['terminal_growth', 'Stable growth', 'pct', 'Default: the risk-free rate (capped 1 point below the cost of equity).'],
  ['beta', 'Beta', 'num', 'Default: the industry’s average equity beta (Damodaran).'],
  ['erp', 'Equity risk premium', 'pct', 'Default: Damodaran’s latest implied ERP + country risk premium.'],
  ['discount', 'Override cost of equity', 'pct', 'Leave blank to use risk-free + beta × ERP.'],
];

const DDM_FIELDS: [string, string, 'pct' | 'num' | 'int', string][] = [
  ['growth', 'Dividend growth, years 1–5', 'pct', 'Then fades to stable growth by year 10. Default: the lower of ROE × retention and 5-year dividend growth.'],
  ['terminal_growth', 'Stable dividend growth', 'pct', 'Default: the lowest of the risk-free rate, 2% real + inflation, and 3 points under the cost of equity.'],
  ['beta', 'Beta', 'num', 'Default: as in the DCF (bottom-up); drifts to 0.8–1.2 in stable growth.'],
  ['erp', 'Equity risk premium', 'pct', 'Default: Damodaran’s latest implied ERP + country risk premium.'],
  ['discount', 'Override cost of equity', 'pct', 'Leave blank to use risk-free + beta × ERP.'],
];
type ValModel = 'fcff' | 'excess_return' | 'ddm';
const MODEL_LABEL: Record<ValModel, string> = { fcff: 'Cash flow (DCF)', excess_return: 'Excess return (banks/insurers)', ddm: 'Dividend discount (DDM)' };

// allowed ranges (in the units typed: % for pct fields) — mirror the API's limits
const DCF_LIMITS: Record<string, [number, number]> = {
  growth: [-50, 200], target_margin: [-100, 90], years: [3, 30], terminal_growth: [-5, 15], sales_to_capital: [0.05, 20],
  ronic: [0.1, 200], beta: [-1, 5], erp: [0, 15], discount: [0.1, 39.9], roe: [-50, 100], terminal_roe: [0.1, 100], payout: [0, 100],
};

export function DcfView({ symbol }: { symbol: string }) {
  const [form, setForm] = useState<Record<string, string>>({});
  const [leases, setLeases] = useState(false);
  const [midYear, setMidYear] = useState(true);
  const [formErr, setFormErr] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const lab = useRef<{symbol: string; detail: unknown} | null>(null);
  const modelRef = useRef<ValModel>('fcff');
  const pinned = useRef(false);            // the user picked a model (otherwise the server recommends one)
  const [analystView, setAnalystView] = useState('base');
  const [targetMove, setTargetMove] = useState('5');
  const baseRecord = useRef<string | null>(null);
  const build = (view = analystView, inputs = form): string | null => {
    const p = new URLSearchParams();
    const bad: string[] = [];
    if (view !== 'base') { p.set('analyst_view', view); p.set('model', modelRef.current); }
    if (modelRef.current === 'fcff' && baseRecord.current) p.set('base_record', baseRecord.current);
    if (pinned.current) p.set('model', modelRef.current);
    for (const [k, label, kind] of (modelRef.current === 'excess_return' ? FIN_FIELDS : modelRef.current === 'ddm' ? DDM_FIELDS : DCF_FIELDS)) {
      const raw = inputs[k];
      if (raw === undefined || raw.trim() === '') continue;
      const n = Number(raw);
      const [lo, hi] = DCF_LIMITS[k];
      if (!Number.isFinite(n)) { bad.push(`${label}: not a number`); continue; }
      if (kind === 'int' && !Number.isInteger(n)) { bad.push(`${label}: whole number`); continue; }
      if (n < lo || n > hi) { bad.push(`${label}: ${lo}–${hi}${kind === 'pct' ? '%' : ''}`); continue; }
      p.set(k, String(kind === 'pct' ? n / 100 : n));
    }
    if (bad.length) { setFormErr(`Check: ${bad.join(' · ')}`); return null; }
    setFormErr(null);
    if (leases) p.set('include_leases', 'true');
    if (!midYear) p.set('mid_year', 'false');
    return `/api/v1/mkt/dcf/${enc(symbol)}${p.toString() ? `?${p}` : ''}`;
  };
  const [url, setUrlRaw] = useState(() => `/api/v1/mkt/dcf/${enc(symbol)}`);
  // Recalculate always refetches, even with unchanged inputs (e.g. after a failed request)
  const setUrl = (u: string) => setUrlRaw((prev) => (prev.split('&_=')[0].split('?_=')[0] === u ? `${u}${u.includes('?') ? '&' : '?'}_=${Date.now()}` : u));
  const { data: fresh, error, loading } = useJSON<DcfResponse>(url);
  // keep the last good model on screen when a recalculation fails, so the inputs can be fixed
  const lastGood = useRef<DcfResponse | null>(null);
  if (fresh) {
    lastGood.current = fresh;
    if (fresh.model === 'fcff' && !url.includes('base_record=') && !url.includes('analyst_view=')) {
      baseRecord.current = fresh.valuation._model_archive?.id ?? null;
    }
  }
  const data = fresh ?? lastGood.current;
  if (loading && !data) return <Loading label="Building the valuation model…" />;
  if (error && !data) return <ErrorBox msg={error} />;
  if (!data) return null;
  const isFin = data.model === 'excess_return';
  const isDdm = data.model === 'ddm';
  modelRef.current = data.model;
  const inp = data.inputs, val = data.valuation;
  const FIELDS = isFin ? FIN_FIELDS : isDdm ? DDM_FIELDS : DCF_FIELDS;
  const pick = (m: ValModel) => { setAnalystView('base'); pinned.current = true; modelRef.current = m; setForm({}); setFormErr(null); setUrl(`/api/v1/mkt/dcf/${enc(symbol)}?model=${m}`); };
  const available: ValModel[] = [inp.is_financial ? 'excess_return' : 'fcff', ...(data.ddm != null || isDdm ?['ddm' as ValModel] : [])];
  const legacyDcf = !("analyst_comparison" in data) && !data.fallback_reason;
  const targetSign = analystView === 'bearish' ? -1 : 1;
  const requestedMove = Number(targetMove);
  const targetPrice = val.price != null && requestedMove > 0 && requestedMove < 100
    ? val.price * (1 + targetSign * requestedMove / 100) : null;
  const grid = data.model === 'fcff' ? data.sensitivity : null;
  const targetCase = targetPrice == null || !grid ? undefined : grid.per_share_growth_margin.flatMap((row, m) =>
    row.map((perShare, g) => ({perShare, growth: grid.growth_rates[g], margin: grid.target_margins[m]}))
  ).filter(row => row.perShare != null && row.perShare > 0 && targetSign * (row.perShare - targetPrice) >= 0
    && row.growth >= -0.5 && row.growth <= 2 && row.margin >= -1 && row.margin <= 0.9
  ).sort((a, b) => Math.abs(a.perShare! - targetPrice) - Math.abs(b.perShare! - targetPrice))[0];
  const research = data.valuation_research ?? valuationResearch(data);
  const modelBar = (
    <div className="space-y-2">
      <div className="mkt-controls flex flex-wrap items-center gap-1 text-[11px]">
        <span className="text-text-tertiary mr-1">Model</span>
        {available.map((m) => (
          <button key={m} onClick={() => pick(m)} className={cn('px-2.5 py-1 border rounded-sm', data.model === m ? 'border-bloomberg text-bloomberg bg-bloomberg/10' : 'border-border text-text-secondary hover:text-text-primary')}>
            {MODEL_LABEL[m]}{data.recommended === m && <span className="ml-1 text-[10px] uppercase text-green">recommended</span>}</button>))}
        {<label className="ml-2 inline-flex items-center gap-2">Analyst view
          <select value={legacyDcf ? "base" : analystView} disabled={loading || legacyDcf} onChange={e => {
            const view = e.target.value;
            const next = build(view);
            if (next) { setAnalystView(view); setUrl(next); }
          }} className="bg-surface-1 border border-border px-2 py-1">
            <option value="base">Base case</option>
            <option value="bullish">Bullish</option>
            <option value="bearish">Bearish</option>
          </select>
        </label>}
        <button disabled={exporting || loading || !fresh} className="inline-flex items-center gap-1 px-3 py-1 text-xs border border-border disabled:opacity-50"
          onClick={async () => {
            setExporting(true); setExportError('');
            try {
              const ticker = inp.symbol || symbol;
              const snapshot = !isFin && !isDdm && lab.current?.symbol === ticker
                ? {...data, scenario_lab: lab.current.detail} : data;
              await download(`/api/v1/mkt/dcf/${enc(ticker)}/xlsx`, {...snapshot, valuation_research: research}, `DCF_${ticker.replace(/[^a-z0-9._-]/gi, '_')}.xlsx`);
            } catch (e) { setExportError(e instanceof Error ? e.message : 'Workbook download failed'); }
            finally { setExporting(false); }
          }}><Download className="w-3.5 h-3.5" />{exporting ? 'Exporting…' : 'Export DCF to Excel'}</button>
        {exportError && <span role="alert" className="text-red">{exportError}</span>}
        {!data.ddm && !isDdm && <span className="text-text-tertiary ml-2">No dividend, so no DDM.</span>}
      </div>
      {legacyDcf && <p role="status" className="text-xs text-amber">This API is serving an older DCF model. Restart the local API to enable analyst views.</p>}
      {!legacyDcf && analystView !== 'base'  && <p className="text-xs text-text-secondary">
        {inp.analyst_view_note ?? (analystView === 'bullish' ? 'Bullish defaults add 5 percentage points to near-term revenue growth and 2 to target operating margin.' : 'Bearish defaults subtract 5 percentage points from near-term revenue growth and 3 from target operating margin.')} Manual inputs take precedence.
      </p>}
      {!legacyDcf && data.model === 'fcff' && analystView !== 'base' && fresh && !error && <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
        <label>Target {targetSign > 0 ? 'upside' : 'downside'} vs market (%) <input aria-label="Target move versus market in percent" type="number" min="0.1" max="99.9" step="0.1" value={targetMove}
          onChange={e => setTargetMove(e.target.value)} className="w-16 rounded border border-border bg-surface-1 px-2 py-1" /></label>
        {targetPrice != null && <span>Target {fmtPrice(targetPrice)} {inp.price_currency}</span>}
        {targetCase ? <button disabled={loading} className="rounded border border-border px-2 py-1 text-text-primary" onClick={() => {
          const nextForm = {...form, growth: String(Number(fixedDp(100 * targetCase.growth, 6))), target_margin: String(Number(fixedDp(100 * targetCase.margin, 6)))};
          const next = build(analystView, nextForm);
          if (next) { setForm(nextForm); setUrl(next); }
        }}>Apply tested case · {fmtPct(targetCase.growth, 1)} growth / {fmtPct(targetCase.margin, 1)} margin</button>
        : <span>{targetPrice == null ? 'Enter a target between 0% and 100%.' : 'No tested growth and margin combination reaches this target.'}</span>}
      </div>}
      {(isFin || isDdm) && data.analyst_comparison?.base != null && <p className="text-xs text-text-secondary">
        Base {fmtPrice(data.analyst_comparison.base)} · selected {fmtPrice(val.per_share)} {inp.price_currency}
      </p>}
      {data.fallback_reason && <div className="px-3 py-2 border border-blue/50 bg-blue/5 text-2xs text-text-secondary">{data.fallback_reason}</div>}
      <ValuationSummary symbol={symbol} data={data} />
      <Panel title={research.method}>
        <div className="flex flex-wrap gap-4">{research.measures.map(m =>
          <Stat key={m.label} label={m.label} value={m.value == null ? 'Unavailable' : m.value.toLocaleString(undefined, {maximumFractionDigits: 2})} sub={m.unit} />
        )}</div>
        <p className="mt-2 text-xs text-text-secondary">{research.basis}</p>
        <p className="text-xs text-text-tertiary">{research.source}</p>
      </Panel>
      {data.outlook && <PriceOutlook o={data.outlook} ccy={inp.price_currency ?? inp.currency ?? ''} />}
    </div>);

  const ccy = inp.currency ?? '';                   // reporting currency (projection, bridge)
  const pccy = inp.price_currency ?? ccy;            // trading currency (value per share)
  const def: Record<string, number | null | undefined> = val.model === 'excess_return'
    ? { years: val.assumptions.years, roe: val.assumptions.roe_now, terminal_roe: val.assumptions.roe_terminal, payout: val.assumptions.payout_now, terminal_growth: val.assumptions.terminal_growth, beta: val.assumptions.beta, erp: val.assumptions.erp, discount: null }
    : val.model === 'ddm' ? { growth: val.assumptions.growth, terminal_growth: val.assumptions.terminal_growth, beta: val.assumptions.beta, erp: val.assumptions.erp, discount: null }
    : { growth: val.assumptions.growth, target_margin: val.assumptions.target_margin, years: val.assumptions.years, terminal_growth: val.assumptions.terminal_growth,
        sales_to_capital: val.assumptions.sales_to_capital, ronic: val.assumptions.ronic, beta: val.wacc?.beta, erp: val.wacc?.erp, discount: null };
  const shown = (k: string, kind: string) => def[k] == null ? 'computed' : kind === 'pct' ? fixedDp((def[k]! * 100), 2) : kind === 'int' ? String(def[k]) : fixedDp(def[k]!, 2);
  const pctS = (x: number | null | undefined, d = 1) => (x == null ? '—' : `${fixedDp((x * 100), d)}%`);
  const formPanel = (
    <>
      {(formErr || error) && <div className="px-3 py-2 border border-red/60 bg-red/5 text-xs text-red">{formErr ?? `Couldn’t recalculate — ${(error ?? "").replace(/\.$/, "")}. Showing the last valid result.`}</div>}
      <Panel title="Assumptions — blank uses the default shown" right={loading ? <span className="text-[10px] text-text-tertiary">Recalculating…</span> : undefined}>
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">
          {FIELDS.map(([k, label, kind, hint]) => (
            <label key={k} className="text-[10px] uppercase tracking-wider text-text-tertiary" title={hint}>{label}
              <div className="flex items-center mt-0.5">
                <input type="number" step="any" min={DCF_LIMITS[k][0]} max={DCF_LIMITS[k][1]} placeholder={shown(k, kind)} value={form[k] ?? ''}
                  onChange={(e) => setForm({ ...form, [k]: e.target.value })} onKeyDown={(e) => { if (e.key === 'Enter') { const u = build(); if (u) setUrl(u); } }}
                  className="w-full bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary" />
                <span className="ml-1 text-text-tertiary normal-case w-3">{kind === 'pct' ? '%' : ''}</span></div>
              <span className="normal-case tracking-normal text-[10px] text-text-tertiary leading-tight block mt-0.5">{hint}</span>
            </label>))}
        </div>
        <div className="mkt-controls flex flex-wrap items-center gap-4 mt-3 text-2xs text-text-secondary">
          {!isFin && !isDdm && <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={leases} onChange={(e) => setLeases(e.target.checked)} />Treat operating leases as debt</label>}
          {!isFin && !isDdm && <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={midYear} onChange={(e) => setMidYear(e.target.checked)} />Mid-year discounting</label>}
          <button onClick={() => { const u = build(); if (u) setUrl(u); }} className="px-4 py-1.5 text-xs bg-bloomberg text-text-inverse">Recalculate</button>
          <button onClick={() => { setAnalystView('base'); setForm({}); setLeases(false); setMidYear(true); setFormErr(null); pinned.current = false; setUrl(`/api/v1/mkt/dcf/${enc(symbol)}`); }} className="text-text-tertiary hover:text-text-primary">Reset to defaults</button>
        </div>
      </Panel>
    </>
  );
  if (isFin) return <div className="space-y-3">{modelBar}<FinancialValuation data={data} formPanel={formPanel} pctS={pctS} /></div>;
  if (isDdm) return <div className="space-y-3">{modelBar}<DdmValuation data={data} formPanel={formPanel} pctS={pctS} /></div>;
  const v = data.valuation, a = v.assumptions, w = v.wacc, sens = data.sensitivity;
  return (
    <div className="space-y-3">
      {modelBar}
      {data.street && <StreetView street={data.street} ccy={pccy} />}
      {data.analyst_comparison?.impact && <p className="text-xs text-text-secondary">
        {v.per_share != null && v.price != null && v.upside != null && v.upside < 0 &&
          `The selected case is ${fmtPrice(v.price - v.per_share)} ${pccy} per share below the quote. `}
        Largest change from base: {Math.abs(data.analyst_comparison.impact.growth) === Math.abs(data.analyst_comparison.impact.margin)
          ? 'equal contributions' : Math.abs(data.analyst_comparison.impact.growth) > Math.abs(data.analyst_comparison.impact.margin) ? 'revenue growth' : 'target margin'}.
        Per share ({pccy}), applying growth first: growth {fmtPrice(data.analyst_comparison.impact.growth)}
        {data.analyst_comparison.growth_override && ' (manual override)'} · margin {fmtPrice(data.analyst_comparison.impact.margin)}
        {data.analyst_comparison.margin_override && ' (manual override)'}.
        {data.market_implied_growth == null && ' The solver could not bracket a market-implied growth rate.'}
      </p>}
      {data?.market_context&&<DevelopedMarketContext data={data.market_context}/>}
      {data.analyst_scenarios&&<AnalystScenarios data={data.analyst_scenarios}/>}
      {data.expectations && <ExpectationsPanel data={data.expectations} />}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        <Stat label="Intrinsic value / share" value={v.per_share != null ? fmtPrice(v.per_share) : '—'} sub={v.equity_negative ? 'Equity floored at zero after the bridge' : data.analyst_comparison?.base != null ? `Base ${fmtPrice(data.analyst_comparison.base)} ${pccy}` : pccy} />
        <Stat label="Upside vs market price" value={v.upside != null ? fmtPct(v.upside, 1) : '—'} tone={v.upside != null ? (v.upside > 0 ? 'up' : 'down') : null} sub={v.price ? `price ${fmtPrice(v.price)}` : 'no exchange rate'} />
        <Stat label="Growth the price implies" value={data.market_implied_growth != null ? pctS(data.market_implied_growth)
          : data.market_implied_growth_bound === 'below' ? '< −60%' : data.market_implied_growth_bound === 'above' ? '> +150%' : '—'}
          sub={`constant years 1–3 growth, other assumptions fixed (model Y1 ${pctS(a.growth_y1)}, then ${pctS(a.growth)})`} />
        <Stat label="WACC" value={`${pctS(w.wacc, 2)} → ${pctS(a.discount_terminal, 2)}`}
          sub={data.market_implied_discount != null
            ? <span title="The single discount rate at which this model's value equals today's price — the return the market is demanding on these cash flows">
                price implies <span className={cn('font-mono', data.market_implied_discount > w.wacc + 0.02 ? 'text-amber' : 'text-text-secondary')}>{pctS(data.market_implied_discount, 1)}</span></span>
            : `today → stable growth (β ${n2(w.beta)} → ${a.beta_terminal != null ? n2(a.beta_terminal) : '—'})`} />
        <Stat label="Terminal value share" value={v.terminal_share != null && v.terminal_share > 1 ? '> 100%' : pctS(v.terminal_share, 0)}
          sub={v.terminal_share != null && v.terminal_share > 1 ? 'next 10 years’ cash flows are negative' : `exit ≈ ${v.implied_ev_ebit_exit ? fixedDp(v.implied_ev_ebit_exit, 1) : '—'}× EBIT`} />
      </div>
      {v.checks.length > 0 && (
        <div className="px-3 py-2 border border-amber/50 bg-amber/5 space-y-1">{v.checks.map((c: string) => <div key={c} className="text-2xs text-amber">• {c}</div>)}</div>
      )}
      {formPanel}
      <div className="grid grid-cols-1 xl:grid-cols-[1.5fr_1fr] gap-3">
        <Panel title={`Projection (${ccy}, millions) — free cash flow to the firm`}>
          <div className="overflow-x-auto"><table className="w-full text-2xs font-mono tabular-nums">
            <thead><tr className="text-text-tertiary">{['Year', 'Growth', 'Revenue', 'EBIT margin', 'NOPAT', 'Reinvestment', 'FCFF', 'WACC', 'PV'].map((h) => <th key={h} className="text-right font-normal px-1.5 first:text-left">{h}</th>)}</tr></thead>
            <tbody>
              <tr className="border-t border-border-subtle text-text-tertiary"><td className="py-0.5">Now</td><td /><td className="text-right px-1.5">{(inp.revenue / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td><td className="text-right px-1.5">{pctS(a.margin_now)}</td><td colSpan={5} /></tr>
              {v.projection.map((r) => (
                <tr key={r.year} className="border-t border-border-subtle">
                  <td className="py-0.5">{r.year}</td><td className="text-right px-1.5">{pctS(r.growth)}</td>
                  <td className="text-right px-1.5">{(r.revenue / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td><td className="text-right px-1.5">{pctS(r.margin)}</td>
                  <td className="text-right px-1.5">{(r.nopat / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                  <td className="text-right px-1.5 text-text-secondary">{(-r.reinvestment / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                  <td className={cn('text-right px-1.5', r.fcff < 0 && 'text-red')}>{(r.fcff / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                  <td className="text-right px-1.5 text-text-tertiary">{pctS(r.discount_rate, 1)}</td>
                  <td className="text-right px-1.5 text-text-primary">{(r.pv / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td></tr>))}
              <tr className="border-t-2 border-border"><td colSpan={7} className="py-1 text-text-secondary font-sans">Terminal value (reinvests {pctS(v.terminal_reinvestment_rate, 0)} of NOPAT to grow {pctS(a.terminal_growth)} at {pctS(a.ronic)} return)</td>
                <td className="text-right px-1.5">{(v.terminal_value / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                <td className="text-right px-1.5 text-text-primary">{(v.pv_terminal / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td></tr>
            </tbody>
          </table></div>
        </Panel>
        <Panel title="From enterprise value to value per share">
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>
            {[['PV of explicit cash flows', v.pv_explicit], ['PV of terminal value', v.pv_terminal], ['= Enterprise value', v.enterprise_value],
              ['− Debt' + (a.include_leases ? ' (incl. leases)' : '') + (inp.captive_finance_receivables ? ' (industrial only)' : ''), (inp.debt ?? 0) + (a.include_leases ? inp.leases ?? 0 : 0)], ['+ Cash & short-term investments', inp.cash ?? 0],
              ['+ Stakes in other companies', inp.investments ?? 0],
              ['− Minority interest', inp.minority_interest ?? 0], ['= Equity value', v.equity_value]].map(([k, x]) => (
              <tr key={k as string} className={cn('border-t border-border-subtle', String(k).startsWith('=') && 'font-semibold text-text-primary')}>
                <td className="py-1 text-text-secondary">{k}</td><td className="text-right font-mono">{fmtBig(x as number)}</td></tr>))}
            <tr className="border-t-2 border-border font-semibold"><td className="py-1">÷ {fmtBig(inp.shares)} shares</td><td className="text-right font-mono text-bloomberg">{fmtPrice(v.per_share_reporting_ccy)} {ccy}</td></tr>
            {pccy !== ccy && v.per_share != null && <tr><td className="py-1 text-text-secondary">= per traded share, in {pccy}</td><td className="text-right font-mono text-bloomberg">{fmtPrice(v.per_share)} {pccy}</td></tr>}
          </tbody></table></div>
          {inp.captive_finance_receivables ? <div className="mt-2 text-[10px] text-text-tertiary">Captive finance arm carved out: {fmtBig(inp.captive_finance_receivables)} of loan book offsets its own debt (total debt {fmtBig(inp.debt_total)}).</div> : null}
          <div className="mt-3 text-[10px] text-text-tertiary space-y-0.5">
            <div>WACC = {pctS(w.weight_equity, 0)} × {pctS(w.cost_of_equity, 2)} (rf {pctS(w.risk_free, 2)} + β {n2(w.beta)} × ERP {pctS(w.erp, 1)}) + {pctS(w.weight_debt, 0)} × {pctS(w.cost_of_debt_after_tax, 2)}</div>
            <div>Risk-free: {inp.risk_free_source}.</div>
            <div>ERP: {inp.erp_source}{!inp.erp_is_total_override && inp.country_risk_premium ? ` + ${pctS(inp.country_risk_premium, 2)} country risk (${inp.country}${inp.country_rating ? `, ${inp.country_rating}` : ''})` : ''}.</div>
            <div>Beta: {inp.beta_source}. Regression beta for comparison: {n2(inp.beta_regression)}.</div>
            <div>Stable growth: β moves to {a.beta_terminal != null ? n2(a.beta_terminal) : '—'} (bounded 0.8–1.2), so WACC goes {pctS(w.wacc, 2)} → {pctS(a.discount_terminal, 2)} over the fade years.</div>
            {inp.sales_to_capital_source && <div>Sales-to-capital: {inp.sales_to_capital_source}.</div>}
            {inp.target_margin_source && <div>Margin: {inp.target_margin_source}.</div>}
            <div>Tax {pctS(a.tax_now, 0)} today → {pctS(a.tax_terminal, 0)} marginal. Today’s ROIC {pctS(a.roic_now, 0)}. Growth default: {inp.growth_source}.</div>
            <div>Financials: {inp.source}{inp.as_of ? ` to ${inp.as_of}` : ''}. Debt: {inp.debt_source}.</div>
          </div>
        </Panel>
      </div>
      <DcfScenarioLab key={inp.symbol} inp={inp} v={v} w={w} onCalculated={detail => { lab.current = detail ? {symbol: inp.symbol || symbol, detail} : null; }} />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <SensGrid title={`Value per share — WACC (rows) × terminal growth (columns)${sens.discount_basis ? `; ${sens.discount_basis}` : ''}`} rows={sens.discount_rates} cols={sens.terminal_growth} grid={sens.per_share} price={v.price} />
        <SensGrid title="Value per share — target margin (rows) × years 1–3 growth (columns)" rows={sens.target_margins} cols={sens.growth_rates} grid={sens.per_share_growth_margin} price={v.price} />
      </div>
      <div className="text-[10px] text-text-tertiary">{data.method} Green cells are above today’s price. A DCF is a structured way to state assumptions — the reverse DCF (growth the price implies) is often the more useful number.</div>
    </div>
  );
}

function FinancialValuation({ data, formPanel, pctS }: { data: ExcessReturnDcfResponse; formPanel: React.ReactNode; pctS: (x: number | null | undefined, d?: number) => string }) {
  const inp = data.inputs, v = data.valuation, a = v.assumptions, sens = data.sensitivity;
  const ccy = inp.currency ?? '', pccy = inp.price_currency ?? ccy;
  const m = (x: number) => (x / 1e6).toLocaleString(undefined, { maximumFractionDigits: 0 });
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        <Stat label="Intrinsic value / share" value={v.per_share != null ? fmtPrice(v.per_share) : '—'} sub={pccy} />
        <Stat label="vs price" value={v.upside != null ? fmtPct(v.upside, 1) : '—'} tone={v.upside != null ? (v.upside > 0 ? 'up' : 'down') : null} sub={v.price ? `price ${fmtPrice(v.price)}` : '—'} />
        <Stat label="ROE the price implies" value={data.market_implied_roe != null ? pctS(data.market_implied_roe) : '—'} sub={`sustained (model: ${pctS(a.roe_now)} → ${pctS(a.roe_terminal)})`} />
        <Stat label="Cost of equity" value={pctS(a.cost_of_equity, 2)} sub={`rf ${pctS(a.risk_free, 2)} + β ${fixedDp(a.beta, 2)} × ${pctS(a.erp, 1)}`} />
        <Stat label="Justified price / book" value={v.price_to_book_implied != null ? `${fixedDp(v.price_to_book_implied, 2)}×` : '—'} sub="value ÷ book equity" />
      </div>
      {v.checks.length > 0 && (
        <div className="px-3 py-2 border border-amber/50 bg-amber/5 space-y-1">{v.checks.map((c: string) => <div key={c} className="text-2xs text-amber">• {c}</div>)}</div>
      )}
      {formPanel}
      <div className="grid grid-cols-1 xl:grid-cols-[1.5fr_1fr] gap-3">
        <Panel title={`Projection (${ccy}, millions) — excess returns`}>
          <div className="overflow-x-auto"><table className="w-full text-2xs font-mono tabular-nums">
            <thead><tr className="text-text-tertiary">{['Year', 'ROE', 'Book value', 'Net income', 'Payout', 'Excess return', 'PV'].map((h) => <th key={h} className="text-right font-normal px-1.5 first:text-left">{h}</th>)}</tr></thead>
            <tbody>{v.projection.map((r) => (
              <tr key={r.year} className="border-t border-border-subtle">
                <td className="py-0.5">{r.year}</td><td className="text-right px-1.5">{pctS(r.roe)}</td><td className="text-right px-1.5">{m(r.book_value_start)}</td>
                <td className="text-right px-1.5">{m(r.net_income)}</td><td className="text-right px-1.5">{pctS(r.payout, 0)}</td>
                <td className={cn('text-right px-1.5', r.excess_return < 0 && 'text-red')}>{m(r.excess_return)}</td><td className="text-right px-1.5 text-text-primary">{m(r.pv)}</td></tr>))}
              <tr className="border-t-2 border-border"><td colSpan={5} className="py-1 text-text-secondary font-sans">Stable growth: {pctS(a.terminal_growth)} a year at ROE {pctS(a.roe_terminal)}, payout {pctS(a.payout_terminal, 0)}</td>
                <td className="text-right px-1.5">{m(v.terminal_value)}</td><td className="text-right px-1.5 text-text-primary">{m(v.pv_terminal)}</td></tr>
            </tbody></table></div>
        </Panel>
        <Panel title="From book value to value per share">
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>
            {[['Book equity today', v.book_value], ['+ PV of excess returns', v.pv_excess], ['+ PV of stable-growth excess returns', v.pv_terminal], ['= Equity value', v.equity_value]].map(([k, x]) => (
              <tr key={k as string} className={cn('border-t border-border-subtle', String(k).startsWith('=') && 'font-semibold text-text-primary')}>
                <td className="py-1 text-text-secondary">{k}</td><td className="text-right font-mono">{fmtBig(x as number)}</td></tr>))}
            <tr className="border-t-2 border-border font-semibold"><td className="py-1">÷ {fmtBig(inp.shares)} shares</td><td className="text-right font-mono text-bloomberg">{fmtPrice(v.per_share_reporting_ccy)} {ccy}</td></tr>
            {pccy !== ccy && v.per_share != null && <tr><td className="py-1 text-text-secondary">= per traded share, in {pccy}</td><td className="text-right font-mono text-bloomberg">{fmtPrice(v.per_share)} {pccy}</td></tr>}
          </tbody></table></div>
          <div className="mt-3 text-[10px] text-text-tertiary space-y-0.5">
            <div>Risk-free: {inp.risk_free_source}.</div>
            <div>ERP: {inp.erp_source}{!inp.erp_is_total_override && inp.country_risk_premium ? ` + ${pctS(inp.country_risk_premium, 2)} country risk` : ''}. Beta: {inp.beta_source}.</div>
            <div>Financials: {inp.source}. Book equity and net income from the latest filings (Yahoo).</div>
          </div>
        </Panel>
      </div>
      <SensGrid title="Value per share — cost of equity (rows) × stable ROE (columns)" rows={sens.costs_of_equity} cols={sens.terminal_roes} grid={sens.per_share} price={v.price} />
      <div className="text-[10px] text-text-tertiary">{data.method}</div>
    </div>
  );
}

/** Expected price over the next 1–24 months: the price earns its cost of equity (net of dividends)
 *  while closing the gap to the model value with a chosen half-life; lognormal bands from realised vol.
 *  Recomputed here from the server's inputs so the half-life can be changed instantly. */
export function PriceOutlook({ o, ccy, value, halfLife, title }: { o: PriceOutlookData; ccy: string; value?: number | null; halfLife?: number; title?: string }) {
  const [hlState, setHl] = useState<number>(o.half_life_years ?? 3);
  const hl = halfLife ?? hlState;
  const [useModel, setUseModel] = useState(true);
  const P0 = o.price, V = value !== undefined ? value : o.value, sig = o.volatility, drift = o.drift;
  const gap = useModel && V && V > 0 ? Math.log(V / P0) : 0;
  const lam = Math.log(2) / hl;
  const at = (t: number) => {
    const m = Math.log(P0) + drift * t + (1 - Math.exp(-lam * t)) * gap, sd = sig * Math.sqrt(t), med = Math.exp(m);
    const z = sd > 0 ? (m - Math.log(P0)) / sd : 0;
    const cdf = (x: number) => 0.5 * (1 + erf(x / Math.SQRT2));
    return { median: med, p10: med * Math.exp(-1.2816 * sd), p90: med * Math.exp(1.2816 * sd), p25: med * Math.exp(-0.6745 * sd), p75: med * Math.exp(0.6745 * sd), up: sd > 0 ? cdf(z) : null };
  };
  const rows = o.path.map((r, k) => { const x = at(k / 12); return { date: r.date, median: x.median, p10: x.p10, p90: x.p90, p25: x.p25, p75: x.p75 }; });
  const refs = [{ value: P0, label: `price ${fmtPrice(P0)}`, color: 'rgb(var(--c-text-tertiary))' },
    ...(V && V > 0 ? [{ value: V, label: `model ${fmtPrice(V)}`, color: 'rgb(var(--c-bloomberg))' }] : []),
    ...(o.analyst_target ? [{ value: o.analyst_target, label: `analysts ${fmtPrice(o.analyst_target)}`, color: 'rgb(var(--c-amber))' }] : [])];
  const pc = (x: number | null) => (x == null ? '—' : `${fixedDp((x * 100), 0)}%`);
  return (
    <Panel title={title ?? `Price outlook — next 24 months (${ccy})`} right={<div className="flex items-center gap-1 text-[11px]">
      {halfLife == null && <span className="text-text-tertiary">gap closes</span>}
      {halfLife == null && [[1, 'fast (1y)'], [3, 'typical (3y)'], [6, 'slow (6y)']].map(([h, l]) => (
        <button key={h} onClick={() => setHl(h as number)} className={cn('px-2 py-0.5 border rounded-sm', hl === h ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{l}</button>))}
      <label className="ml-2 inline-flex items-center gap-1 text-text-secondary"><input type="checkbox" checked={useModel} onChange={(e) => setUseModel(e.target.checked)} />use model value</label></div>}>
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] gap-3">
        <div className="mkt-chart-surface"><LineChart rows={rows} x="date" height={230} controls={false} fmt={(v) => fmtPrice(v)} refs={refs}
          lines={[{ key: 'p90', label: '90th pct', color: 'rgb(var(--c-green) / 0.55)' }, { key: 'p75', label: '75th', color: 'rgb(var(--c-green) / 0.3)' },
            { key: 'median', label: 'Median', color: 'rgb(var(--c-blue))' }, { key: 'p25', label: '25th', color: 'rgb(var(--c-red) / 0.3)' }, { key: 'p10', label: '10th pct', color: 'rgb(var(--c-red) / 0.55)' }]} /></div>
        <div>
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-2xs font-mono tabular-nums">
            <thead><tr className="text-text-tertiary"><th className="text-left font-normal">Horizon</th><th className="text-right font-normal">Median</th><th className="text-right font-normal">vs now</th>
              <th className="text-right font-normal">80% range</th><th className="text-right font-normal" title="Probability the price is above today's">P(up)</th></tr></thead>
            <tbody>{[1, 3, 6, 12, 18, 24].map((m) => { const x = at(m / 12); return (
              <tr key={m} className="border-t border-border-subtle"><td className="py-0.5 font-sans text-text-secondary">{m < 12 ? `${m} month${m > 1 ? 's' : ''}` : `${m / 12} year${m > 12 ? 's' : ''}`}</td>
                <td className="text-right text-text-primary">{fmtPrice(x.median)}</td><td className={cn('text-right', x.median >= P0 ? 'text-green' : 'text-red')}>{fmtPct(x.median / P0 - 1, 1)}</td>
                <td className="text-right text-text-secondary">{fmtPrice(x.p10)} – {fmtPrice(x.p90)}</td><td className="text-right">{pc(x.up)}</td></tr>); })}</tbody>
          </table></div>
          <div className="mt-2 text-[10px] text-text-tertiary space-y-0.5">
            <div>Drift {fixedDp((drift * 100), 1)}% a year (cost of equity {fixedDp((o.cost_of_equity * 100), 1)}% less {fixedDp((o.dividend_yield * 100), 1)}% dividend yield); volatility {fixedDp((sig * 100), 0)}% (1-year realised).</div>
            <div>The gap to {V ? fmtPrice(V) : 'the model value'} closes with a {hl}-year half-life ({Math.round((1 - Math.exp(-Math.log(2) / hl)) * 100)}% of it in the first year).</div>
            {o.analyst_target && <div>Analysts’ 12-month target {fmtPrice(o.analyst_target)} ({o.analyst_low ? `${fmtPrice(o.analyst_low)}–${fmtPrice(o.analyst_high)}, ` : ''}{o.analysts ?? '?'} analysts).</div>}
            <div>A model-based expectation, not a forecast of short-term moves — over 1–3 months volatility dominates.</div>
          </div>
        </div>
      </div>
    </Panel>
  );
}

function erf(x: number) {          // Abramowitz–Stegun 7.1.26
  const t = 1 / (1 + 0.3275911 * Math.abs(x));
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return x >= 0 ? y : -y;
}

/** Every way of valuing the stock side by side: the cash-flow (or excess-return) model, the dividend
 *  model, and the share price implied by peers' multiples in the home region. */
function ValuationSummary({ symbol, data }: { symbol: string; data: DcfResponse }) {
  const rv = useJSON<RvResponse>(`/api/v1/mkt/rv/${enc(symbol)}`);
  const v = data.valuation, price = v.price ?? data.inputs.price;
  const primary = data.model === 'ddm' ? null : v;
  const ddm = data.model === 'ddm' ? data.valuation : data.ddm;
  const home = rv.data?.home_region;
  const imp = rv.data?.implied_price ?? {};
  const peerVals = ['forward_pe', 'pe', 'ev_ebitda'].map((k) => (home ? imp[k]?.[home] : undefined) ?? imp[k]?.global).filter((x) => x != null && x > 0) as number[];
  const peer = peerVals.length ? [...peerVals].sort((a, b) => a - b)[Math.floor(peerVals.length / 2)] : null;
  const items: [string, number | null | undefined, string][] = [
    [data.model === 'excess_return' || data.inputs.is_financial ? 'Excess return' : 'DCF (FCFF)', primary?.per_share ?? null, primary ? '' : 'see the DCF tab'],
    ['Dividend model', ddm?.per_share ?? null, ddm ? `yield ${fixedDp((ddm.dividend_yield * 100), 1)}%` : 'no dividend'],
    [`Peer multiples${home ? ` (${home})` : ''}`, peer, rv.loading && !rv.data ? 'loading…' : peer ? 'median of P/E, fwd P/E, EV/EBITDA' : 'not meaningful'],
  ];
  const vals = items.map((x) => x[1]).filter((x): x is number => x != null && x > 0);
  if (!price) return null;
  const lo = Math.min(price, ...vals) * 0.9, hi = Math.max(price, ...vals) * 1.1;
  const pos = (x: number) => `${((x - lo) / (hi - lo || 1)) * 100}%`;
  return (
    <div className="border border-border bg-surface-1 rounded-md px-3 py-2">
      <WorkflowOpinion key={symbol} workflow="valuation" subject={symbol} />
      <div className="text-[10px] uppercase tracking-wider text-text-tertiary mb-1">Valuation summary — value per share ({data.inputs.price_currency ?? ''})</div>
      <div className="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] gap-3 items-center">
        <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="text-2xs w-full"><tbody>
          {items.map(([k, x, sub]) => (
            <tr key={k} className="border-t border-border-subtle first:border-0"><td className="py-0.5 text-text-secondary">{k}</td>
              <td className="text-right font-mono text-text-primary">{x != null && x > 0 ? fmtPrice(x) : '—'}</td>
              <td className={cn('text-right font-mono w-16', x && price ? (x > price ? 'text-green' : 'text-red') : 'text-text-tertiary')}>{x && price ? fmtPct(x / price - 1, 0) : ''}</td>
              <td className="pl-2 text-[10px] text-text-tertiary">{sub}</td></tr>))}
          <tr className="border-t border-border"><td className="py-0.5 text-text-secondary">Price</td><td className="text-right font-mono text-bloomberg">{fmtPrice(price)}</td><td /><td /></tr>
        </tbody></table></div>
        <div className="relative h-10" aria-label="Valuation range">
          <div className="absolute left-0 right-0 top-5 h-px bg-border" />
          {vals.length > 1 && <div className="absolute top-4 h-2 bg-bloomberg/15 rounded" style={{ left: pos(Math.min(...vals)), width: `calc(${pos(Math.max(...vals))} - ${pos(Math.min(...vals))})` }} />}
          {items.map(([k, x]) => x != null && x > 0 && <div key={k} title={`${k}: ${fmtPrice(x)}`} className="absolute top-3.5 w-2.5 h-2.5 -ml-[5px] rounded-full bg-blue ring-2 ring-surface-1" style={{ left: pos(x) }} />)}
          <div className="absolute top-1 w-0.5 h-8 bg-bloomberg" style={{ left: pos(price) }} title={`Price ${fmtPrice(price)}`} />
          <div className="absolute top-0 text-[10px] text-bloomberg -translate-x-1/2" style={{ left: pos(price) }}>price</div>
        </div>
      </div>
    </div>
  );
}

function DdmValuation({ data, formPanel, pctS }: { data: DdmDcfResponse; formPanel: React.ReactNode; pctS: (x: number | null | undefined, d?: number) => string }) {
  const inp = data.inputs, v = data.valuation, a = v.assumptions, sens = data.sensitivity;
  const pccy = inp.price_currency ?? inp.currency ?? '';
  const d2 = (x: number | null | undefined) => (x == null ? '—' : x.toLocaleString(undefined, { maximumFractionDigits: x < 10 ? 3 : 2 }));
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        <Stat label="Intrinsic value / share" value={fmtPrice(v.per_share)} sub={pccy} />
        <Stat label="vs price" value={fmtPct(v.upside, 1)} tone={(v.upside ?? 0) > 0 ? 'up' : 'down'} sub={`price ${fmtPrice(v.price)}`} />
        <Stat label="Dividend / share" value={d2(v.dps)} sub={`yield ${pctS(v.dividend_yield, 2)}`} />
        <Stat label="Cost of equity" value={`${pctS(a.cost_of_equity, 2)} → ${pctS(a.cost_of_equity_terminal, 2)}`} sub={`rf ${pctS(a.risk_free, 2)} + β ${fixedDp(a.beta, 2)} × ${pctS(a.erp, 1)}`} />
        <Stat label="Dividend growth" value={`${pctS(a.growth)} → ${pctS(a.terminal_growth)}`}
          sub={<span title="The constant dividend growth at which today's price equals the model value (Gordon growth at the stable cost of equity)">price implies <span className="font-mono text-text-secondary">{pctS(v.implied_growth)}</span> · 5-yr history {pctS(v.dividend_cagr_5y)}</span>} />
      </div>
      {v.checks.length > 0 && <div className="px-3 py-2 border border-amber/50 bg-amber/5 space-y-1">{v.checks.map((c: string) => <div key={c} className="text-2xs text-amber">• {c}</div>)}</div>}
      {formPanel}
      <div className="grid grid-cols-1 xl:grid-cols-[1.5fr_1fr] gap-3">
        <Panel title={`Projection (${pccy} per share) — ${v.variant === 'payout' ? 'earnings × payout, payout rising to the stable level' : 'dividend growing directly'}`}>
          <div className="overflow-x-auto"><table className="w-full text-2xs font-mono tabular-nums">
            <thead><tr className="text-text-tertiary">{['Year', 'Growth', ...(v.variant === 'payout' ? ['EPS', 'Payout'] : []), 'Dividend', 'Cost of equity', 'PV'].map((h) => <th key={h} className="text-right font-normal px-1.5 first:text-left">{h}</th>)}</tr></thead>
            <tbody>
              <tr className="border-t border-border-subtle text-text-tertiary"><td className="py-0.5">Now</td><td />{v.variant === 'payout' && <><td /><td className="text-right px-1.5">{pctS(a.payout_now, 0)}</td></>}<td className="text-right px-1.5">{d2(v.dps)}</td><td colSpan={2} /></tr>
              {v.projection.map((r) => (
                <tr key={r.year} className="border-t border-border-subtle"><td className="py-0.5">{r.year}</td><td className="text-right px-1.5">{pctS(r.growth)}</td>
                  {v.variant === 'payout' && <><td className="text-right px-1.5">{d2(r.eps)}</td><td className="text-right px-1.5">{pctS(r.payout, 0)}</td></>}
                  <td className="text-right px-1.5">{d2(r.dividend)}</td><td className="text-right px-1.5 text-text-tertiary">{pctS(r.cost_of_equity, 1)}</td>
                  <td className="text-right px-1.5 text-text-primary">{d2(r.pv)}</td></tr>))}
              <tr className="border-t-2 border-border"><td colSpan={v.variant === 'payout' ? 5 : 3} className="py-1 text-text-secondary font-sans">Terminal value: grows {pctS(a.terminal_growth)} a year forever{a.payout_terminal != null ? `, paying out ${pctS(a.payout_terminal, 0)}` : ''}</td>
                <td className="text-right px-1.5">{d2(v.terminal_value)}</td><td className="text-right px-1.5 text-text-primary">{d2(v.pv_terminal)}</td></tr>
            </tbody></table></div>
        </Panel>
        <Panel title="Dividend history and value build-up">
          {v.dividend_history?.length > 1 && <div className="flex items-end gap-1 h-24 mb-2">{(() => { const mx = Math.max(...v.dividend_history.map((h) => h.dps)); return v.dividend_history.map((h) => (
            <div key={h.year} className="flex-1 flex flex-col items-center justify-end h-full" title={`${h.year}: ${d2(h.dps)}`}>
              <div className="w-full bg-blue/70 rounded-t-sm" style={{ height: `${(h.dps / mx) * 100}%` }} /><span className="text-[10px] text-text-tertiary mt-0.5">{String(h.year).slice(2)}</span></div>)); })()}</div>}
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>
            {[['PV of dividends, years 1–' + a.years, v.pv_dividends], ['PV of terminal value', v.pv_terminal], ['= Value per share', v.per_share]].map(([k, x]) => (
              <tr key={k as string} className={cn('border-t border-border-subtle', String(k).startsWith('=') && 'font-semibold text-text-primary')}>
                <td className="py-1 text-text-secondary">{k}</td><td className="text-right font-mono">{d2(x as number)} {pccy}</td></tr>))}
          </tbody></table></div>
          <div className="mt-3 text-[10px] text-text-tertiary space-y-0.5">
            <div>Growth: {a.growth_source}.</div>
            {a.roe_now != null && <div>ROE {pctS(a.roe_now)} today → {pctS(a.roe_terminal)} stable.</div>}
            <div>Stable growth capped at {pctS(a.terminal_growth_cap)} (2% real + {inp.currency} inflation) and the risk-free rate. Risk-free: {inp.risk_free_source}.</div>
            <div>Beta: {inp.beta_source}.</div>
          </div>
        </Panel>
      </div>
      <SensGrid title="Value per share — cost of equity (rows) × stable dividend growth (columns)" rows={sens.rows} cols={sens.cols} grid={sens.grid} price={v.price} />
      <div className="text-[10px] text-text-tertiary">{data.method}</div>
    </div>
  );
}

function SensGrid({ title, rows, cols, grid, price }: { title: string; rows: number[]; cols: number[]; grid: (number | null)[][]; price: number | null }) {
  return (
    <Panel title={title}>
      <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-2xs font-mono tabular-nums">
        <thead><tr className="text-text-tertiary"><th />{cols.map((c) => <th key={c} className="text-right font-normal">{fixedDp((c * 100), 1)}%</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={r} className="border-t border-border-subtle"><td className="text-text-tertiary">{fixedDp((r * 100), 1)}%</td>
            {grid[i].map((x, j) => (
              <td key={j} className={cn('text-right py-0.5', i === 2 && j === 2 && 'font-semibold underline', price && x != null && (x > price ? 'text-green' : 'text-red'))}>
                {x == null ? '—' : fmtPrice(x)}</td>))}</tr>))}</tbody>
      </table></div>
    </Panel>
  );
}

// ── HDS for ETFs and funds: what the fund owns ───────────────────────────────
export function FundHoldingsView({ symbol, onOpen }: { symbol: string; onOpen: (s: string) => void }) {
  const { data, error, loading } = useJSON<FundResponse>(`/api/v1/mkt/fund/${enc(symbol)}`);
  if (loading && !data) return <Loading label="Loading fund holdings…" />;
  if (error && !data) return <ErrorBox msg={error} />;
  if (!data) return null;
  const f = data.facts ?? {};
  const maxW = Math.max(...data.holdings.map((h) => h.weight ?? 0), 0.0001);
  const maxS = Math.max(...data.sectors.map((x) => x.weight ?? 0), 0.0001);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Category" value={f.category ?? '—'} sub={f.family ?? ''} />
        <Stat label="Expense ratio" value={f.expense_ratio != null ? `${fixedDp((f.expense_ratio * 100), 2)}%` : '—'} sub="a year" />
        <Stat label="Top 10 weight" value={`${fixedDp((data.top_weight * 100), 1)}%`} sub="concentration" />
        <Stat label="Turnover" value={f.turnover != null ? `${fixedDp((f.turnover * 100), 0)}%` : '—'} sub="of holdings a year" />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="Top holdings">
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>
            {data.holdings.map((h, i) => (
              <tr key={h.symbol} className="border-t border-border-subtle cursor-pointer hover:bg-surface-3" onClick={() => onOpen(h.symbol)} title={`Open ${h.symbol}`} tabIndex={0} onKeyDown={e=>{if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();e.currentTarget.click();}}}>
                <td className="py-1 w-6 text-text-tertiary">{i + 1}</td>
                <td className="py-1"><span className="text-text-primary">{h.name}</span> <span className="font-mono text-text-tertiary">{h.symbol}</span></td>
                <td className="w-32"><div className="h-1.5 bg-surface-3"><div className="h-full bg-bloomberg" style={{ width: `${((h.weight ?? 0) / maxW) * 100}%` }} /></div></td>
                <td className="text-right font-mono w-16">{h.weight != null ? `${fixedDp((h.weight * 100), 2)}%` : '—'}</td></tr>))}
          </tbody></table></div>
        </Panel>
        <Panel title="Sector weights">
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>
            {data.sectors.map((x) => (
              <tr key={x.sector} className="border-t border-border-subtle">
                <td className="py-1 text-text-primary">{x.sector}</td>
                <td className="w-40"><div className="h-1.5 bg-surface-3"><div className="h-full bg-blue" style={{ width: `${(x.weight / maxS) * 100}%` }} /></div></td>
                <td className="text-right font-mono w-16">{fixedDp((x.weight * 100), 1)}%</td></tr>))}
          </tbody></table></div>
          {Object.keys(data.assets).length > 0 && <div className="mt-3 text-[11px] text-text-secondary">Asset mix: {Object.entries(data.assets).map(([k, v]) => `${k} ${fixedDp((v * 100), 1)}%`).join(' · ')}</div>}
        </Panel>
      </div>
      <div className="text-[10px] text-text-tertiary">{data.source}. Click a holding to open it.</div>
    </div>
  );
}

const KIND: Record<string, string> = { ETF: 'an ETF', Fund: 'a fund', Index: 'an index', FX: 'a currency pair', Future: 'a futures contract', Crypto: 'a crypto asset' };

/** Shown instead of an error when a company-only function is opened on something else. */
export function NotApplicable({ fn, name, q, onGo }: { fn: string; name: string; q: { symbol: string; type?: string | null }; onGo: (fn: string, s?: string) => void }) {
  const alts = q.type === 'ETF' || q.type === 'Fund' ? ['DES', 'HDS', 'GP', 'DVD', 'OMON', 'HP'] : q.type === 'Index' ? ['DES', 'GP', 'HP', 'BETA', 'CN'] : ['DES', 'GP', 'HP', 'CN'];
  return (
    <div className="border border-border bg-surface-1 p-4 space-y-3">
      <div className="text-sm text-text-primary"><span className="font-mono text-bloomberg mr-2">{fn}</span>{name} applies to companies — {q.symbol} is {KIND[q.type ?? ''] ?? q.type?.toLowerCase() ?? 'not a company'}.</div>
      <div className="mkt-controls flex flex-wrap gap-2">{alts.map((a) => (
        <button key={a} onClick={() => onGo(a, q.symbol)} className="px-2.5 py-1 text-xs border border-border hover:border-bloomberg hover:text-bloomberg"><span className="font-mono font-semibold">{a}</span></button>))}</div>
    </div>
  );
}
