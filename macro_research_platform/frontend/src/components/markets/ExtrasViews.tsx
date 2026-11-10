// WIRP (Fed rate probabilities), AUCT (Treasury auctions), EIA (oil & gas inventories),
// WETR (degree days), INSD (Form 4 insiders), 13F (investor holdings).
import { useMemo, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { cn, localToday } from '@/lib/utils';
import { ErrorBox, Loading, Panel } from './shared';
import { useSort } from './useSort';
import { fmtBig } from './shared.lib';
import { fmtPrice } from './shared.lib';
import { useJSON } from './shared.lib';
import { LineChart } from '@/components/ui/LineChart';
import { EChart } from '@/components/charts/EChart';
import { axisStyle } from '../charts/EChart.lib';
import { useChartTheme } from '../charts/EChart.lib';
import { inkOn } from '../charts/EChart.lib';
import { alpha } from '../charts/EChart.lib';
import { color } from '../charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import type { AuctResponse, EiaHistoryResponse, EiaResponse, F13Response, InsdResponse, IpoResponse, WetrResponse, WirpResponse } from '@/types/markets/research';

const enc = encodeURIComponent;
const pc = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${fixedDp((v * 100), d)}%`);
const sgn = (v: number | null | undefined, d = 1, suf = '') => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v, d)}${suf}`);

