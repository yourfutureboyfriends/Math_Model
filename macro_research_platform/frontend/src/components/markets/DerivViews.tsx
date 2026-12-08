// OVML (FX option pricer) and SWPT (swaption pricer) — model values on free data, with the volatility used named.
// Data: /api/v1/mkt/ovml and /api/v1/mkt/swpt (api/marketdata/derivs.py).
import { useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, inkOn, useChartTheme } from '@/components/charts/EChart.lib';
import { Surface3D } from '@/components/charts/Visuals3D';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import type { OvmlResponse, SwptResponse } from '@/types/markets/research';
import { ovmlUrl, swptUrl } from './DerivViews.lib';

const inp = 'bg-surface-1 border border-border px-1.5 py-0.5 text-[11px] text-text-primary font-mono w-24';
const pct = (v: number | null | undefined, dp = 2) => (v == null ? '—' : `${fixedDp(v * 100, dp)}%`);
const money = (v: number) => Math.abs(v) >= 1e6 ? `${fixedDp(v / 1e6, 2)}m` : Math.abs(v) >= 1e3 ? `${fixedDp(v / 1e3, 1)}k` : fixedDp(v, 0);

function Stat({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className="text-lg font-mono text-text-primary">{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="flex flex-col gap-0.5 text-[10px] text-text-tertiary">{label}{children}</label>;
}
function Pills<T extends string>({ value, options, onChange, label }: { value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string }) {
  return <div className="flex gap-1 self-end" role="group" aria-label={label}>{options.map(([k, l]) => (
    <button key={k} type="button" aria-pressed={value === k} onClick={() => onChange(k)}
      className={cn('px-2 py-0.5 border text-[11px]', value === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{l}</button>))}</div>;
}
const num = (s: string) => (s.trim() === '' || !Number.isFinite(Number(s)) ? undefined : Number(s));

// ── OVML ─────────────────────────────────────────────────────────────────────
export function OvmlView() {
  const [f, setF] = useState({ base: 'EUR', quote: 'USD', days: '90', strike: '', type: 'call' as 'call' | 'put', notional: '1000000', vol: '', src: 'auto' as 'auto' | 'etf' });
  const [q, setQ] = useState(f);
  const theme = useChartTheme();
  const { data: d, error, loading } = useJSON<OvmlResponse>(ovmlUrl({ ...q, days: num(q.days) ?? 90, strike: num(q.strike), notional: num(q.notional) ?? 1e6,
    vol: num(q.vol) != null ? num(q.vol)! / 100 : undefined }));
  const strikeOption = useMemo<EChartsCoreOption | null>(() => {
    const entries = Object.entries(d?.delta_strikes ?? {});
    if (entries.length < 2) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 56, right: 20, top: 20, bottom: 26 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => fixedDp(Number(v ?? 0), 5) },
      xAxis: { ...ax, type: 'category', data: entries.map(([k]) => k), splitLine: { show: false } },
      yAxis: { ...ax, type: 'value', scale: true, axisLabel: { formatter: (v: number) => fixedDp(v, 4), color: theme.mutedText, fontSize: 10 } },
      series: [{
        name: 'Strike',
        type: 'line',
        smooth: 0.2,
        symbolSize: 7,
        lineStyle: { width: 2.3, color: theme.accent },
        itemStyle: { color: theme.accent },
        areaStyle: { color: alpha(theme.accent, 0.12) },
        data: entries.map(([, v]) => Number(fixedDp(v, 5))),
        markLine: d ? {
          silent: true,
          symbol: 'none',
          lineStyle: { color: theme.series[0], type: 'dashed' },
          label: { formatter: `Fwd ${fixedDp(d.forward, 4)}`, fontSize: 10, color: theme.series[0], position: 'insideEndTop' },
          data: [{ yAxis: d.forward }],
        } : undefined,
      }],
    };
  }, [d, theme]);
  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); setQ(f); }}>
        <Field label="Base"><input aria-label="Base currency" className={cn(inp, 'w-14')} value={f.base} maxLength={3} onChange={(e) => setF({ ...f, base: e.target.value.toUpperCase() })} /></Field>
        <Field label="Quote"><input aria-label="Quote currency" className={cn(inp, 'w-14')} value={f.quote} maxLength={3} onChange={(e) => setF({ ...f, quote: e.target.value.toUpperCase() })} /></Field>
        <Field label="Days"><input aria-label="Days to expiry" className={cn(inp, 'w-16')} value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} /></Field>
        <Field label="Strike (blank = ATM forward)"><input aria-label="Strike" className={inp} value={f.strike} onChange={(e) => setF({ ...f, strike: e.target.value })} /></Field>
        <Field label={`Notional (${f.base})`}><input aria-label="Notional" className={inp} value={f.notional} onChange={(e) => setF({ ...f, notional: e.target.value })} /></Field>
        <Field label="Vol % (blank = auto)"><input aria-label="Volatility percent" className={cn(inp, 'w-16')} value={f.vol} onChange={(e) => setF({ ...f, vol: e.target.value })} /></Field>
        <Pills label="Option type" value={f.type} options={[['call', `${f.base} call`], ['put', `${f.base} put`]] as const} onChange={(v) => setF({ ...f, type: v })} />
        <Pills label="Volatility source" value={f.src} options={[['auto', 'Realised'], ['etf', 'ETF implied']] as const} onChange={(v) => setF({ ...f, src: v })} />
        <button type="submit" className="px-3 py-0.5 border border-bloomberg text-bloomberg text-[11px] self-end">Price</button>
      </form>
      {loading && !d && <Loading label="Pricing the option…" />}
      {error && <ErrorBox msg={error} />}
      {d && <>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Stat label="Premium" value={`${fixedDp(d.premium.pips, 1)} pips`} sub={`${pct(d.premium.pct_of_notional, 3)} of notional · ${d.premium_ccy} ${money(d.premium.quote_ccy)}`} />
          <Stat label="Spot → forward" value={`${fixedDp(d.forward, 5)}`} sub={`spot ${fixedDp(d.spot, 5)} · strike ${fixedDp(d.strike, 5)}`} />
          <Stat label="Volatility used" value={pct(d.vol)} sub={d.vol_label} />
          <Stat label="Breakeven at expiry" value={fixedDp(d.breakeven_at_expiry, 5)} sub={`${d.type} expiring ${d.expiry} · P(ITM) ${pct(d.greeks.prob_itm, 0)}`} />
        </div>
        <div className="grid md:grid-cols-2 gap-3">
          <Panel title="Greeks (whole notional)">
            <table className="w-full text-xs"><tbody>
              {([['Delta (spot)', fixedDp(d.greeks.delta_spot, 3)], ['Delta (forward)', fixedDp(d.greeks.delta_forward, 3)],
                ['Delta, premium-adjusted', fixedDp(d.greeks.delta_premium_adjusted, 3)], [`Delta hedge (${d.notional_ccy})`, money(d.greeks.delta_notional)],
                [`Gamma: delta change per 1% spot (${d.notional_ccy})`, money(d.greeks.gamma_per_1pct)], [`Vega per vol point (${d.premium_ccy})`, money(d.greeks.vega_per_vol_point)],
                [`Theta per day (${d.premium_ccy})`, money(d.greeks.theta_per_day)]] as const).map(([k, v]) => (
                <tr key={k} className="border-t border-border-subtle"><td className="py-1 text-text-secondary">{k}</td><td className="text-right font-mono">{v}</td></tr>))}
            </tbody></table>
          </Panel>
          <Panel title="Volatility and rates">
            <table className="w-full text-xs"><tbody>
              {([['Realised 1 month', pct(d.vol_sources.realised_1m)], ['Realised 3 months', pct(d.vol_sources.realised_3m)], ['Realised 1 year', pct(d.vol_sources.realised_1y)]] as const).map(([k, v]) => (
                <tr key={k} className="border-t border-border-subtle"><td className="py-1 text-text-secondary">{k}</td><td className="text-right font-mono">{v}</td></tr>))}
              <tr className="border-t border-border-subtle"><td className="py-1 text-text-secondary">ETF implied{d.vol_sources.etf.symbol ? ` (${d.vol_sources.etf.symbol}${d.vol_sources.etf.dte ? `, ${d.vol_sources.etf.dte}d` : ''})` : ''}</td>
                <td className={cn('text-right font-mono', !d.vol_sources.etf.usable && 'text-text-tertiary line-through')} title={d.vol_sources.etf.reason}>{pct(d.vol_sources.etf.atm)}</td></tr>
              {Object.entries(d.rates).map(([c, r]) => (
                <tr key={c} className="border-t border-border-subtle"><td className="py-1 text-text-secondary">{c} rate <span className="text-text-tertiary">({r.series}{r.fallback ? ' — fallback' : ''})</span></td>
                  <td className={cn('text-right font-mono', r.fallback && 'text-amber')}>{pct(r.rate, 3)}</td></tr>))}
            </tbody></table>
            <div className="text-[10px] text-text-tertiary mt-1">{d.vol_sources.etf.reason}</div>
          </Panel>
        </div>
        <Panel title="Strikes by delta (at this volatility)">
          {strikeOption && <div className="mb-2"><EChart height={170} ariaLabel="FX option strike ladder by delta" option={strikeOption} /></div>}
          <div className="flex flex-wrap gap-4 text-xs font-mono">{Object.entries(d.delta_strikes).map(([k, v]) => <span key={k}><span className="font-sans text-text-tertiary">{k}</span> {fixedDp(v, 5)}</span>)}</div>
        </Panel>
        <div className="text-[10px] text-text-tertiary space-y-1"><div>{d.method}</div><div>{d.caveats}</div><div>Source: {d.source}.</div></div>
      </>}
    </div>
  );
}

