// A Macro time-series chart: date-range control, optional linked cursor (same indicator/frequency/units only),
// release and revision markers at their publication time, and an accessible list of the markers below the plot.
import { useMemo } from 'react';
import { EChart } from '@/components/charts/EChart';
import { axisStyle, color, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { type Marker, type Point, type Range, frequencyOf, inRange, linkGroup, periodStart, placeMarkers } from './seriesChart.lib';

const RANGES: Range[] = ['6M', '1Y', '2Y', 'ALL'];

export function RangeControl({ value, onChange, label }: { value: Range; onChange: (r: Range) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={`${label} date range`} className="inline-flex gap-0.5 text-[10px]">
      {RANGES.map((r) => (
        <button key={r} type="button" role="radio" aria-checked={value === r} onClick={() => onChange(r)}
          className={`px-1.5 py-0.5 border ${value === r ? 'border-bloomberg text-bloomberg' : 'border-border-subtle text-text-tertiary'}`}>{r}</button>
      ))}
    </div>
  );
}

export function MacroSeriesChart({ title, indicator, unitLabel, points, markers = [], range, height = 120, link = true, digits = 1 }: {
  title: string; indicator: string; unitLabel: string; points: Point[]; markers?: Marker[]; range: Range;
  height?: number; link?: boolean; digits?: number;
}) {
  const t = useChartTheme();
  const shown = useMemo(() => inRange(points, range), [points, range]);
  const placed = useMemo(() => {
    const from = shown.length ? periodStart(shown[0].period) ?? -Infinity : -Infinity;
    return placeMarkers(markers).filter((m) => m.time >= from);
  }, [markers, shown]);
  const group = link ? linkGroup(indicator, points, unitLabel) : null;
  const freq = frequencyOf(points);
  const option = useMemo(() => ({
    grid: { top: 10, right: 8, bottom: 18, left: 34 },
    // The axis spans observations AND publication markers: a release published after the last reference period
    // must stay visible at its publication time.
    xAxis: { type: 'time', ...axisStyle(t),
             max: Math.max(...shown.map((p) => periodStart(p.period) ?? -Infinity), ...placed.map((m) => m.time)) },
    yAxis: { type: 'value', scale: true, ...axisStyle(t), axisLabel: { ...axisStyle(t).axisLabel, formatter: (v: number) => fixedDp(v, digits) } },
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => (v == null ? 'no observation' : `${fixedDp(v, digits)} ${unitLabel}`) },
    series: [{
      type: 'line', name: `${title} (observation period)`, showSymbol: shown.length < 30, connectNulls: false,
      data: shown.map((p) => [periodStart(p.period), p.value]), lineStyle: { width: 1.5, color: color('rgb(var(--c-blue))') },
      markLine: placed.length ? {
        symbol: 'none', label: { show: false },
        data: placed.map((m) => ({ xAxis: m.time, name: `${m.kind}: ${m.label} — published ${m.display}`,
          lineStyle: { type: m.kind === 'revision' ? 'dotted' : 'dashed', color: color(m.kind === 'revision' ? 'rgb(var(--c-amber))' : 'rgb(var(--c-green))') } })),
      } : undefined,
    }],
  }), [shown, placed, t, title, unitLabel, digits]);
  return (
    <figure className="m-0" aria-label={`${title}, ${unitLabel}`}>
      <figcaption className="text-[10px] text-text-tertiary flex flex-wrap gap-x-2">
        <span className="text-text-secondary">{title}</span><span>{unitLabel}</span>
        <span>{freq === 'Q' ? 'quarterly' : freq === 'M' ? 'monthly' : freq === 'D' ? 'daily' : freq === 'mixed' ? 'mixed frequency' : 'no data'} · plotted at the start of each observation period</span>
        <span>{!link ? 'single chart' : group ? 'cursor linked with same-indicator charts' : 'not linked (frequency or units differ)'}</span>
      </figcaption>
      {shown.length ? <EChart option={option} height={height} group={group ?? undefined} ariaLabel={`${title} chart`} renderer="svg" />
        : <p className="text-2xs text-text-tertiary py-2">No observations in this range.</p>}
      {placed.length > 0 && (
        <details className="text-[10px]">
          <summary className="cursor-pointer text-text-tertiary">{placed.length} release/revision marker(s) — placed at publication time</summary>
          <ul>{placed.map((m, k) => <li key={k}>{m.kind === 'revision' ? '┆ revision' : '┊ release'}: {m.label}{m.period ? ` (period ${m.period})` : ''} — published {m.display}</li>)}</ul>
        </details>
      )}
    </figure>
  );
}