function Stat({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: 'up' | 'down' }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className={cn('text-lg font-mono', tone === 'up' ? 'text-green' : tone === 'down' ? 'text-red' : 'text-text-primary')}>{value}</div>
    {sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

function Frame<T>({ url, label, refresh = 0, children }: { url: string | null; label: string; refresh?: number; children: (d: T) => React.ReactNode }) {
  const { data, error, loading } = useJSON<T>(url, refresh);
  if (loading && !data) return <Loading label={label} />;
  if (error && !data) return <ErrorBox msg={error} />;
  return data ? <>{children(data)}</> : null;
}

// ── WIRP ────────────────────────────────────────────────────────────────────
export function WirpView() {
  return <Frame<WirpResponse> url="/api/v1/mkt/wirp" label="Pricing the FOMC path from fed funds futures…" refresh={900_000}>{(d) => {
    const path = d.path as { month: string; implied_rate: number }[];
    const next = d.meetings[0];
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Stat label="Fed funds target" value={d.target_lower != null ? `${fixedDp(d.target_lower, 2)}–${fixedDp(d.target_upper, 2)}%` : '—'} sub={`effective ${fixedDp(d.effective_rate, 2)}%`} />
          {next && <Stat label={`Next meeting ${next.meeting}`} value={next.p_hike > 0.5 ? `Hike ${pc(next.p_hike, 0)}` : next.p_cut > 0.5 ? `Cut ${pc(next.p_cut, 0)}` : `Hold ${pc(1 - next.p_hike - next.p_cut, 0)}`}
            sub={`${sgn(next.change_bp, 0, 'bp')} priced`} tone={next.p_hike > 0.5 ? 'down' : next.p_cut > 0.5 ? 'up' : undefined} />}
          <Stat label="Priced by year-end" value={sgn(d.meetings.filter((m) => m.meeting.slice(0, 4) === String(new Date().getFullYear())).slice(-1)[0]?.cumulative_bp, 0, 'bp')} />
          <Stat label="Priced over the curve" value={sgn(d.meetings.slice(-1)[0]?.cumulative_bp, 0, 'bp')} sub={`to ${d.meetings.slice(-1)[0]?.meeting ?? '—'}`} />
        </div>
        <Panel title="Meeting-by-meeting probabilities">
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs">
            <thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left font-normal">Meeting</th><th className="text-right font-normal">Implied rate</th><th className="text-right font-normal">Move</th><th className="text-right font-normal">Cumulative</th><th className="text-left font-normal pl-4">Probabilities</th></tr></thead>
            <tbody>{d.meetings.map((m) => (
              <tr key={m.meeting} className="border-t border-border-subtle">
                <td className="py-1 font-mono text-text-primary">{m.meeting}</td><td className="text-right font-mono">{fixedDp(m.implied_rate, 3)}%</td>
                <td className={cn('text-right font-mono', m.change_bp > 2 ? 'text-red' : m.change_bp < -2 ? 'text-green' : '')}>{sgn(m.change_bp, 1, 'bp')}</td>
                <td className="text-right font-mono">{sgn(m.cumulative_bp, 0, 'bp')}</td>
                <td className="pl-4"><div className="flex h-4 w-64 overflow-hidden border border-border">{Object.entries<number>(m.probabilities).map(([k, v]) => (
                  <div key={k} title={`${k}: ${fixedDp((v * 100), 0)}%`} style={{ width: `${v * 100}%` }}
                    className={cn('text-[10px] leading-4 text-center text-black overflow-hidden', k.startsWith('+0') ? 'bg-text-tertiary' : k.startsWith('-') ? 'bg-green' : 'bg-red')}>{v > 0.12 ? `${k} ${fixedDp((v * 100), 0)}%` : ''}</div>))}</div></td>
              </tr>))}</tbody>
          </table></div>
        </Panel>
        <Panel title="Implied policy-rate path (monthly average)">
          <RatePath path={path} effective={d.effective_rate} />
        </Panel>
        <div className="text-[10px] text-text-tertiary">{d.method} Source: {d.source}.</div>
      </div>);
  }}</Frame>;
}

// ── AUCT ────────────────────────────────────────────────────────────────────
export function AuctView() {
  const [kind, setKind] = useState('Note');
  return (
    <div className="space-y-3">
      <div className="flex gap-1 text-xs">{['Bill', 'Note', 'Bond', 'TIPS', 'FRN'].map((k) => (
        <button key={k} onClick={() => setKind(k)} className={cn('px-2 py-0.5 border', kind === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{k}s</button>))}</div>
      <Frame<AuctResponse> url={`/api/v1/mkt/auct?kind=${kind}&limit=40`} label="Loading auction results…">{(d) => (
        <>
          <div className="border border-border overflow-x-auto">
            <table className="w-full text-xs">
              <thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left px-2 py-1 font-normal">Auction</th><th className="text-left font-normal">Security</th><th className="text-right font-normal">Size $bn</th>
                <th className="text-right font-normal">{kind === 'Bill' ? 'Rate' : 'High yield'}</th><th className="text-right font-normal">Bid/cover</th><th className="text-right font-normal">vs avg</th>
                <th className="text-right font-normal">Indirect</th><th className="text-right font-normal">Direct</th><th className="text-right px-2 font-normal">Dealers</th></tr></thead>
              <tbody>{d.auctions.map((a) => (
                <tr key={a.cusip + a.auction_date} className="border-t border-border-subtle">
                  <td className="px-2 py-1 font-mono text-text-secondary">{a.auction_date}</td><td className="text-text-primary">{a.term}{a.reopening ? <span className="text-text-tertiary"> (reopening)</span> : ''}</td>
                  <td className="text-right font-mono">{fixedDp(a.size_bn, 0)}</td><td className="text-right font-mono">{a.high_yield != null ? `${fixedDp(a.high_yield, 3)}%` : '—'}</td>
                  <td className="text-right font-mono">{a.bid_to_cover != null ? fixedDp(a.bid_to_cover, 2) : '—'}</td>
                  <td className={cn('text-right font-mono', (a.btc_vs_avg ?? 0) > 0.05 ? 'text-green' : (a.btc_vs_avg ?? 0) < -0.05 ? 'text-red' : '')}>{a.btc_vs_avg != null ? sgn(a.btc_vs_avg, 2) : ''}</td>
                  <td className="text-right font-mono">{pc(a.indirect, 0)}</td><td className="text-right font-mono">{pc(a.direct, 0)}</td>
                  <td className={cn('text-right px-2 font-mono', (a.dealers ?? 0) > 0.2 ? 'text-red' : '')}>{pc(a.dealers, 0)}</td></tr>))}</tbody>
            </table>
          </div>
          <div className="text-[10px] text-text-tertiary">{d.note} Source: {d.source}.</div>
        </>)}</Frame>
    </div>
  );
}

// ── EIA ─────────────────────────────────────────────────────────────────────
export function EiaView() {
  return <Frame<EiaResponse> url="/api/v1/mkt/eia" label="Loading EIA weekly reports…">{(d) => (
    <div className="space-y-3">
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
        <Panel title={`US petroleum stocks — week to ${d.week} (${d.units})`}>
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left font-normal">Product</th><th className="text-right font-normal">Stocks</th><th className="text-right font-normal">Weekly change</th><th className="text-right font-normal">vs year ago</th></tr></thead>
            <tbody>{d.petroleum.map((p) => (
              <tr key={p.item} className="border-t border-border-subtle"><td className="py-1 text-text-primary">{p.item}</td><td className="text-right font-mono">{fixedDp(p.latest, 1)}</td>
                <td className={cn('text-right font-mono', (p.change ?? 0) < 0 ? 'text-green' : (p.change ?? 0) > 0 ? 'text-red' : '')} title="A draw (negative) is usually bullish for prices">{sgn(p.change, 2)}</td>
                <td className="text-right font-mono">{sgn(p.vs_year_ago_pct, 1, '%')}</td></tr>))}
              {d.cushing && <tr className="border-t border-border-subtle"><td className="py-1 text-text-primary">Cushing, OK (WTI delivery point)</td><td className="text-right font-mono">{fixedDp(d.cushing.latest, 1)}</td>
                <td className={cn('text-right font-mono', d.cushing.change < 0 ? 'text-green' : 'text-red')}>{sgn(d.cushing.change, 2)}</td><td className="text-right font-mono">{d.cushing.year_ago ? sgn((d.cushing.latest / d.cushing.year_ago - 1) * 100, 1, '%') : '—'}</td></tr>}
            </tbody></table></div>
          <p className="text-[10px] text-text-tertiary mt-2">Green = draw (inventories fell — usually supportive for prices); red = build.</p>
        </Panel>
        <Panel title={`Natural gas in storage — week to ${d.gas_week} (${d.gas_units})`}>
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left font-normal">Region</th><th className="text-right font-normal">Storage</th><th className="text-right font-normal">Injection</th><th className="text-right font-normal">vs 5-yr avg</th><th className="text-right font-normal">vs year ago</th></tr></thead>
            <tbody>{d.gas.map((g) => (
              <tr key={g.region} className="border-t border-border-subtle"><td className="py-1 text-text-primary capitalize">{g.region}</td><td className="text-right font-mono">{g.latest?.toLocaleString()}</td>
                <td className="text-right font-mono">{sgn(g.change, 0)}</td><td className="text-right font-mono">{sgn(g.vs_5yr_pct, 1, '%')}</td><td className="text-right font-mono">{sgn(g.vs_year_ago_pct, 1, '%')}</td></tr>))}</tbody></table></div>
        </Panel>
      </div>
      <EiaHistory />
      <div className="text-[10px] text-text-tertiary">Source: {d.source}. Petroleum released Wednesdays 10:30 ET, gas Thursdays 10:30 ET.</div>
    </div>)}</Frame>;
}

const EIA_COLORS = ['rgb(var(--c-bloomberg))', 'rgb(var(--c-blue))', 'rgb(var(--c-green))', 'rgb(var(--c-red))'];

function EiaHistory() {
  const { data, error, loading } = useJSON<EiaHistoryResponse>('/api/v1/mkt/eia/history', 3_600_000);
  const [sel, setSel] = useState<string[]>(['WCRFPUS2', 'WCRRIUS2']);
  if (loading && !data) return <Loading label="Loading EIA weekly history…" />;
  if (error && !data) return <p className="text-[11px] text-text-tertiary">{error}</p>;
  if (!data) return null;
  const unit = data.units[sel[0]];
  const toggle = (sid: string) => setSel((cur) => cur.includes(sid) ? (cur.length > 1 ? cur.filter((x) => x !== sid) : cur)
    : data.units[sid] === data.units[cur[0]] ? [...cur, sid].slice(-4) : [sid]);          // only compare like units on one axis
  return (
    <Panel title={`Supply & demand — weekly${data.series[0]?.date ? ` since ${data.series[0].date.slice(0, 4)}` : ''} (click rows to chart; up to 4 with the same unit)`}>
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_420px] gap-3">
        <div className="mkt-chart-surface"><LineChart rows={data.series} x="date" height={300} fmt={(v) => unit === '%' ? `${fixedDp(v, 1)}%` : v.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          lines={sel.map((sid, i) => ({ key: sid, label: data.labels[sid], color: EIA_COLORS[i] }))} /></div>
        <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs self-start">
          <thead><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left font-normal">Series</th><th className="text-right font-normal">Latest</th>
            <th className="text-right font-normal">Week</th><th className="text-right font-normal">vs year ago</th><th className="text-right font-normal">vs 5y avg</th></tr></thead>
          <tbody>{data.summary.map((r) => (
            <tr key={r.series} onClick={() => toggle(r.series)} className={cn('border-t border-border-subtle cursor-pointer', sel.includes(r.series) && 'bg-surface-3')} tabIndex={0} onKeyDown={e=>{if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();e.currentTarget.click();}}}>
              <td className="py-0.5 text-text-primary">{sel.includes(r.series) && <span className="inline-block w-2 h-2 mr-1.5 rounded-sm" style={{ background: EIA_COLORS[sel.indexOf(r.series)] }} />}{r.label} <span className="text-text-tertiary">{r.unit}</span></td>
              <td className="text-right font-mono">{r.latest?.toLocaleString(undefined, { maximumFractionDigits: 1 })}</td>
              <td className={cn('text-right font-mono', (r.week_change ?? 0) > 0 ? 'text-green' : (r.week_change ?? 0) < 0 ? 'text-red' : '')}>{r.week_change != null ? sgn(r.week_change, r.unit === '%' ? 1 : 0) : ''}</td>
              <td className="text-right font-mono">{r.year_ago ? sgn((r.latest / r.year_ago - 1) * 100, 1, '%') : '—'}</td>
              <td className="text-right font-mono">{r.five_year_avg ? sgn((r.latest / r.five_year_avg - 1) * 100, 1, '%') : '—'}</td></tr>))}</tbody>
        </table></div>
      </div>
    </Panel>
  );
}

// ── IPO ─────────────────────────────────────────────────────────────────────
export function IpoView({ onOpen }: { onOpen: (s: string) => void }) {
  const [status, setStatus] = useState('all');
  return <Frame<IpoResponse> url="/api/v1/mkt/ipo" label="Loading the IPO calendar…" refresh={3_600_000}>{(d) => {
    const today = localToday();
    const rows = d.ipos.filter((x) => status === 'all' || x.status === status);
    const upcoming = d.ipos.filter((x) => x.date >= today && x.status === 'expected');
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Stat label="Upcoming" value={upcoming.length} sub="expected, next 45 days" />
          <Stat label="Expected to raise" value={`$${fmtBig(upcoming.reduce((a, x) => a + (x.value || 0), 0))}`} />
          <Stat label="Priced, last 30 days" value={d.ipos.filter((x) => x.date < today && x.status === 'priced').length} />
          <Stat label="Withdrawn" value={d.ipos.filter((x) => x.status === 'withdrawn').length} tone="down" />
        </div>
        <div className="flex gap-1 text-xs">{['all', 'expected', 'priced', 'filed', 'withdrawn'].map((k) => (
          <button key={k} onClick={() => setStatus(k)} className={cn('px-2 py-0.5 border capitalize', status === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{k}</button>))}</div>
        <div className="border border-border overflow-x-auto max-h-[560px] overflow-y-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface-1"><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left px-2 py-1 font-normal">Date</th><th className="text-left font-normal">Ticker</th>
              <th className="text-left font-normal">Company</th><th className="text-left font-normal">Exchange</th><th className="text-right font-normal">Price / range</th>
              <th className="text-right font-normal">Shares</th><th className="text-right font-normal">Deal size</th><th className="text-left px-2 font-normal">Status</th></tr></thead>
            <tbody>{rows.map((x, i) => (
              <tr key={`${x.symbol ?? x.name}-${x.date}-${i}`} className={cn('border-t border-border-subtle', x.date === today && 'bg-surface-3')}>
                <td className="px-2 py-0.5 font-mono text-text-secondary">{x.date}</td>
                <td>{x.symbol ? <button onClick={() => onOpen(x.symbol ?? '')} className="font-mono text-bloomberg hover:underline">{x.symbol}</button> : '—'}</td>
                <td className="text-text-primary">{x.name}</td><td className="text-text-tertiary">{x.exchange}</td>
                <td className="text-right font-mono">{x.price ? `$${x.price}` : '—'}</td><td className="text-right font-mono">{x.shares ? fmtBig(x.shares) : '—'}</td>
                <td className="text-right font-mono">{x.value ? `$${fmtBig(x.value)}` : '—'}</td>
                <td className={cn('px-2 capitalize', x.status === 'priced' ? 'text-green' : x.status === 'withdrawn' ? 'text-red' : 'text-text-secondary')}>{x.status}</td></tr>))}</tbody>
          </table>
        </div>
        <div className="text-[10px] text-text-tertiary">{d.note} Source: {d.source}.</div>
      </div>);
  }}</Frame>;
}

// ── WETR ────────────────────────────────────────────────────────────────────
/** Daily degree days: heating above the axis, cooling below, each with its 10-year normal as a tick. */
function DegreeDays({ days }: { days: WetrResponse['days'] }) {
  const t = useChartTheme();
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const blue = color('rgb(var(--c-blue))', t.series[0]);
    const normal = (key: 'hdd_normal' | 'cdd_normal', sign: number) => ({ name: '10-year normal', type: 'scatter', symbol: 'rect', symbolSize: [16, 2], z: 4, silent: true,
      itemStyle: { color: t.textStrong }, data: days.map((x) => sign * x[key]) });
    return {
      legend: { top: 0, left: 0, data: ['Heating', 'Cooling', '10-year normal'] }, toolbox: { show: false },
      grid: { left: 8, right: 8, top: 28, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (ps: { dataIndex: number }[]) => { const x = days[ps[0].dataIndex];
        return `<b>${x.date}</b><br/>Heating ${fixedDp(x.hdd, 1)} <span style="opacity:.6">(normal ${fixedDp(x.hdd_normal, 1)})</span><br/>Cooling ${fixedDp(x.cdd, 1)} <span style="opacity:.6">(normal ${fixedDp(x.cdd_normal, 1)})</span>`; } },
      xAxis: { type: 'category', data: days.map((x) => x.date.slice(5)), ...ax, axisLine: { onZero: true, lineStyle: { color: t.borderStrong } }, splitLine: { show: false },
        axisLabel: { ...ax.axisLabel, fontFamily: t.mono } },
      yAxis: { type: 'value', ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => `${Math.abs(v)}` } },
      series: [
        { name: 'Heating', type: 'bar', stack: 'dd', barMaxWidth: 26, itemStyle: { color: alpha(blue, 0.85), borderRadius: [3, 3, 0, 0] }, data: days.map((x) => x.hdd) },
        { name: 'Cooling', type: 'bar', stack: 'dd', itemStyle: { color: alpha(t.red, 0.85), borderRadius: [0, 0, 3, 3] }, data: days.map((x) => -x.cdd) },
        normal('hdd_normal', 1), { ...normal('cdd_normal', -1), name: '10-year normal' },
      ],
    };
  }, [days, t]);
  return <EChart option={option} height={240} ariaLabel="Daily heating and cooling degree days vs normal" />;
}

