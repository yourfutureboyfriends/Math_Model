// BRV — Treasury bond search and relative value: every marketable Treasury against a fitted curve (rich/cheap in bp
// and its z-score), on-the-run flags, size, and 3-month carry and roll-down. Data: /api/v1/mkt/brv (bond_rv.py).
import { useMemo, useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, color, useChartTheme } from '../charts/EChart.lib';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { useSort } from './useSort';
import type { BrvResponse, BrvSecurity } from '@/types/markets/research';
import { type BrvFilter, bondLabel, matchesQuery, passesFilter } from './BondRvViews.lib';

const pct = (v: number | null | undefined, dp = 3) => (v == null ? '—' : `${fixedDp(v * 100, dp)}%`);
const bp = (v: number | null | undefined, dp = 1) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v, dp)}`);

function Stat({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className="text-lg font-mono text-text-primary">{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

function CurveChart({ d, real }: { d: BrvResponse; real: boolean }) {
  const t = useChartTheme();
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const pts = d.securities.filter((s) => s.rich_cheap_bp != null && (real ? s.type === 'Tips' : s.type === 'Note' || s.type === 'Bond'));
    const cheap = color('rgb(var(--c-amber))', '#d97706'), rich = color('rgb(var(--c-blue))', t.series[0]);
    const accent = color('rgb(var(--c-bloomberg))', t.accent);
    return {
      legend: { show: false }, toolbox: { show: false },
      grid: { left: 8, right: 16, top: 20, bottom: 8, containLabel: true },
      tooltip: { trigger: 'item', formatter: (q: { data?: { s?: BrvSecurity } }) => { const s = q.data?.s; return s ? `<b>${bondLabel(s)}</b> ${s.cusip}${s.on_the_run ? ' · on the run' : ''}<br/>yield ${pct(s.ytm)} · fitted ${pct(s.fitted)}<br/>rich/cheap ${bp(s.rich_cheap_bp)} bp${s.z != null ? ` · z ${fixedDp(s.z, 1)}` : ''}` : ''; } },
      xAxis: { type: 'value', min: 0, max: 31, name: 'years →', nameLocation: 'end', nameGap: 4, ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono } },
      yAxis: { type: 'value', scale: true, name: real ? '↑ real yield %' : '↑ yield %', nameLocation: 'end', ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => fixedDp(v, 2) } },
      series: [
        { type: 'line', data: (real ? d.curve.real : d.curve.nominal).map((p) => [p.years, p.ytm * 100]), showSymbol: false, silent: true, lineStyle: { color: accent, width: 1.4 }, z: 1 },
        { type: 'scatter', z: 3, data: pts.map((s) => ({ value: [s.years, (s.ytm ?? 0) * 100], s,
          symbolSize: s.on_the_run ? 10 : 6, symbol: s.on_the_run ? 'diamond' : 'circle',
          itemStyle: { color: alpha((s.rich_cheap_bp ?? 0) >= 0 ? cheap : rich, Math.min(1, 0.35 + Math.abs(s.rich_cheap_bp ?? 0) / 10)) } })) },
      ],
    };
  }, [d, real, t]);
  return <EChart option={option} height={280} ariaLabel={real ? 'TIPS real yields against the fitted real curve' : 'Treasury yields against the fitted curve'} />;
}

export function BrvView() {
  const { data: d, error, loading } = useJSON<BrvResponse>('/api/v1/mkt/brv', 3_600_000);
  const [f, setF] = useState<BrvFilter>({ kind: 'nominal', minYears: 0, maxYears: 31, otrOnly: false });
  const [q, setQ] = useState('');
  const shown = useMemo(() => (d?.securities ?? []).filter((s) => passesFilter(s, f) && matchesQuery(s, q)), [d, f, q]);
  const { rows, th } = useSort(shown, { key: 'rich_cheap_bp', dir: -1 });

  if (loading && !d) return <Loading label="Pricing every Treasury and fitting the curve (first load also reads 20 days of history, up to a minute)…" />;
  if (error && !d) return <ErrorBox msg={error} />;
  if (!d) return null;
  const fit = f.kind === 'tips' ? d.fits.real : d.fits.nominal;
  const inp = 'bg-surface-1 border border-border px-1.5 py-0.5 text-[11px] text-text-primary font-mono';
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Prices as of" value={d.price_date} sub={`settle ${d.settle}${d.stale ? ' · refreshing' : ''}`} />
        <Stat label={f.kind === 'tips' ? 'Real curve fit' : 'Nominal curve fit'} value={fit ? `${fixedDp(fit.rmse_bp, 1)} bp` : '—'}
          sub={fit ? `RMSE · ${fit.n} bonds, ${fit.range[0]}–${fit.range[1]}y${fit.dropped ? ` · ${fit.dropped} outliers dropped` : ''}` : 'too few bonds to fit'} />
        <Stat label="History for z-scores" value={`${d.history_days} days`} sub="business days before the price date" />
        <Stat label="Funding (3-month bill)" value={pct(d.funding.rate, 2)} sub="carry is measured against this" />
      </div>
      {d.reasons.length > 0 && <div className="text-[10px] text-amber">{d.reasons.join('; ')} — on-the-run flags or sizes may be missing.</div>}
      <Panel title={f.kind === 'tips' ? 'TIPS real yields vs the fitted real curve' : 'Yields vs the fitted curve'}>
        <CurveChart d={d} real={f.kind === 'tips'} />
        <div className="text-[10px] text-text-tertiary mt-1">Amber = cheap (above the curve), blue = rich; darker = further away. Diamonds are on-the-run issues, which are not in the fit.</div>
      </Panel>
      <Panel title={`Bonds (${rows.length})`} right={<div className="flex flex-wrap gap-1 items-center text-[10px]">
        {([['nominal', 'Notes & bonds'], ['tips', 'TIPS'], ['bills', 'Bills'], ['all', 'All']] as const).map(([k, l]) => (
          <button key={k} type="button" aria-pressed={f.kind === k} onClick={() => setF({ ...f, kind: k })}
            className={cn('px-2 py-0.5 border', f.kind === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{l}</button>))}
        <label className="flex items-center gap-1 text-text-tertiary">years
          <input aria-label="Minimum years to maturity" type="number" min={0} max={31} step={0.5} value={f.minYears} onChange={(e) => setF({ ...f, minYears: Number(e.target.value) || 0 })} className={cn(inp, 'w-12')} />–
          <input aria-label="Maximum years to maturity" type="number" min={0} max={31} step={0.5} value={f.maxYears} onChange={(e) => setF({ ...f, maxYears: Number(e.target.value) || 31 })} className={cn(inp, 'w-12')} /></label>
        <label className="flex items-center gap-1 text-text-tertiary"><input type="checkbox" checked={f.otrOnly} onChange={(e) => setF({ ...f, otrOnly: e.target.checked })} />on the run</label>
        <input aria-label="Search by CUSIP, coupon or maturity" placeholder="CUSIP, 4.25, 2035…" value={q} onChange={(e) => setQ(e.target.value)} className={cn(inp, 'w-32')} />
      </div>}>
        <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable Treasury relative value table"><table className="w-full text-xs">
          <thead><tr className="text-[10px] uppercase text-text-tertiary">
            {th('maturity', 'Bond', 'text-left', false)}{th('cusip', 'CUSIP', 'text-left', false)}{th('age_years', 'Age', 'text-right')}
            {th('outstanding_bn', '$bn out', 'text-right')}{th('price', 'Price', 'text-right')}{th('ytm', 'Yield', 'text-right')}
            {th('rich_cheap_bp', 'Rich/cheap bp', 'text-right')}{th('z', 'z', 'text-right')}{th('change_5d_bp', '5d bp', 'text-right')}
            {th('carry_roll_3m_pct', 'Carry+roll 3m', 'text-right')}{th('breakeven_bp', 'B/E bp', 'text-right')}{th('dv01', 'DV01', 'text-right')}
          </tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={12} className="py-2 text-text-tertiary">No bonds match.</td></tr>}
            {rows.slice(0, 400).map((s) => (
              <tr key={s.cusip} className="border-t border-border-subtle">
                <td className="py-1 whitespace-nowrap text-text-primary">{bondLabel(s)}{s.on_the_run && <span className="ml-1 px-1 border border-bloomberg text-bloomberg text-[9px]">OTR{s.term ? ` ${s.term}y` : ''}</span>}
                  {s.seasoned && <span className="ml-1 px-1 border border-border text-text-tertiary text-[9px]" title={`Originally a ${s.term}-year bond, now in a shorter sector: its price in this source can sit apart from notes of the same maturity — check a market quote`}>old {s.term}y</span>}</td>
                <td className="font-mono text-text-secondary">{s.cusip}</td>
                <td className="text-right font-mono">{s.age_years == null ? '—' : fixedDp(s.age_years, 1)}</td>
                <td className="text-right font-mono">{s.outstanding_bn == null ? '—' : fixedDp(s.outstanding_bn, 1)}</td>
                <td className="text-right font-mono">{fixedDp(s.price, 3)}</td>
                <td className="text-right font-mono">{pct(s.ytm)}</td>
                <td className={cn('text-right font-mono', (s.rich_cheap_bp ?? 0) > 2 ? 'text-amber' : (s.rich_cheap_bp ?? 0) < -2 ? 'text-blue' : '')}
                  title={s.fitted != null ? `fitted ${pct(s.fitted)}` : 'not scored: bills, FRNs and bonds under a year are outside the fit'}>{bp(s.rich_cheap_bp)}</td>
                <td className={cn('text-right font-mono', Math.abs(s.z ?? 0) >= 2 && 'font-semibold')} title={s.z == null ? `needs 10 days of history (has ${s.history_n ?? 0})` : undefined}>{s.z == null ? '—' : fixedDp(s.z, 1)}</td>
                <td className="text-right font-mono">{bp(s.change_5d_bp)}</td>
                <td className="text-right font-mono" title={s.carry_3m_pct != null ? `carry ${fixedDp(s.carry_3m_pct, 2)}% + roll-down ${bp(s.rolldown_bp)} bp × duration` : undefined}>{s.carry_roll_3m_pct == null ? '—' : `${fixedDp(s.carry_roll_3m_pct, 2)}%`}</td>
                <td className="text-right font-mono">{s.breakeven_bp == null ? '—' : fixedDp(s.breakeven_bp, 1)}</td>
                <td className="text-right font-mono">{s.dv01 == null ? '—' : fixedDp(s.dv01, 4)}</td>
              </tr>))}
          </tbody>
        </table></div>
        {rows.length > 400 && <div className="text-[10px] text-text-tertiary mt-1">Showing the first 400 — narrow the filter.</div>}
      </Panel>
      <div className="text-[10px] text-text-tertiary space-y-1">
        <div>{d.method}</div><div>{d.caveats} Corporate bonds need the free FINRA key (see TRACE).</div>
        <div>Source: {d.source}{d.debt_statement_date ? ` (sizes as of ${d.debt_statement_date})` : ''}.</div>
      </div>
    </div>
  );
}
