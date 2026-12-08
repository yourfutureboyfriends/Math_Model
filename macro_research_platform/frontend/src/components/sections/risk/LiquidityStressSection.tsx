/**
 * Liquidity Stress Test — could the fund meet plausible redemptions by selling its assets within the dealing horizon,
 * normally and when trading volume halves? Assets sell at 20% of daily volume; scenarios are the largest investors
 * leaving and flat 10% / 25% of NAV. Compliance records each run with its conclusion (the documented test).
 * PM and compliance only (the scenarios name investors). Backend: /api/v1/risk/liquidity-stress (api/liquidity_stress.py).
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Bucket = { days: number; value: number; pct_nav: number | null };
type Profile = { buckets: Record<string, Bucket>; positions: { symbol: string; market_value: number; days_to_sell: number | null }[];
  unknown_volume: string[]; shorts: string[]; cash: number };
type Scenario = { name: string; share: number; amount: number; coverage_normal: number | null; coverage_stressed: number | null;
  status: 'OK' | 'WARN' | 'FAIL' | 'N/A' };
type Result = { nav: number; horizon_days: number; participation: number; stress_volume: number; normal: Profile; stressed: Profile;
  scenarios: Scenario[]; overall: string; investors: number; paper: boolean; thresholds: { ok: number; warn: number };
  history: { id: number; run_at: string; recorded_by: string; overall: string; note: string }[] };

const STATUS: Record<string, string> = { OK: 'text-green border-green/50', WARN: 'text-amber border-amber/50', FAIL: 'text-red border-red/50', 'N/A': 'text-text-tertiary border-border' };
const pct = (v: number | null | undefined) => (v == null ? '—' : `${(v * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`);
const amt = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: 0 }));
const times = (v: number | null) => (v == null ? '—' : `${v.toLocaleString('en-US', { maximumFractionDigits: 2 })}×`);

export function LiquidityStressSection() {
  const { user } = useAuth();
  const compliance = user?.role === 'risk' || user?.role === 'admin';
  const [d, setD] = useState<Result | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const [denied, setDenied] = useState(false);
  const theme = useChartTheme();
  const ladderOption = useMemo<EChartsCoreOption | null>(() => {
    if (!d) return null;
    const keys = Object.keys(d.normal.buckets);
    if (!keys.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 44, right: 16, top: 28, bottom: 24 },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}% NAV` },
      xAxis: { ...ax, type: 'category', data: keys, splitLine: { show: false } },
      yAxis: { ...ax, type: 'value', min: 0, max: 100, axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      series: [
        {
          name: 'Normal Market',
          type: 'bar',
          barMaxWidth: 22,
          itemStyle: { color: alpha(theme.series[0], 0.85), borderRadius: [4, 4, 0, 0] },
          data: keys.map((k) => Number(fixedDp((d.normal.buckets[k]?.pct_nav ?? 0) * 100, 1))),
        },
        {
          name: 'Stressed Volume',
          type: 'bar',
          barMaxWidth: 22,
          itemStyle: { color: alpha(theme.amber, 0.85), borderRadius: [4, 4, 0, 0] },
          data: keys.map((k) => Number(fixedDp((d.stressed.buckets[k]?.pct_nav ?? 0) * 100, 1))),
        },
      ],
    };
  }, [d, theme]);
  const load = useCallback(() => apiCall<Result>('/api/v1/risk/liquidity-stress').then((r) => { setD(r); setErr(null); }).catch((e) => {
    const m = errorMessage(e);
    if (/cannot do this|read-only|forbidden/i.test(m)) setDenied(true); else setErr(m);
  }), []);
  useEffect(() => { void load(); }, [load]);
  const record = async () => {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await apiCall<{ overall: string }>('/api/v1/risk/liquidity-stress/record', 'POST', { note: note.trim() });
      setNote(''); setMsg(`Run recorded (${r.overall}).`); await load();
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  return (
    <section id="liquidity-stress" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Liquidity Stress Test</h2>
        <span className="text-2xs text-text-tertiary ml-2">Could the fund meet redemptions by selling its assets in time?</span>
        {d && <span className={cn('ml-auto px-2 py-0.5 border font-mono text-2xs', STATUS[d.overall])}>{d.overall}</span>}</div>
      {denied && <div className="text-xs text-text-tertiary">Only the PM and compliance see the stress test (it names the largest investors).</div>}
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {!d && !err && !denied && <div className="text-xs text-text-tertiary">Running the test…</div>}
      {d && <>
        {d.paper && <div className="text-2xs text-amber mb-2">Paper phase: the book and the investor register are a rehearsal.</div>}
        <div className="text-2xs uppercase tracking-wider text-text-tertiary">Assets: share of NAV ({amt(d.nav)}) raised within</div>
        {ladderOption && (
          <div className="my-2 rounded-xl border border-border bg-surface-1 p-2.5 shadow-sm">
            <EChart height={175} ariaLabel="Normal versus stressed asset liquidation ladder" option={ladderOption} />
          </div>
        )}
        <table className="w-full text-xs mb-2"><thead><tr className="text-text-tertiary text-2xs text-left"><th />
          {Object.keys(d.normal.buckets).map((k) => <th key={k} className="text-right">{k}</th>)}</tr></thead>
          <tbody>{([['Normal market', d.normal], [`Volume cut to ${pct(d.stress_volume)}`, d.stressed]] as [string, Profile][]).map(([label, p]) =>
            <tr key={label} className="border-t border-border-subtle"><td>{label}</td>
              {Object.entries(p.buckets).map(([k, b]) => <td key={k} className="text-right font-mono">{pct(b.pct_nav)}</td>)}</tr>)}</tbody></table>
        {!!d.stressed.unknown_volume.length && <div className="text-2xs text-amber">No volume data, counted as unsellable: {d.stressed.unknown_volume.join(', ')}</div>}
        {!!d.stressed.shorts.length && <div className="text-2xs text-text-tertiary">Short positions are not a source of cash: {d.stressed.shorts.join(', ')}</div>}
        <div className="text-2xs uppercase tracking-wider text-text-tertiary mt-2">Redemptions within {d.horizon_days} trading days (monthly dealing)</div>
        <table className="w-full text-xs"><thead><tr className="text-text-tertiary text-2xs text-left"><th>Scenario</th><th className="text-right">Amount</th>
          <th className="text-right">Covered, normal</th><th className="text-right">Covered, stressed</th><th /></tr></thead>
          <tbody>{d.scenarios.map((s) => <tr key={s.name} className="border-t border-border-subtle"><td>{s.name}</td>
            <td className="text-right font-mono">{amt(s.amount)} <span className="text-text-tertiary">({pct(s.share)})</span></td>
            <td className="text-right font-mono">{times(s.coverage_normal)}</td><td className="text-right font-mono">{times(s.coverage_stressed)}</td>
            <td className="text-right"><span className={cn('px-1 border text-2xs font-mono', STATUS[s.status])}>{s.status}</span></td></tr>)}</tbody></table>
        {!d.investors && <div className="text-2xs text-text-tertiary">No investors in the register yet: only the flat scenarios are run.</div>}
        {!!d.stressed.positions.length && <div className="text-2xs text-text-tertiary mt-1">Slowest to sell (stressed): {d.stressed.positions.slice(0, 5)
          .map((p) => `${p.symbol} ${p.days_to_sell == null ? 'no volume' : p.days_to_sell < 0.1 ? 'under 0.1 days'
            : `${p.days_to_sell.toLocaleString('en-US', { maximumFractionDigits: 1 })} days`}`).join(' · ')}</div>}
        {compliance && <div className="flex gap-1 mt-2">
          <input aria-label="Stress test conclusion" className="flex-1 bg-surface-1 border border-border px-2 py-1 text-xs"
            placeholder="Conclusion: can the fund meet these redemptions? Anything to act on?" value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" className="px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40" disabled={busy || !note.trim()}
            onClick={() => void record()}>Record this run</button></div>}
        {!!d.history.length && <div className="mt-2 space-y-0.5">
          <div className="text-2xs uppercase tracking-wider text-text-tertiary">Recorded runs</div>
          {d.history.map((h) => <div key={h.id} className="text-2xs"><span className={cn('px-1 border font-mono mr-1', STATUS[h.overall])}>{h.overall}</span>
            {h.run_at.slice(0, 10)} · {h.recorded_by}: {h.note}</div>)}</div>}
        <p className="text-2xs text-text-tertiary mt-2">Each position sells at {pct(d.participation)} of its average daily volume; cash is available at once.
          Coverage is what the fund raises within the dealing horizon divided by the redemption: OK at {d.thresholds.ok}× or more in the stressed market,
          WARN from {d.thresholds.warn}×, FAIL below. Record a run at least once a year and whenever the book or the investors change materially.</p>
      </>}
    </section>
  );
}