/** Implied policy-rate path from fed funds futures, against today's effective rate. */
function RatePath({ path, effective }: { path: { month: string; implied_rate: number }[]; effective: number }) {
  const t = useChartTheme();
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const accent = color('rgb(var(--c-bloomberg))', t.accent);
    return {
      legend: { show: false }, toolbox: { show: false },
      grid: { left: 8, right: 70, top: 16, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => `${fixedDp(v, 3)}% (${v - effective >= 0 ? '+' : ''}${Math.round((v - effective) * 100)}bp)` },
      xAxis: { type: 'category', data: path.map((p) => p.month), boundaryGap: false, ...ax, splitLine: { show: false }, axisLabel: { ...ax.axisLabel, fontFamily: t.mono } },
      yAxis: { type: 'value', scale: true, ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => `${fixedDp(v, 2)}%` } },
      series: [{ name: 'Implied rate', type: 'line', data: path.map((p) => p.implied_rate), symbol: 'circle', symbolSize: 6, lineStyle: { color: accent, width: 2.5 },
        itemStyle: { color: accent, borderColor: t.surface1, borderWidth: 1.5 },
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: alpha(accent, 0.18) }, { offset: 1, color: alpha(accent, 0) }] }, origin: 'start' },
        endLabel: { show: true, formatter: (p: { value: number }) => `${fixedDp(p.value, 2)}%`, color: inkOn(accent), backgroundColor: accent, padding: [2, 4], borderRadius: 3, fontSize: 10, fontFamily: t.mono },
        markLine: { symbol: 'none', silent: true, data: [{ yAxis: effective }], lineStyle: { color: t.mutedText, type: [4, 3] },
          label: { position: 'insideStartTop', formatter: `today ${fixedDp(effective, 2)}%`, color: t.mutedText, fontSize: 10 } } }],
    };
  }, [path, effective, t]);
  return <EChart option={option} height={220} ariaLabel="Implied fed funds path" />;
}

