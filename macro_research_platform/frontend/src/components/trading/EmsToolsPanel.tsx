// Institutional Multi-Asset EMS Workbench Tab:
//   - AlgoSpec Validator & FIX Tag Generator (TWAP, VWAP, POV, IS)
//   - Fail-Closed Reg SHO Short-Sale Locate Check
//   - Multi-Book Pro-Rata / Priority Block Fill Allocator
//   - Intraday Execution TCA (Arrival, Interval VWAP/TWAP, Implementation Shortfall & Markouts)
import { useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';

const inp = 'rounded-md bg-surface-2 border border-border px-2 py-1 text-xs font-mono text-text-primary w-24';
const btn = 'rounded-md px-2.5 py-1 text-xs font-mono border border-bloomberg text-bloomberg hover:bg-bloomberg/10 transition-colors';

export function EmsToolsPanel({ symbol = 'SPY' }: { symbol?: string }) {
  const [err, setErr] = useState<string | null>(null);
  const theme = useChartTheme();

  // 1. Algo validator
  const [algo, setAlgo] = useState('POV');
  const [part, setPart] = useState('0.10');
  const [urgency, setUrgency] = useState('neutral');
  const [algoOut, setAlgoOut] = useState<{ valid: boolean; errors: string[]; fix_tags?: Record<string, unknown> } | null>(null);

  // 2. Short locate
  const [locSym, setLocSym] = useState(symbol);
  useEffect(() => { setLocSym(symbol); }, [symbol]);
  const [locQty, setLocQty] = useState('500');
  const [locCur, setLocCur] = useState('0');
  const [locOut, setLocOut] = useState<{ required: boolean; approved: boolean; reason?: string | null; locate_id?: string | null } | null>(null);

  // 3. Block allocate
  const [blkQty, setBlkQty] = useState('1000');
  const [blkPx, setBlkPx] = useState('100.25');
  const [blkMethod, setBlkMethod] = useState<'pro_rata' | 'priority'>('pro_rata');
  const [blkOut, setBlkOut] = useState<{ allocated_total: number; allocations: Record<string, { quantity: number; notional: number }> } | null>(null);

  // 4. Intraday TCA
  const [tcaSide, setTcaSide] = useState<'BUY' | 'SELL'>('BUY');
  const [tcaFill, setTcaFill] = useState('100.12');
  const [tcaArr, setTcaArr] = useState('100.00');
  const [tcaVwap, setTcaVwap] = useState('100.05');
  const [tcaQty, setTcaQty] = useState('1000');
  const [tcaOut, setTcaOut] = useState<{ arrival_slippage_bps: number | null; vwap_slippage_bps: number | null; implementation_shortfall_bps: number; notional: number } | null>(null);

  const runAlgo = async () => {
    setErr(null);
    try {
      setAlgoOut(await apiCall('/api/v1/oms/algo-validate', 'POST', {
        algorithm: algo,
        max_participation: algo === 'POV' || Number(part) > 0 ? Number(part) : undefined,
        urgency,
      }));
    } catch (e) { setErr(errorMessage(e)); }
  };

  const runLocate = async () => {
    setErr(null);
    try {
      setLocOut(await apiCall('/api/v1/oms/short-locate', 'POST', {
        symbol: locSym.trim().toUpperCase() || symbol,
        side: 'SELL',
        quantity: Number(locQty) || 100,
        current_qty: Number(locCur) || 0,
        asset_class: 'equity',
      }));
    } catch (e) { setErr(errorMessage(e)); }
  };

  const runBlock = async () => {
    setErr(null);
    try {
      setBlkOut(await apiCall('/api/v1/oms/block-allocate', 'POST', {
        filled_qty: Number(blkQty) || 1000,
        avg_fill_price: Number(blkPx) || 100,
        method: blkMethod,
        book_targets: { Macro: 600, Tactical: 300, Hedge: 100 },
      }));
    } catch (e) { setErr(errorMessage(e)); }
  };

  const runTca = async () => {
    setErr(null);
    try {
      setTcaOut(await apiCall('/api/v1/oms/tca-analyze', 'POST', {
        side: tcaSide,
        fill_price: Number(tcaFill) || 100,
        arrival_price: Number(tcaArr) || 100,
        interval_vwap: Number(tcaVwap) || 100,
        quantity: Number(tcaQty) || 1000,
        explicit_fees: 25,
      }));
    } catch (e) { setErr(errorMessage(e)); }
  };

  const blkChart = useMemo<EChartsCoreOption | null>(() => {
    if (!blkOut) return null;
    const entries = Object.entries(blkOut.allocations);
    if (!entries.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 44, top: 8, bottom: 16, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { ...ax, type: 'value' },
      yAxis: { ...ax, type: 'category', inverse: true, data: entries.map(([k]) => k), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        name: 'Shares',
        type: 'bar',
        barMaxWidth: 14,
        data: entries.map(([, v], i) => ({ value: v.quantity, itemStyle: { borderRadius: [0, 4, 4, 0], color: theme.series[i % theme.series.length] } })),
        label: { show: true, position: 'right', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
      }],
    };
  }, [blkOut, theme]);

  const tcaChart = useMemo<EChartsCoreOption | null>(() => {
    if (!tcaOut) return null;
    const items = [
      { label: 'Arrival Slip', val: tcaOut.arrival_slippage_bps ?? 0 },
      { label: 'VWAP Slip', val: tcaOut.vwap_slippage_bps ?? 0 },
      { label: 'Impl Shortfall', val: tcaOut.implementation_shortfall_bps },
    ];
    const ax = axisStyle(theme);
    return {
      grid: { left: 42, right: 16, top: 18, bottom: 24 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v} bp` },
      xAxis: { ...ax, type: 'category', data: items.map((x) => x.label), splitLine: { show: false } },
      yAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}bp', color: theme.mutedText, fontSize: 10 } },
      series: [{
        type: 'bar',
        barMaxWidth: 28,
        data: items.map((x) => ({
          value: Number(fixedDp(x.val, 2)),
          itemStyle: { borderRadius: x.val >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4], color: x.val <= 0 ? alpha(theme.green, 0.82) : alpha(theme.amber, 0.85) },
        })),
        label: { show: true, position: 'top', formatter: '{c}bp', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
      }],
    };
  }, [tcaOut, theme]);

  return (
    <div className="space-y-3 text-xs">
      {err && <div role="alert" className="border border-red/40 bg-red/10 px-2.5 py-1.5 font-mono text-red">{err}</div>}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {/* 1. AlgoSpec -> FIX tags */}
        <div className="border border-border bg-surface-1 p-2.5 space-y-2">
          <div className="text-2xs uppercase tracking-wide text-text-tertiary">Execution Algo &amp; FIX Tag Validator</div>
          <div className="flex flex-wrap gap-2 items-end">
            <label className="flex flex-col text-2xs text-text-tertiary">Algo
              <select className={inp} value={algo} onChange={(e) => setAlgo(e.target.value)}>
                {['TWAP', 'VWAP', 'POV', 'IS'].map((a) => <option key={a} value={a}>{a}</option>)}
              </select>
            </label>
            <label className="flex flex-col text-2xs text-text-tertiary">Max POV<input className={inp} value={part} onChange={(e) => setPart(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Urgency
              <select className={inp} value={urgency} onChange={(e) => setUrgency(e.target.value)}>
                {['passive', 'neutral', 'aggressive'].map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </label>
            <button type="button" className={btn} onClick={() => void runAlgo()}>Validate FIX</button>
          </div>
          {algoOut && (
            <div className="font-mono text-[11px]">
              <span className={algoOut.valid ? 'text-green' : 'text-red'}>{algoOut.valid ? 'VALID' : 'INVALID'}</span>
              {algoOut.fix_tags && <span className="ml-2 text-text-secondary">{JSON.stringify(algoOut.fix_tags)}</span>}
              {algoOut.errors.length > 0 && <div className="text-red">{algoOut.errors.join('; ')}</div>}
            </div>
          )}
        </div>

        {/* 2. Short-Sale Locate */}
        <div className="border border-border bg-surface-1 p-2.5 space-y-2">
          <div className="text-2xs uppercase tracking-wide text-text-tertiary">Reg SHO Short-Sale Locate Check (Fail-Closed)</div>
          <div className="flex flex-wrap gap-2 items-end">
            <label className="flex flex-col text-2xs text-text-tertiary">Symbol<input className={inp} value={locSym} onChange={(e) => setLocSym(e.target.value.toUpperCase())} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Sell Qty<input className={inp} value={locQty} onChange={(e) => setLocQty(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Held Qty<input className={inp} value={locCur} onChange={(e) => setLocCur(e.target.value)} /></label>
            <button type="button" className={btn} onClick={() => void runLocate()}>Verify Locate</button>
          </div>
          {locOut && (
            <div className="font-mono text-[11px]">
              Status: <b className={locOut.approved ? 'text-green' : 'text-amber'}>{locOut.approved ? 'APPROVED' : 'BLOCKED (FAIL-CLOSED)'}</b>
              {locOut.reason && <span className="ml-2 text-text-secondary">{locOut.reason}</span>}
            </div>
          )}
        </div>

        {/* 3. Multi-Book Block Allocator */}
        <div className="border border-border bg-surface-1 p-2.5 space-y-2">
          <div className="text-2xs uppercase tracking-wide text-text-tertiary">Multi-Book Block Fill Allocator (Macro 60 / Tactical 30 / Hedge 10)</div>
          <div className="flex flex-wrap gap-2 items-end">
            <label className="flex flex-col text-2xs text-text-tertiary">Filled Qty<input className={inp} value={blkQty} onChange={(e) => setBlkQty(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Avg Price<input className={inp} value={blkPx} onChange={(e) => setBlkPx(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Method
              <select className={inp} value={blkMethod} onChange={(e) => setBlkMethod(e.target.value as 'pro_rata' | 'priority')}>
                <option value="pro_rata">Pro-Rata</option>
                <option value="priority">Priority</option>
              </select>
            </label>
            <button type="button" className={btn} onClick={() => void runBlock()}>Allocate Block</button>
          </div>
          {blkOut && (
            <div className="space-y-1.5">
              <div className="font-mono text-[11px] text-text-secondary">
                Allocated {blkOut.allocated_total}: {Object.entries(blkOut.allocations).map(([b, v]) => `${b}=${v.quantity} ($${v.notional.toLocaleString()})`).join(' · ')}
              </div>
              {blkChart && <EChart height={120} ariaLabel="Multi-book block allocation distribution" option={blkChart} />}
            </div>
          )}
        </div>

        {/* 4. Intraday TCA */}
        <div className="border border-border bg-surface-1 p-2.5 space-y-2">
          <div className="text-2xs uppercase tracking-wide text-text-tertiary">Intraday Implementation Shortfall &amp; VWAP TCA</div>
          <div className="flex flex-wrap gap-2 items-end">
            <label className="flex flex-col text-2xs text-text-tertiary">Side
              <select className={inp} value={tcaSide} onChange={(e) => setTcaSide(e.target.value as 'BUY' | 'SELL')}>
                <option value="BUY">BUY</option><option value="SELL">SELL</option>
              </select>
            </label>
            <label className="flex flex-col text-2xs text-text-tertiary">Fill<input className={inp} value={tcaFill} onChange={(e) => setTcaFill(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Arrival<input className={inp} value={tcaArr} onChange={(e) => setTcaArr(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">VWAP<input className={inp} value={tcaVwap} onChange={(e) => setTcaVwap(e.target.value)} /></label>
            <label className="flex flex-col text-2xs text-text-tertiary">Qty<input className={inp} value={tcaQty} onChange={(e) => setTcaQty(e.target.value)} /></label>
            <button type="button" className={btn} onClick={() => void runTca()}>Run TCA</button>
          </div>
          {tcaOut && (
            <div className="space-y-1.5">
              <div className="font-mono text-[11px] text-text-secondary">
                Arrival: <b>{tcaOut.arrival_slippage_bps != null ? `${fixedDp(tcaOut.arrival_slippage_bps, 2)} bp` : '—'}</b> ·
                VWAP: <b>{tcaOut.vwap_slippage_bps != null ? `${fixedDp(tcaOut.vwap_slippage_bps, 2)} bp` : '—'}</b> ·
                IS: <b className="text-bloomberg">{fixedDp(tcaOut.implementation_shortfall_bps, 2)} bp</b>
              </div>
              {tcaChart && <EChart height={135} ariaLabel="Intraday TCA slippage breakdown" option={tcaChart} />}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
