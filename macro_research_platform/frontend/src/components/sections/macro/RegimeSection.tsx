// Phase 8 — Regime Classification Section (Upgraded with Probability Distribution Chart) + Phase 1E Store Integration
// Dense panel using macroStore for live regime data

import { useMemo } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { cn } from '@/lib/utils';
import { ComputedTag } from '@/components/ui/ComputedTag';
import { SkeletonCard } from '@/components/ui';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { useMacroStore } from '@/store/macroStore';
import { fixedDp } from '@/lib/format';
import { fmtDuration, fmtProbability, fmtRegime } from '@/utils/format';
import type { RegimeData } from '@/types';
import { RegimeCrossCheck } from './RegimeCrossCheck';
import { RegimeEvidence } from './RegimeEvidence';

interface RegimeSectionProps {
  data?: RegimeData;
}

export function RegimeSection({ data: dataProp }: RegimeSectionProps) {
  const regime = useMacroStore((state) => state.regime);
  const fullRegime: RegimeData | undefined = useMacroStore((state) => state.fullDashboard?.regime);
  const data = dataProp ?? fullRegime;
  const probs = useMemo(
    () =>
      Object.entries(regime.probabilities ?? {})
        .filter((entry): entry is [string, number] => typeof entry[1] === 'number' && Number.isFinite(entry[1]))
        .sort((a, b) => b[1] - a[1]),
    [regime.probabilities],
  );
  const isLoading = useMacroStore((state) => state.meta.dataStatus === 'loading');
  const theme = useChartTheme();

  const currentRegime = regime.current || data?.current;

  const probOption = useMemo<EChartsCoreOption | null>(() => {
    if (!probs.length) return null;
    const ax = axisStyle(theme);
    const normCurrent = (currentRegime ?? '').toLowerCase();
    return {
      grid: { left: 8, right: 42, top: 8, bottom: 8, containLabel: true },
      toolbox: { show: false },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        valueFormatter: (v: unknown) => (typeof v === 'number' ? `${fixedDp(v, 1)}%` : String(v)),
      },
      xAxis: { type: 'value', min: 0, max: 100, show: false },
      yAxis: {
        type: 'category',
        inverse: true,
        data: probs.map(([k]) => fmtRegime(k)),
        ...ax,
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 14,
          data: probs.map(([k, p]) => {
            const pctVal = Number(fixedDp(p <= 1 ? p * 100 : p, 1));
            const isTop = normCurrent && k.toLowerCase().includes(normCurrent.split(' ')[0]);
            const col = k.toLowerCase().includes('goldilocks')
              ? theme.green
              : k.toLowerCase().includes('stagflation') || k.toLowerCase().includes('crisis')
                ? theme.red
                : k.toLowerCase().includes('slowdown')
                  ? theme.amber
                  : theme.series[0];
            return {
              value: pctVal,
              itemStyle: {
                borderRadius: [0, 4, 4, 0],
                color: isTop ? col : alpha(col, 0.55),
              },
            };
          }),
          label: {
            show: true,
            position: 'right',
            formatter: '{c}%',
            fontSize: 10,
            fontFamily: theme.mono,
            color: theme.textStrong,
          },
        },
      ],
    };
  }, [currentRegime, probs, theme]);

  if (isLoading && !data) {
    return (
      <div className="terminal-section">
        <div className="section-header mb-3">
          <div className="section-header-left">
            <span className="section-tag" aria-hidden />
            <h2 className="section-title">Signal Regime</h2>
          </div>
        </div>
        <SkeletonCard />
      </div>
    );
  }

  // Normalize confidence to a 0-100 percentage (handles string, null, undefined).
  const rawConfidence = regime.confidence ?? data?.confidenceScore ?? null;
  let confidence =
    typeof rawConfidence === 'number'
      ? rawConfidence
      : typeof rawConfidence === 'string'
        ? parseFloat(rawConfidence) || null
        : null;
  if (confidence !== null && confidence > 0 && confidence <= 1) {
    confidence = confidence * 100;
  }

  const duration = regime.duration ?? data?.duration;

  if (!currentRegime) {
    return (
      <div className="terminal-section">
        <div className="section-header mb-3">
          <div className="section-header-left">
            <span className="section-tag" aria-hidden />
            <h2 className="section-title">Signal Regime</h2>
          </div>
        </div>
        <div className="p-8 bg-surface-1 border border-border text-center text-text-secondary">
          No regime data available
        </div>
      </div>
    );
  }

  const getRegimeColor = (regimeName: string) => {
    const normalized = regimeName.toLowerCase();
    if (normalized.includes('goldilocks') || normalized.includes('risk-on')) return 'text-green';
    if (normalized.includes('reflation') || normalized.includes('recovery')) return 'text-blue';
    if (normalized.includes('slowdown')) return 'text-amber';
    if (normalized.includes('stagflation') || normalized.includes('risk-off')) return 'text-red';
    return 'text-text-primary';
  };

  const getRegimeBg = (regimeName: string) => {
    const normalized = regimeName.toLowerCase();
    if (normalized.includes('goldilocks') || normalized.includes('risk-on')) return 'bg-green-dim border-green';
    if (normalized.includes('reflation') || normalized.includes('recovery')) return 'bg-blue-dim border-blue';
    if (normalized.includes('slowdown')) return 'bg-amber-dim border-amber';
    if (normalized.includes('stagflation') || normalized.includes('risk-off')) return 'bg-red-dim border-red';
    return 'bg-surface-2 border-border';
  };

  return (
    <div className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Signal Regime</h2>
          <span className="section-meta">
            {fmtRegime(currentRegime).toUpperCase()} · {confidence ? fmtProbability(confidence / 100) : '—'} Confidence
          </span>
        </div>
        <ComputedTag section="regime" />
      </div>

      <div className="space-y-3">
        {/* Current Regime Hero Card + Probability Distribution Graphic */}
        <div className={cn('rounded-lg p-3.5 border', getRegimeBg(currentRegime))}>
          <div className="flex items-center justify-between mb-2">
            <div>
              <div className="text-2xs text-text-secondary uppercase tracking-wider mb-0.5">Current Regime</div>
              <div className={cn('text-xl font-mono font-bold tracking-tight', getRegimeColor(currentRegime))}>
                {fmtRegime(currentRegime)}
              </div>
            </div>
            <div className="text-right">
              <div className="text-2xs text-text-secondary uppercase tracking-wider mb-0.5">Duration</div>
              <div className="text-sm font-mono font-semibold text-text-primary">
                {duration == null ? '—' : duration < 1 ? '< 1 month' : fmtDuration(duration)}
              </div>
            </div>
          </div>

          {confidence && (
            <div className="mt-3">
              <div className="flex items-center justify-between text-2xs mb-1">
                <span className="text-text-tertiary">Confidence</span>
                <span className="font-mono font-semibold text-text-primary">{fmtProbability(confidence / 100)}</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-surface-4">
                <div
                  className="h-full rounded-full bg-bloomberg transition-all duration-500"
                  style={{ width: `${Math.min(100, confidence)}%` }}
                />
              </div>
            </div>
          )}

          {probOption && (
            <div className="mt-3 pt-3 border-t border-border-subtle">
              <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Probability Distribution</div>
              <EChart
                height={Math.max(96, probs.length * 24 + 16)}
                ariaLabel="Macro regime probability distribution"
                option={probOption}
              />
            </div>
          )}
          <RegimeCrossCheck signalRegime={currentRegime} />
        </div>

        {/* Factor Impacts Table */}
        {data?.interpretations && data.interpretations.length > 0 && (
          <div className="overflow-hidden rounded-lg border border-border bg-surface-1">
            <div className="px-3 py-2 border-b border-border-subtle bg-surface-2">
              <span className="text-2xs font-semibold text-text-tertiary uppercase tracking-wider">Factor Impacts</span>
            </div>
            <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label="Scrollable data table">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border-subtle">
                    <th className="text-left py-1.5 px-3 text-2xs text-text-tertiary uppercase font-medium">Factor</th>
                    <th className="text-left py-1.5 px-3 text-2xs text-text-tertiary uppercase font-medium">Impact</th>
                    <th className="text-right py-1.5 px-3 text-2xs text-text-tertiary uppercase font-medium">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.interpretations ?? []).map((interp) => (
                    <tr key={interp.factor} className="border-b border-border-subtle last:border-0 hover:bg-surface-2/40">
                      <td className="py-2 px-3 text-sm font-medium text-text-primary">{interp.factor}</td>
                      <td className="py-2 px-3 text-sm text-text-secondary">{interp.impact}</td>
                      <td className="py-2 px-3 text-right">
                        <span
                          className={
                            interp.color === 'success'
                              ? 'signal-tag bullish'
                              : interp.color === 'danger'
                                ? 'signal-tag bearish'
                                : interp.color === 'warning'
                                  ? 'signal-tag warning'
                                  : 'signal-tag neutral'
                          }
                        >
                          {interp.color === 'success'
                            ? 'UP'
                            : interp.color === 'danger'
                              ? 'DOWN'
                              : interp.color === 'warning'
                                ? 'WATCH'
                                : interp.impact === 'Unavailable'
                                  ? 'N/A'
                                  : 'NEUTRAL'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <RegimeEvidence drivers={data?.drivers} record={data?.callRecord} current={data?.current ?? ''} />

        {/* Regime History Ribbon */}
        {data?.history && data.history.length > 0 && (
          <div className="rounded-lg p-3 border border-border bg-surface-1">
            <div className="text-2xs font-semibold text-text-tertiary uppercase tracking-wider mb-2">Recent Regime Trajectory</div>
            <div className="flex flex-wrap gap-1.5">
              {data.history.slice(-6).map((h, idx) => {
                const regimeColor = getRegimeColor(h.regime);
                const fmtRegimeDate = (d: string) => d.split('T')[0];
                const fmtRegimeName = (r: string) => {
                  const names: Record<string, string> = {
                    Goldilocks: 'Goldilocks',
                    Reflation: 'Reflation',
                    Stagflation: 'Stagflation',
                    Slowdown: 'Slowdown',
                    Slow: 'Slowdown',
                  };
                  return names[r] || r;
                };
                return (
                  <div
                    key={idx}
                    className={cn(
                      'rounded px-2.5 py-1 text-2xs font-mono border',
                      regimeColor === 'text-green'
                        ? 'text-green bg-green-dim border-green/30'
                        : regimeColor === 'text-amber'
                          ? 'text-amber bg-amber-dim border-amber/30'
                          : regimeColor === 'text-red'
                            ? 'text-red bg-red-dim border-red/30'
                            : regimeColor === 'text-blue'
                              ? 'text-blue bg-blue-dim border-blue/30'
                              : 'text-text-secondary bg-surface-2 border-border-subtle',
                    )}
                    title={`${h.date}: ${h.regime}`}
                  >
                    {fmtRegimeDate(h.date)}: {fmtRegimeName(h.regime)}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