export function WetrView() {
  return <Frame<WetrResponse> url="/api/v1/mkt/wetr" label="Building degree days vs 10-year normals…">{(d) => {
    const t = d.totals;
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Stat label="Heating degree days, 16d" value={fixedDp(t.hdd, 0)} sub={`normal ${fixedDp(t.hdd_normal, 0)} (${sgn(t.hdd - t.hdd_normal, 0)})`} tone={t.hdd - t.hdd_normal > 8 ? 'up' : undefined} />
          <Stat label="Cooling degree days, 16d" value={fixedDp(t.cdd, 0)} sub={`normal ${fixedDp(t.cdd_normal, 0)} (${sgn(t.cdd - t.cdd_normal, 0)})`} tone={t.cdd - t.cdd_normal > 8 ? 'up' : undefined} />
          <div className="md:col-span-2 border border-border bg-surface-1 px-3 py-2 text-xs text-text-primary flex items-center">{d.signal}</div>
        </div>
        <Panel title="Daily degree days vs normal (population-weighted, 12 US metros)">
          <DegreeDays days={d.days} />
          <div className="text-[10px] text-text-tertiary mt-1"><span className="text-blue">■</span> heating (up) · <span className="text-red">■</span> cooling (down) · <span className="text-text-primary">—</span> 10-year normal for that day</div>
        </Panel>
        <div className="border border-border overflow-x-auto">
          <table className="w-full text-[11px] font-mono"><thead><tr className="text-text-tertiary"><th className="text-left px-2 font-normal">City (°F, daily mean)</th>{d.days.map((x) => <th key={x.date} className="font-normal px-1">{x.date.slice(5)}</th>)}</tr></thead>
            <tbody>{d.cities.map((c) => (
              <tr key={c.city} className="border-t border-border-subtle"><td className="px-2 text-text-primary font-sans">{c.city}</td>
                {c.temps.map((v: number | null, i: number) => <td key={i} className="text-center px-1" style={v == null ? undefined : { color: v >= 80 ? 'rgb(var(--c-red))' : v <= 45 ? 'rgb(var(--c-blue))' : undefined }}>{v == null ? '' : Math.round(v)}</td>)}</tr>))}</tbody></table>
        </div>
        <div className="text-[10px] text-text-tertiary">{d.method} Source: {d.source}.</div>
      </div>);
  }}</Frame>;
}

