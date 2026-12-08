/**
 * FactorExposureSection — Phase 2 factor risk model.
 *
 * Shows the portfolio's OLS factor loadings (betas to equity and long-short size/value/
 * momentum/rates/credit/commodity/USD/vol) with a toggle between raw exposure and each
 * factor's contribution to portfolio volatility, plus a per-position breakdown. Reads
 * /api/v1/risk/factor-exposure, which is computed against the ingested positions.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { Activity, RefreshCw } from 'lucide-react';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { Unavailable } from '@/components/ui/Unavailable';

interface FactorRow {
  factor: string; label: string; proxy: string;
  exposure: number; factor_vol_annual: number; contribution_to_vol: number;
}
interface PositionRow {
  symbol: string; book: string; net_weight: number; r_squared: number;
  loadings: Record<string, number>; estimated: boolean;
}
interface Resp {
  available: boolean; reason?: string; book?: string;
  factors: FactorRow[]; positions?: PositionRow[]; observations?: number; computed_at?: string;
}

export function FactorExposureSection() {
  const [data, setData] = useState<Resp | null>(null);
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState<'exposure' | 'vol'>('exposure');
  const theme = useChartTheme();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await fetch('/api/v1/risk/factor-exposure');
      setData(r.ok ? await r.json() : { available: false, reason: `HTTP ${r.status}`, factors: [] });
    } catch (e) {
      setData({ available: false, reason: errorMessage(e) || 'failed', factors: [] });
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const factors = useMemo(() => data?.factors ?? [], [data?.factors]);
  const factorOption = useMemo<EChartsCoreOption | null>(() => {
    if (!factors.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 54, top: 8, bottom: 18, containLabel: true },
      toolbox: { show: false },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        valueFormatter: (v: unknown) => (mode === 'vol' ? `${v}%` : `${v}`),
      },
      xAxis: {
        ...ax,
        type: 'value',
        axisLabel: { formatter: mode === 'vol' ? '{value}%' : '{value}', color: theme.mutedText, fontSize: 10 },
      },
      yAxis: { ...ax, type: 'category', inverse: true, data: factors.map((f) => f.label), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        name: mode === 'exposure' ? 'Factor Beta' : 'Vol Share %',
        type: 'bar',
        barMaxWidth: 16,
        data: factors.map((f) => {
          const val = mode === 'exposure' ? Number(fixedDp(f.exposure, 2)) : Number(fixedDp(f.contribution_to_vol * 100, 1));
          return {
            value: val,
            itemStyle: {
              borderRadius: val >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
              color: val >= 0 ? alpha(theme.green, 0.82) : alpha(theme.red, 0.82),
            },
          };
        }),
        label: {
          show: true,
          position: 'right',
          formatter: (p: { value?: unknown }) => {
            const n = Number(p.value ?? 0);
            return mode === 'vol' ? `${fixedDp(n, 0)}%` : `${n >= 0 ? '+' : ''}${fixedDp(n, 2)}`;
          },
          fontSize: 10,
          fontFamily: theme.mono,
          color: theme.textStrong,
        },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.borderStrong }, label: { show: false }, data: [{ xAxis: 0 }] },
      }],
    };
  }, [factors, mode, theme]);

  return (
    <div id="factor-exposure" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><Activity className="w-3 h-3" /></span>
          <h2 className="section-title">Factor Exposure</h2>
          {data?.available && <span className="section-meta">{data.observations} obs · {data.book}</span>}
        </div>
        <div className="flex items-center gap-2">
          <div className="flex border border-border-subtle text-2xs">
            <button onClick={() => setMode('exposure')}
              className={`px-2 py-0.5 ${mode === 'exposure' ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary'}`}>Exposure</button>
            <button onClick={() => setMode('vol')}
              className={`px-2 py-0.5 ${mode === 'vol' ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary'}`}>Vol Contribution</button>
          </div>
          <button onClick={load} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {loading && !data && (
        <div className="p-6 text-center text-sm text-text-secondary">Estimating factor loadings…</div>
      )}

      {data && !data.available && (
        <Unavailable reason={data.reason} fallback="Factor exposure unavailable." measures="Factor exposure" />
      )}

      {data?.available && (
        <div className="space-y-3">
          {/* Factor ECharts diverging chart */}
          <div className="rounded-xl p-3 bg-surface-1 border border-border space-y-2 shadow-sm">
            {factorOption && (
              <EChart
                height={Math.max(185, factors.length * 26 + 26)}
                ariaLabel={mode === 'exposure' ? 'Portfolio factor beta exposures' : 'Factor volatility contribution'}
                option={factorOption}
              />
            )}
            <div className="text-2xs text-text-tertiary pt-1 border-t border-border-subtle">
              {mode === 'exposure'
                ? 'Portfolio beta to each factor (net-weighted OLS loadings, 1y daily returns). Equity and rates are total betas; other factors are orthogonalized to them, so they measure exposure beyond market and duration. %/σ = impact of a one-standard-deviation annual factor move.'
                : 'Share of systematic variance by factor (Euler decomposition with the full factor covariance; negative = hedging).'}
            </div>
          </div>

          {/* Per-position breakdown */}
          {data.positions && data.positions.length > 0 && (
            <div className="border border-border bg-surface-1 overflow-x-auto">
              <div className="px-3 py-1.5 border-b border-border-subtle bg-surface-2 text-2xs text-text-tertiary uppercase tracking-wider">
                Per-Position Loadings
              </div>
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border-subtle text-2xs text-text-tertiary uppercase">
                    <th className="text-left py-2 px-3 font-medium">Symbol</th>
                    <th className="text-right py-2 px-3 font-medium">Net W</th>
                    <th className="text-right py-2 px-3 font-medium">R²</th>
                    <th className="text-right py-2 px-3 font-medium">Equity β</th>
                    <th className="text-right py-2 px-3 font-medium">Rates β</th>
                    <th className="text-right py-2 px-3 font-medium">Credit β</th>
                  </tr>
                </thead>
                <tbody>
                  {data.positions.map((p) => (
                    <tr key={p.symbol} className="border-b border-border-subtle last:border-0">
                      <td className="py-2 px-3 text-sm text-text-primary">{p.symbol}
                        {!p.estimated && <span className="ml-1 text-2xs text-amber">no fit</span>}</td>
                      <td className={`py-2 px-3 text-right font-mono text-xs ${p.net_weight >= 0 ? 'text-green' : 'text-red'}`}>{fixedDp((p.net_weight * 100), 1)}%</td>
                      <td className="py-2 px-3 text-right font-mono text-xs text-text-secondary">{fixedDp(p.r_squared, 2)}</td>
                      <td className="py-2 px-3 text-right font-mono text-xs text-text-primary">{fixedDp(p.loadings.equity, 2) ?? '—'}</td>
                      <td className="py-2 px-3 text-right font-mono text-xs text-text-primary">{fixedDp(p.loadings.rates, 2) ?? '—'}</td>
                      <td className="py-2 px-3 text-right font-mono text-xs text-text-primary">{fixedDp(p.loadings.credit, 2) ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
