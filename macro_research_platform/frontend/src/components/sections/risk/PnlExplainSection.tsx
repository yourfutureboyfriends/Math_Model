/**
 * Today's P&L explained — why the fund made or lost money today, refreshed through the day: the total in currency and
 * basis points of NAV, split into market (beta to SPY), sector (beta to the sector's SPDR ETF over SPY), stock-specific
 * and currency; by book, asset class and sector; and every position with its legs. Backend: /api/v1/fund/pnl-explain.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { type PnlResponse, bps, money, waterfall } from './PnlExplain.lib';

const tone = (v?: number | null) => (v == null ? '' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : '');
const pc = (v?: number | null) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${fixedDp(v * 100, 2)}%`);

function Breakdown({ title, data }: { title: string; data?: Record<string, number> }) {
  const entries = Object.entries(data ?? {});
  const max = Math.max(1, ...entries.map(([, v]) => Math.abs(v)));
  return (
    <div className="bg-surface-1 border border-border p-2">
      <div className="text-2xs uppercase tracking-wider text-text-tertiary mb-1">{title}</div>
      {entries.length ? entries.map(([k, v]) => <div key={k} className="flex items-center gap-2 text-xs py-0.5">
        <span className="w-28 truncate text-text-secondary" title={k}>{k}</span>
        <div className="flex-1 h-1.5 bg-surface-3 relative"><div className={cn('absolute top-0 bottom-0', v >= 0 ? 'bg-green left-1/2' : 'bg-red right-1/2')}
          style={{ width: `${(Math.abs(v) / max) * 50}%` }} /></div>
        <span className={cn('w-20 text-right font-mono', tone(v))}>{money(v)}</span></div>) : <div className="text-2xs text-text-tertiary">—</div>}
    </div>
  );
}

export function PnlExplainSection() {
  const [d, setD] = useState<PnlResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const theme = useChartTheme();
  const load = useCallback(async () => {
    setBusy(true);
    try { setD(await apiCall<PnlResponse>('/api/v1/fund/pnl-explain')); setErr(null); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  }, []);
  useEffect(() => {
    void load();
    const t = setInterval(() => { if (document.visibilityState === 'visible') void load(); }, 120_000);
    return () => clearInterval(t);
  }, [load]);
  const ccy = d?.base_currency ?? '';
  const legs = useMemo(() => waterfall(d?.components), [d?.components]);
  const legOption = useMemo<EChartsCoreOption | null>(() => {
    if (!legs.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 56, top: 8, bottom: 16, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => (typeof v === 'number' ? money(v) : String(v)) },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: (v: number) => money(v), color: theme.mutedText, fontSize: 10 } },
      yAxis: { ...ax, type: 'category', inverse: true, data: legs.map((l) => l.label), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        type: 'bar',
        barMaxWidth: 15,
        data: legs.map((l) => ({
          value: Number(fixedDp(l.value, 0)),
          itemStyle: { borderRadius: l.value >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4], color: l.value >= 0 ? alpha(theme.green, 0.82) : alpha(theme.red, 0.82) },
        })),
        label: { show: true, position: 'right', formatter: (p: { value?: unknown }) => money(Number(p.value ?? 0)), fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.borderStrong }, label: { show: false }, data: [{ xAxis: 0 }] },
      }],
    };
  }, [legs, theme]);
  return (
    <section id="pnl-explain" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Today&apos;s P&amp;L Explained</h2>
        <span className="text-2xs text-text-tertiary ml-2">{d?.as_of ? `as of ${new Date(d.as_of).toLocaleTimeString()} · refreshes every 2 minutes` : ''}</span>
        <button type="button" onClick={() => void load()} disabled={busy} className="ml-auto text-2xs text-text-tertiary hover:text-bloomberg">{busy ? 'refreshing…' : 'refresh'}</button></div>
      {err && <div className="text-xs text-red">{err}</div>}
      {!d && !err && <div className="text-xs text-text-tertiary">Pricing every position against its previous close…</div>}
      {d && !d.positions && <div className="text-xs text-text-tertiary border border-border p-3">{d.note}</div>}
      {d && d.positions > 0 && <div className="space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-[220px_1fr] gap-3">
          <div className="bg-surface-1 border border-border px-3 py-2">
            <div className="text-2xs uppercase tracking-wider text-text-tertiary">Today, {ccy}</div>
            <div className={cn('text-2xl font-mono', tone(d.total))}>{money(d.total)}</div>
            <div className={cn('text-xs font-mono', tone(d.total_bps))}>{bps(d.total_bps)} of NAV</div>
            <div className="text-2xs text-text-tertiary mt-1">SPY {pc(d.spy_move)} · {d.nav_basis}</div>
            {!!d.contributors?.length && <div className="text-2xs mt-1"><span className="text-text-tertiary">Helped: </span><span className="text-green">{d.contributors.join(', ')}</span></div>}
            {!!d.detractors?.length && <div className="text-2xs"><span className="text-text-tertiary">Hurt: </span><span className="text-red">{d.detractors.join(', ')}</span></div>}
          </div>
          <div className="rounded-lg bg-surface-1 border border-border p-2.5">
            <div className="text-2xs font-semibold uppercase tracking-wider text-text-tertiary mb-1">Where it came from</div>
            {legOption && <EChart height={Math.max(125, legs.length * 26 + 24)} ariaLabel="Intraday P&L factor attribution waterfall" option={legOption} />}
            <div className="mt-1.5 border-t border-border-subtle pt-1.5">
              {legs.map((l) => <div key={l.label} className="flex items-center gap-2 text-xs py-0.5">
                <span className="w-40 text-text-secondary">{l.label}</span>
                <span className={cn('w-24 text-right font-mono', tone(l.value))}>{money(l.value)}</span>
                <span className={cn('w-20 text-right font-mono text-2xs', tone(l.value))}>{bps(d.nav ? (l.value / d.nav) * 1e4 : null)}</span>
              </div>)}
            </div>
            <div className="text-2xs text-text-tertiary mt-1">Market = beta to SPY × SPY&apos;s move; sector = beta to the sector&apos;s SPDR ETF × its move over SPY; specific = the rest (the stock&apos;s own news).</div>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <Breakdown title="By book" data={d.by_book} /><Breakdown title="By asset class" data={d.by_asset_class} /><Breakdown title="By sector" data={d.by_sector} />
        </div>
        <div className="bg-surface-1 border border-border overflow-x-auto">
          <table className="w-full text-xs font-mono">
            <thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal px-2 py-1">Position</th><th className="text-right font-normal">Move</th>
              <th className="text-right font-normal">P&amp;L</th><th className="text-right font-normal">bp</th><th className="text-right font-normal">Market</th>
              <th className="text-right font-normal">Sector</th><th className="text-right font-normal">Specific</th><th className="text-right font-normal">FX</th>
              <th className="text-right font-normal pr-2">β mkt / sec</th></tr></thead>
            <tbody>{d.rows.map((r) => <tr key={`${r.symbol}-${r.book}`} className="border-t border-border-subtle">
              <td className="px-2 py-1"><span className="text-bloomberg">{r.symbol}</span> <span className="font-sans text-2xs text-text-tertiary">{r.book}{r.sector_etf ? ` · ${r.sector_etf}` : ''}{r.opened_today ? ' · opened today' : ''}</span>
                {r.backup_price && <span className="font-sans text-2xs text-amber" title={r.quote_source}> · backup price</span>}</td>
              {r.priced ? <>
                <td className={cn('text-right', tone(r.move))}>{pc(r.move)}</td><td className={cn('text-right', tone(r.pnl))}>{money(r.pnl)}</td>
                <td className={cn('text-right', tone(r.pnl_bps))}>{bps(r.pnl_bps)}</td><td className="text-right">{money(r.market)}</td>
                <td className="text-right">{money(r.sector)}</td><td className="text-right">{money(r.specific)}</td><td className="text-right">{r.fx_pnl ? money(r.fx_pnl) : '—'}</td>
                <td className="text-right pr-2">{r.beta_market == null ? '—' : fixedDp(r.beta_market, 2)}{r.beta_sector != null ? ` / ${fixedDp(r.beta_sector, 2)}` : ''}</td>
              </> : <td colSpan={8} className="font-sans text-text-tertiary">{r.reason}</td>}
            </tr>)}</tbody>
          </table>
        </div>
        {!!d.notes?.length && <ul className="text-2xs text-amber list-disc pl-4">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        <div className="text-2xs text-text-tertiary">{d.method}</div>
      </div>}
    </section>
  );
}