// ── INSD ────────────────────────────────────────────────────────────────────
export function InsdView({ symbol }: { symbol: string }) {
  const [onlyMarket, setOnlyMarket] = useState(false);
  return <Frame<InsdResponse> url={`/api/v1/mkt/insd/${enc(symbol)}?limit=60`} label="Reading Form 4 filings from SEC EDGAR…">{(d) => {
    const rows = d.transactions.filter((x) => !onlyMarket || x.code === 'P' || x.code === 'S');
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Stat label="Open-market buys, 6m" value={`$${fmtBig(d.open_market_buys_6m)}`} sub={`${d.buyers_6m} insiders`} tone={d.open_market_buys_6m > 0 ? 'up' : undefined} />
          <Stat label="Open-market sales, 6m" value={`$${fmtBig(d.open_market_sales_6m)}`} sub={`${d.sellers_6m} insiders`} tone={d.open_market_sales_6m > 0 ? 'down' : undefined} />
          <Stat label="Filings read" value={d.transactions.length} sub="transactions, newest first" />
          <label className="border border-border bg-surface-1 px-3 py-2 text-xs flex items-center gap-2 cursor-pointer"><input type="checkbox" checked={onlyMarket} onChange={(e) => setOnlyMarket(e.target.checked)} />Open-market trades only</label>
        </div>
        <div className="border border-border overflow-x-auto max-h-[520px] overflow-y-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface-1"><tr className="text-[10px] uppercase text-text-tertiary"><th className="text-left px-2 py-1 font-normal">Date</th><th className="text-left font-normal">Insider</th><th className="text-left font-normal">Role</th>
              <th className="text-left font-normal">Transaction</th><th className="text-right font-normal">Shares</th><th className="text-right font-normal">Price</th><th className="text-right font-normal">Value</th><th className="text-right font-normal">Owned after</th><th /></tr></thead>
            <tbody>{rows.map((x, i) => (
              <tr key={i} className={cn('border-t border-border-subtle', x.code === 'P' && 'bg-green/10', x.code === 'S' && 'bg-red/5')}>
                <td className="px-2 py-0.5 font-mono text-text-secondary">{x.date}</td><td className="text-text-primary">{x.insider}</td><td className="text-text-tertiary">{x.role}</td>
                <td className={x.code === 'P' ? 'text-green' : x.code === 'S' ? 'text-red' : 'text-text-secondary'}>{x.type}</td>
                <td className="text-right font-mono">{x.shares != null ? x.shares.toLocaleString() : '—'}</td><td className="text-right font-mono">{x.price ? fmtPrice(x.price) : '—'}</td>
                <td className="text-right font-mono">{x.value ? `$${fmtBig(x.value)}` : '—'}</td><td className="text-right font-mono text-text-tertiary">{x.owned_after != null ? fmtBig(x.owned_after) : '—'}</td>
                <td className="px-2"><a href={x.url} target="_blank" rel="noreferrer noopener" className="text-text-tertiary hover:text-bloomberg"><ExternalLink className="w-3 h-3" /></a></td></tr>))}</tbody>
          </table>
        </div>
        <div className="text-[10px] text-text-tertiary">{d.note} Source: {d.source}.</div>
      </div>);
  }}</Frame>;
}