// ── SWPT ─────────────────────────────────────────────────────────────────────
const EXPIRIES = [['0.0833', '1m'], ['0.25', '3m'], ['0.5', '6m'], ['1', '1y'], ['2', '2y'], ['5', '5y'], ['10', '10y']] as const;
export function SwptView() {
  const [f, setF] = useState({ ccy: 'USD', expiry: '1', tenor: '10', strike: '', type: 'payer' as 'payer' | 'receiver', notional: '10000000', vol: '' });
  const [q, setQ] = useState(f);
  const theme = useChartTheme();
  const { data: d, error, loading } = useJSON<SwptResponse>(swptUrl({ ccy: q.ccy, expiry: Number(q.expiry), tenor: num(q.tenor) ?? 10, type: q.type,
    notional: num(q.notional) ?? 1e7, strike: num(q.strike) != null ? num(q.strike)! / 100 : undefined, vol_bp: num(q.vol) }));
  const tenors = useMemo(() => (d ? Object.keys(d.grid[0] ?? {}).filter((k) => k !== 'expiry') : []), [d]);
  const heatmapOption = useMemo<EChartsCoreOption | null>(() => {
    if (!d?.grid?.length || !tenors.length) return null;
    const expiries = d.grid.map((r) => String(r.expiry));
    const points: Array<[number, number, number]> = [];
    let minV = Infinity;
    let maxV = -Infinity;
    d.grid.forEach((row, yi) => {
      tenors.forEach((tKey, xi) => {
        const cell = row[tKey] as { straddle_bp?: number } | null;
        if (cell?.straddle_bp != null && Number.isFinite(cell.straddle_bp)) {
          const v = Number(fixedDp(cell.straddle_bp, 0));
          points.push([xi, yi, v]);
          if (v < minV) minV = v;
          if (v > maxV) maxV = v;
        }
      });
    });
    if (!points.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 48, right: 16, top: 12, bottom: 26 },
      toolbox: { show: false },
      tooltip: {
        position: 'top',
        formatter: (p: unknown) => {
          const v = (p as { value?: [number, number, number] })?.value;
          return v ? `<b>${expiries[v[1]]} × ${tenors[v[0]]}</b>: ${v[2]} bp upfront` : '';
        },
      },
      xAxis: { ...ax, type: 'category', data: tenors, splitArea: { show: true }, splitLine: { show: false } },
      yAxis: { ...ax, type: 'category', data: expiries, splitArea: { show: true }, splitLine: { show: false } },
      visualMap: {
        min: minV,
        max: maxV === minV ? minV + 1 : maxV,
        show: false,
        inRange: { color: [alpha(theme.series[0], 0.25), alpha(theme.accent, 0.72), alpha(theme.red, 0.85)] },
      },
      series: [{
        type: 'heatmap',
        data: points,
        label: { show: true, fontSize: 10, fontFamily: theme.mono, color: inkOn(theme.surface) },
        emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.35)' } },
      }],
    };
  }, [d?.grid, tenors, theme]);
  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); setQ(f); }}>
        <Field label="Currency"><input aria-label="Swap currency" className={cn(inp, 'w-14')} value={f.ccy} maxLength={3} onChange={(e) => setF({ ...f, ccy: e.target.value.toUpperCase() })} /></Field>
        <Field label="Expiry"><select aria-label="Option expiry" className={inp} value={f.expiry} onChange={(e) => setF({ ...f, expiry: e.target.value })}>
          {EXPIRIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        <Field label="Swap tenor (years)"><input aria-label="Swap tenor in years" className={cn(inp, 'w-14')} value={f.tenor} onChange={(e) => setF({ ...f, tenor: e.target.value })} /></Field>
        <Field label="Strike % (blank = ATM)"><input aria-label="Strike percent" className={cn(inp, 'w-20')} value={f.strike} onChange={(e) => setF({ ...f, strike: e.target.value })} /></Field>
        <Field label="Notional"><input aria-label="Notional" className={inp} value={f.notional} onChange={(e) => setF({ ...f, notional: e.target.value })} /></Field>
        <Field label="Normal vol bp (blank = MOVE)"><input aria-label="Normal volatility in basis points" className={cn(inp, 'w-20')} value={f.vol} onChange={(e) => setF({ ...f, vol: e.target.value })} /></Field>
        <Pills label="Swaption type" value={f.type} options={[['payer', 'Payer'], ['receiver', 'Receiver']] as const} onChange={(v) => setF({ ...f, type: v })} />
        <button type="submit" className="px-3 py-0.5 border border-bloomberg text-bloomberg text-[11px] self-end">Price</button>
      </form>
      {loading && !d && <Loading label="Building the swap curve and pricing…" />}
      {error && <ErrorBox msg={error} />}
      {d && <>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Stat label="Premium" value={`${fixedDp(d.premium.bp_upfront, 1)} bp`} sub={`upfront · ${money(d.premium.amount)} ${d.ccy} · ${fixedDp(d.premium.bp_running, 1)} bp running`} />
          <Stat label={`Forward swap rate${d.extrapolated ? ' *' : ''}`} value={pct(d.forward, 3)} sub={`strike ${pct(d.strike, 3)} (${d.moneyness_bp >= 0 ? '+' : ''}${fixedDp(d.moneyness_bp, 0)} bp) · annuity ${fixedDp(d.annuity, 3)}${d.extrapolated ? ` · past the ${d.curve_years}y curve point` : ''}`} />
          <Stat label="Normal vol used" value={`${fixedDp(d.vol_bp, 1)} bp`} sub={d.vol_label} />
          <Stat label="Daily breakeven" value={`${fixedDp(d.daily_breakeven_bp, 1)} bp`} sub={`the move a delta-hedged straddle needs a day · P(ITM) ${pct(d.greeks.prob_itm, 0)}`} />
        </div>
        <div className="grid md:grid-cols-2 gap-3">
          <Panel title={`Greeks (${money(d.notional)} ${d.ccy} notional)`}>
            <table className="w-full text-xs"><tbody>
              {([['DV01 (per bp move in the forward)', money(d.greeks.dv01)], ['Gamma (change in DV01 per bp)', money(d.greeks.gamma_per_bp)],
                ['Vega (per bp of normal vol)', money(d.greeks.vega_per_bp)], ['Theta (per day)', money(d.greeks.theta_per_day)]] as const).map(([k, v]) => (
                <tr key={k} className="border-t border-border-subtle"><td className="py-1 text-text-secondary">{k}</td><td className="text-right font-mono">{v}</td></tr>))}
            </tbody></table>
          </Panel>
          <Panel title="Volatility cross-checks (bp a year)">
            <table className="w-full text-xs"><tbody>
              {([['MOVE index', d.vol_sources.move], ['IEF options (7–10y)', d.vol_sources.ief], ['TLT options (20y+)', d.vol_sources.tlt]] as const).map(([k, v]) => (
                <tr key={k} className="border-t border-border-subtle" title={v?.basis ?? v?.error}><td className="py-1 text-text-secondary">{k}</td>
                  <td className="text-right font-mono">{v?.bp == null ? '—' : fixedDp(v.bp, 1)}</td></tr>))}
            </tbody></table>
            {d.ccy !== 'USD' && <div className="text-[10px] text-text-tertiary mt-1">These are US Treasury measures; for {d.ccy} enter a vol.</div>}
          </Panel>
        </div>
        <Panel title={`At-the-money straddles, bp upfront (curve ${d.curve_date})`}>
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 mb-3">
            {heatmapOption && <EChart height={265} ariaLabel="ATM swaption expiry by tenor straddle heatmap" option={heatmapOption} />}
            {d.grid.length >= 2 && tenors.length >= 2 && (
              <Surface3D
                title={`${d.ccy} 3D Swaption Volatility / Straddle Surface`}
                subtitle="Expiry × Swap Tenor → ATM straddle (bp upfront)"
                xLabels={tenors}
                yLabels={d.grid.map((row) => row.expiry)}
                zMatrix={d.grid.map((row) =>
                  tenors.map((t) => {
                    const cell = row[t] as { straddle_bp?: number } | null;
                    return cell?.straddle_bp != null && Number.isFinite(cell.straddle_bp) ? cell.straddle_bp : null;
                  }),
                )}
                xTitle="Tenor"
                yTitle="Expiry"
                zUnit=" bp"
                zDecimals={0}
                palette="thermal"
                height={235}
              />
            )}
          </div>
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable swaption straddle grid"><table className="w-full text-xs">
            <thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left font-normal">Expiry ↓ / tenor →</th>{tenors.map((t) => <th key={t} className="text-right font-normal">{t}</th>)}</tr></thead>
            <tbody>{d.grid.map((row) => (
              <tr key={row.expiry} className="border-t border-border-subtle"><td className="py-1 font-mono">{row.expiry}</td>
                {tenors.map((t) => { const c = row[t] as { forward: number; straddle_bp: number; extrapolated?: boolean } | null;
                  return <td key={t} className={cn('text-right font-mono', c?.extrapolated && 'italic text-text-tertiary')}
                    title={c ? `forward ${pct(c.forward, 3)}${c.extrapolated ? ` — past the curve's ${d.curve_years}y point: flat rate assumed` : ''}` : 'beyond the curve'}>
                    {c ? `${fixedDp(c.straddle_bp, 0)}${c.extrapolated ? '*' : ''}` : '—'}</td>; })}</tr>))}
            </tbody></table></div>
          <div className="text-[10px] text-text-tertiary mt-1">{d.grid_note} * runs past the curve's {d.curve_years}-year point, where the rate is held flat.</div>
        </Panel>
        <div className="text-[10px] text-text-tertiary space-y-1"><div>{d.method}</div><div>{d.caveats}</div><div>Source: {d.source}.</div></div>
      </>}
    </div>
  );
}
