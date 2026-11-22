/**
 * Historical replay — a separate simulated account and clock (api/oms/replay.py). Only bars up to the replay cursor
 * are drawn or sent to decisions; orders fill from the next bar under the documented fill model; when a stop and a
 * target share one bar the stop is assumed first and the fill is flagged ambiguous. Never touches the fund's books.
 */
import { useMemo, useState } from 'react';
import { compareSchedules } from './scheduleComparison';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { EChart } from '@/components/charts/EChart';
import { axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import type { ReplaySession } from '@/types/oms';

const input = 'bg-surface-2 border border-border px-2 py-0.5 text-xs font-mono';

export function ReplayPanel({ symbol }: { symbol: string }) {
  const [s, setS] = useState<ReplaySession | null>(null);
  const [intraday, setIntraday] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [cfg, setCfg] = useState({ period: '2y', half_spread_bps: '2', slippage_bps: '1', fee_bps: '0.5', cash: '100000' });
  const [ord, setOrd] = useState({ side: 'BUY', quantity: '100', type: 'market', price: '', take_profit: '', stop_loss: '' });
  const t = useChartTheme();
  const run = async (fn: () => Promise<unknown>) => { setErr(null); try { setS((await fn()) as ReplaySession); } catch (e) { setErr((e as Error).message); } };
  const start = () => run(() => apiCall('/api/v1/replay', 'POST', { symbol, interval: intraday ? '5m' : '1d', period: intraday ? '5d' : cfg.period, cash: Number(cfg.cash),
    half_spread_bps: Number(cfg.half_spread_bps), slippage_bps: Number(cfg.slippage_bps), fee_bps: Number(cfg.fee_bps) }));
  const actOn = (body: Record<string, unknown>) => run(() => apiCall(`/api/v1/replay/${s?.id}/act`, 'POST', body));
  const place = () => {
    const n = (x: string) => (x.trim() ? Number(x) : undefined);
    actOn({ a: 'place', side: ord.side, quantity: Number(ord.quantity), type: ord.type, limit: ord.type === 'limit' ? n(ord.price) : undefined,
      stop: ord.type === 'stop' ? n(ord.price) : undefined, take_profit: n(ord.take_profit), stop_loss: n(ord.stop_loss) });
  };
  const option = useMemo(() => {
    if (!s) return null;
    const bars = s.visible_bars;
    const ax = axisStyle(t);
    const fills = s.state.fills.map((f) => ({ coord: [f.bar, f.price], value: f.side[0], itemStyle: { color: f.ambiguous ? '#d55181' : f.side === 'BUY' ? '#22c55e' : '#ef4444' } }));
    return { animation: false, grid: { left: 6, right: 56, top: 6, bottom: 24 }, tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: bars.map((b) => b.t), ...ax }, yAxis: { type: 'value', scale: true, position: 'right', ...ax },
      series: [{ type: 'candlestick', data: bars.map((b) => [b.o, b.c, b.l, b.h]), markPoint: { data: fills, symbolSize: 22 } }],
      dataZoom: [{ type: 'inside', startValue: Math.max(0, bars.length - 120) }] };
  }, [s, t]);
  return (
    <div className="space-y-2 text-xs" aria-label="Replay">
      <div className="px-2 py-1 border border-amber/50 text-amber text-2xs font-mono">REPLAY · simulated account and clock · historical {s ? (s.adjusted ? 'adjusted' : 'unadjusted') : 'adjusted daily'} bars · no orders leave this panel</div>
      {!s ? (
        <div className="flex flex-wrap items-end gap-2">
          <span className="font-mono">{symbol}</span>
          <label><input type="checkbox" checked={intraday} onChange={e => setIntraday(e.target.checked)} /> Five-minute execution study (5 days)</label>
          {(['period', 'cash', 'half_spread_bps', 'slippage_bps', 'fee_bps'] as const).map((k) => (
            <label key={k} className="flex flex-col"><span className="text-2xs text-text-tertiary">{k.replace(/_/g, ' ')}</span>
              <input aria-label={`Replay ${k}`} disabled={intraday && k === "period"} value={intraday && k === "period" ? "5d" : cfg[k]} onChange={(e) => setCfg({ ...cfg, [k]: e.target.value })} className={cn(input, 'w-24')} /></label>))}
          <button type="button" onClick={start} className="px-2 py-1 border border-bloomberg text-bloomberg">Start replay</button>
        </div>
      ) : (() => { const st = s.state; return (<>
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono">#{s.id} {s.symbol} · bar {st.cursor + 1}/{s.total_bars} · {st.bar.t}</span>
          {[1, 5, 20].map((n) => <button type="button" key={n} disabled={st.done} onClick={() => actOn({ a: 'step', n })} className="px-2 border border-border disabled:opacity-40">+{n} bar{n > 1 ? 's' : ''}</button>)}
          <button type="button" onClick={() => setS(null)} className="px-2 border border-border text-text-tertiary">New session</button>
          <span className="text-2xs text-text-tertiary">bars hash {s.bars_hash ?? '—'} · {st.policy}</span>
        </div>
        {option && <EChart option={option} height={220} ariaLabel={`${s.symbol} replay chart up to the replay cursor`} />}
        <div className="flex flex-wrap items-end gap-2">
          <select aria-label="Replay side" value={ord.side} onChange={(e) => setOrd({ ...ord, side: e.target.value })} className={input}><option>BUY</option><option>SELL</option></select>
          <input aria-label="Replay quantity" value={ord.quantity} onChange={(e) => setOrd({ ...ord, quantity: e.target.value })} className={cn(input, 'w-20')} />
          <select aria-label="Replay order type" value={ord.type} onChange={(e) => setOrd({ ...ord, type: e.target.value })} className={input}>
            <option value="market">market (next open)</option><option value="limit">limit</option><option value="stop">stop</option></select>
          {ord.type !== 'market' && <input aria-label="Replay price" placeholder="price" value={ord.price} onChange={(e) => setOrd({ ...ord, price: e.target.value })} className={cn(input, 'w-20')} />}
          <input aria-label="Replay take-profit" placeholder="TP" value={ord.take_profit} onChange={(e) => setOrd({ ...ord, take_profit: e.target.value })} className={cn(input, 'w-16')} />
          <input aria-label="Replay stop-loss" placeholder="SL" value={ord.stop_loss} onChange={(e) => setOrd({ ...ord, stop_loss: e.target.value })} className={cn(input, 'w-16')} />
          <button type="button" disabled={st.done} onClick={place} className="px-2 py-0.5 border border-bloomberg text-bloomberg disabled:opacity-40">Place replay order</button>
        </div>
        {intraday && <section className="border border-border p-2 space-y-1">
          <h3>Historical TWAP / VWAP comparison · last 30 minutes</h3>
          <p>Uses the side and whole-share quantity above, plus the limit for limit orders. Equal time slices or prior sessions’ average volume by clock time. Each slice can take up to 10% of bar volume. Missed quantity carries forward within the window.</p>
          <p>Simulated fills use the bar’s average high, low and close plus spread and slippage. Benchmarks use that same price before costs. Positive shortfall means worse execution. Fees and unfilled shares are excluded from shortfall.</p>
          {(() => {
            if (ord.type === 'stop') return <p>Select market or limit to compare schedules.</p>;
            try {
              const rows = compareSchedules(s.visible_bars, Number(ord.quantity), ord.side, Number(cfg.half_spread_bps) + Number(cfg.slippage_bps), ord.type === 'limit' ? Number(ord.price) : undefined);
              return <table className="w-full text-left"><thead><tr><th>Schedule</th><th>Filled / requested</th><th>Average fill</th><th>Benchmark</th><th>Shortfall (bp)</th></tr></thead>
                <tbody>{rows.map((row, i) => <tr key={i}><th>{i ? 'VWAP' : 'TWAP'}</th>{row ? <><td>{row.filled} / {ord.quantity}</td><td>{row.average?.toFixed(4) ?? '—'}</td><td>{row.benchmark.toFixed(4)}</td><td>{row.bps?.toFixed(2) ?? '—'}</td></> : <td colSpan={4}>Insufficient prior-session volume history</td>}</tr>)}</tbody></table>;
            } catch (e) { return <p>{(e as Error).message}</p>; }
          })()}
        </section>}
        <div className="grid grid-cols-3 md:grid-cols-7 gap-1 font-mono text-2xs">
          {[['Equity', st.equity], ['Cash', st.cash], ['Position', st.position], ['Avg', st.avg_cost], ['Realised', st.realized], ['Unrealised', st.unrealized], ['Fees', st.fees]].map(([k, v]) => (
            <div key={k} className="p-1 bg-surface-2 border border-border-subtle"><div className="text-text-tertiary">{k}</div>{Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}</div>))}
        </div>
        <table className="w-full text-2xs"><thead><tr className="text-text-tertiary text-left"><th>#</th><th>Order</th><th>State</th><th>Fill</th><th>Note</th><th /></tr></thead>
          <tbody>{st.orders.slice().reverse().map((o) => (
            <tr key={o.id} className={cn('border-t border-border-subtle', o.ambiguous && 'text-red')}>
              <td>{o.id}</td><td>{o.role} {o.side} {o.quantity} {o.type}{o.limit ? ` L${o.limit}` : ''}{o.stop ? ` S${o.stop}` : ''}</td><td>{o.state}</td>
              <td>{o.fill_price != null ? `${fixedDp(Number(o.fill_price), 4)} @ bar ${(o.filled_at ?? 0) + 1}` : '—'}</td><td>{o.ambiguous ? 'AMBIGUOUS — ' : ''}{o.note}</td>
              <td>{o.state === 'working' && <button type="button" onClick={() => actOn({ a: 'cancel', id: o.id })} className="underline">cancel</button>}</td>
            </tr>))}</tbody></table>
      </>); })()}
      {err && <div className="text-red" role="alert">{err}</div>}
    </div>
  );
}