// ── 13F ─────────────────────────────────────────────────────────────────────
function Holdings13F({ d, onOpen }: { d: F13Response; onOpen: (s: string) => void }) {
  const CHG: Record<string, string> = { new: 'text-green', added: 'text-green', reduced: 'text-red', unchanged: 'text-text-tertiary' };
  const ranked = useMemo(() => d.holdings.map((h, i) => ({ ...h, rank: i + 1 })), [d]);
  const { rows, th } = useSort(ranked);
  const top = Math.max(d.holdings[0]?.weight ?? 0, 0.01);
  return (
    <div className="border border-border overflow-x-auto max-h-[520px] overflow-y-auto">
      <table className="w-full text-xs">
        <thead className="sticky top-0 bg-surface-1"><tr className="text-[10px] uppercase text-text-tertiary">
          {th('rank', '#', 'text-left px-2 py-1', false)}{th('issuer', 'Holding', 'text-left', false)}{th('ticker', 'Ticker', 'text-left', false)}
          {th('value', 'Value', 'text-right')}{th('weight', 'Weight')}{th('shares', 'Shares', 'text-right')}{th('shares_change_pct', 'Change q/q', 'text-right px-2')}</tr></thead>
        <tbody>{rows.map((h) => (
          <tr key={h.cusip + (h.put_call ?? '')} className="border-t border-border-subtle hover:bg-surface-3">
            <td className="px-2 text-text-tertiary">{h.rank}</td><td className="text-text-primary">{h.issuer}{h.put_call ? <span className="text-amber"> ({h.put_call})</span> : ''}</td>
            <td>{h.ticker ? <button onClick={() => onOpen(h.ticker)} className="font-mono text-bloomberg hover:underline">{h.ticker}</button> : <span className="font-mono text-text-tertiary">{h.cusip}</span>}</td>
            <td className="text-right font-mono">${fmtBig(h.value)}</td>
            <td className="px-2 w-36"><div className="h-1.5 bg-surface-3"><div className="h-full bg-bloomberg" style={{ width: `${Math.min(100, h.weight * 100 / top)}%` }} /></div>
              <div className="text-[10px] text-right font-mono text-text-secondary">{pc(h.weight)}</div></td>
            <td className="text-right font-mono">{fmtBig(h.shares)}</td>
            <td className={cn('text-right px-2', CHG[h.change])}>{h.change === 'new' ? 'NEW' : h.change === 'unchanged' ? '—' : `${h.change} ${sgn((h.shares_change_pct ?? 0) * 100, 0, '%')}`}</td></tr>))}</tbody>
      </table>
    </div>
  );
}

