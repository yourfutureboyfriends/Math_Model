import { useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';

const labels = { growth: 'Growth', inflation: 'Inflation', liquidity: 'Liquidity', risk: 'Risk appetite' } as const;
type Signal = keyof typeof labels;
type Selection = Signal | 'all';
export type MacroHistories = Partial<Record<Signal, { history?: (number | null)[]; historyLabels?: string[] }>>;

const SIGNAL_KEYS: Signal[] = ['growth', 'inflation', 'liquidity', 'risk'];

function cleanSeries(raw?: (number | null)[]): (number | null)[] {
  return (raw ?? []).map((v) => (typeof v === 'number' && Number.isFinite(v) ? v : null));
}

export function MacroSignalChart({ signals }: { signals?: MacroHistories }) {
  const [selected, setSelected] = useState<Selection>('growth');
  const theme = useChartTheme();

  const signalColors: Record<Signal, string> = useMemo(
    () => ({
      growth: theme.series[0],
      inflation: theme.series[1],
      liquidity: theme.series[2],
      risk: theme.series[3],
    }),
    [theme.series],
  );

  const singleKey: Signal = selected === 'all' ? 'growth' : selected;
  const series = signals?.[singleKey];
  const values = cleanSeries(series?.history);
  const dated = series?.historyLabels?.length === values.length && series.historyLabels.every(Boolean);
  const axis = dated ? series!.historyLabels! : values.map((_, i) => String(i + 1));
  const count = values.filter((v) => v !== null).length;

  const allSeries = useMemo(() => {
    return SIGNAL_KEYS.map((k) => {
      const s = signals?.[k];
      const vals = cleanSeries(s?.history);
      return { key: k, name: labels[k], vals, labels: s?.historyLabels ?? [] };
    }).filter((s) => s.vals.some((v) => v !== null));
  }, [signals]);

  const latestStats = useMemo(() => {
    const nums = values.filter((v): v is number => v !== null);
    if (!nums.length) return null;
    const last = nums[nums.length - 1];
    const prev = nums.length > 1 ? nums[nums.length - 2] : null;
    return { last, delta: prev != null ? last - prev : null };
  }, [values]);

  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    const regimeZones = {
      silent: true,
      data: [
        [{ yAxis: 0.65, itemStyle: { color: alpha(theme.green, 0.05) } }, { yAxis: 1.0 }],
        [{ yAxis: 0.0, itemStyle: { color: alpha(theme.red, 0.05) } }, { yAxis: 0.35 }],
      ],
    };
    const midLine = {
      silent: true,
      symbol: 'none',
      lineStyle: { color: alpha(theme.mutedText, 0.45), type: 'dashed' as const, width: 1 },
      label: { show: false },
      data: [{ yAxis: 0.5 }],
    };

    if (selected === 'all') {
      const longest = allSeries.reduce((best, s) => (s.vals.length > best.vals.length ? s : best), allSeries[0]);
      const xLabels =
        longest && longest.labels.length === longest.vals.length && longest.labels.every(Boolean)
          ? longest.labels
          : (longest?.vals ?? []).map((_, i) => String(i + 1));
      return {
        grid: { left: 42, right: 18, top: 30, bottom: 26 },
        toolbox: { show: false },
        legend: { show: true, top: 0, left: 0 },
        tooltip: { trigger: 'axis' },
        xAxis: { type: 'category', boundaryGap: false, data: xLabels, ...ax, splitLine: { show: false } },
        yAxis: { type: 'value', min: 0, max: 1, interval: 0.25, ...ax },
        series: allSeries.map((s, idx) => ({
          name: s.name,
          type: 'line',
          smooth: 0.25,
          data: s.vals,
          connectNulls: false,
          showSymbol: false,
          lineStyle: { width: 2, color: signalColors[s.key] },
          itemStyle: { color: signalColors[s.key] },
          ...(idx === 0 ? { markArea: regimeZones, markLine: midLine } : {}),
        })),
      };
    }

    const col = signalColors[singleKey];
    return {
      grid: { left: 42, right: 18, top: 18, bottom: 26 },
      toolbox: { show: false },
      legend: { show: false },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', boundaryGap: false, data: axis, ...ax, splitLine: { show: false } },
      yAxis: { type: 'value', min: 0, max: 1, interval: 0.25, ...ax },
      series: [
        {
          name: labels[singleKey],
          type: 'line',
          smooth: 0.25,
          data: values,
          connectNulls: false,
          showSymbol: true,
          symbolSize: 5,
          itemStyle: { color: col },
          lineStyle: { width: 2.25, color: col },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: alpha(col, 0.24) },
                { offset: 1, color: alpha(col, 0.01) },
              ],
            },
          },
          markArea: regimeZones,
          markLine: midLine,
        },
      ],
    };
  }, [allSeries, axis, selected, signalColors, singleKey, theme, values]);

  const hasChart = selected === 'all' ? allSeries.length > 0 : count > 0;

  return (
    <section className="min-w-0 border-t border-border bg-surface-1 px-4 py-3.5" aria-label="Macro signal history">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-2.5">
          <h3 className="text-sm font-semibold text-text-primary">Signal history</h3>
          {selected !== 'all' && count > 0 && (
            <p className="text-2xs text-text-secondary">
              {labels[singleKey]} score · {dated ? `${axis[0]} – ${axis[axis.length - 1]}` : 'Observation order'}
            </p>
          )}
          {selected === 'all' && allSeries.length > 0 && (
            <p className="text-2xs text-text-secondary">All {allSeries.length} macro composite factors (0 = contraction · 1 = expansion)</p>
          )}
          {selected !== 'all' && latestStats && (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-border-subtle bg-surface-2 px-2 py-0.5 font-mono text-2xs tabular-nums">
              <span className="font-semibold text-text-primary">{fixedDp(latestStats.last, 2)}</span>
              {latestStats.delta != null && (
                <span className={latestStats.delta > 0 ? 'text-green' : latestStats.delta < 0 ? 'text-red' : 'text-text-tertiary'}>
                  {latestStats.delta >= 0 ? '+' : ''}
                  {fixedDp(latestStats.delta, 2)}
                </span>
              )}
            </span>
          )}
        </div>
        <div role="group" aria-label="Chart signal" className="flex flex-wrap gap-1 rounded-md border border-border-subtle bg-surface-2 p-1">
          {SIGNAL_KEYS.map((key) => (
            <button
              type="button"
              key={key}
              aria-pressed={selected === key}
              onClick={() => setSelected(key)}
              className={
                'inline-flex items-center gap-1.5 rounded px-2 py-1 text-xs transition-colors ' +
                (selected === key ? 'bg-surface-3 font-semibold text-text-primary shadow-sm' : 'text-text-secondary hover:text-text-primary')
              }
            >
              <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: signalColors[key] }} aria-hidden />
              {labels[key]}
            </button>
          ))}
          {allSeries.length > 1 && (
            <button
              type="button"
              aria-pressed={selected === 'all'}
              onClick={() => setSelected('all')}
              className={
                'rounded px-2 py-1 text-xs transition-colors ' +
                (selected === 'all' ? 'bg-bloomberg/15 font-semibold text-bloomberg' : 'text-text-secondary hover:text-text-primary')
              }
            >
              Compare all
            </button>
          )}
        </div>
      </div>

      {hasChart ? (
        <EChart
          height={215}
          ariaLabel={selected === 'all' ? 'All macro signal historical scores' : `${labels[singleKey]} historical scores`}
          option={option}
        />
      ) : (
        <p role="status" className="py-6 text-xs text-text-secondary">
          No historical scores available for {labels[singleKey].toLowerCase()}.
        </p>
      )}
    </section>
  );
}