export function ThirteenFView({ onOpen }: { onOpen: (s: string) => void }) {
  const [cik, setCik] = useState('0001067983');
  return <Frame<F13Response> url={`/api/v1/mkt/13f?cik=${cik}`} label="Reading 13F filings from SEC EDGAR…">{(d) => (
    <div className="space-y-3">
      <div className="mkt-controls flex flex-wrap items-center gap-2 text-xs">
        <select value={cik} onChange={(e) => setCik(e.target.value)} className="bg-surface-1 border border-border px-2 py-1 text-text-primary">
          {d.managers.map((m) => <option key={m.cik} value={m.cik}>{m.name}</option>)}</select>
        <span className="text-text-tertiary">{d.filer} · quarter to {d.period} · filed {d.filed}{d.previous_period ? ` · vs ${d.previous_period}` : ''}</span>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Reported value" value={`$${fmtBig(d.total_value)}`} sub="US-listed long positions" />
        <Stat label="Positions" value={d.positions} />
        <Stat label="New / added" value={`${d.holdings.filter((h) => h.change === 'new').length} / ${d.holdings.filter((h) => h.change === 'added').length}`} tone="up" />
        <Stat label="Reduced / sold out" value={`${d.holdings.filter((h) => h.change === 'reduced').length} / ${d.sold_out.length}`} tone="down" />
      </div>
      <Holdings13F d={d} onOpen={onOpen} />
      {d.sold_out.length > 0 && <div className="text-xs text-red">Sold out: {d.sold_out.map((s) => s.issuer).join(', ')}</div>}
      <div className="text-[10px] text-text-tertiary">{d.note} Source: {d.source}.</div>
    </div>)}</Frame>;
}
