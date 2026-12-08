// Interactive Apache ECharts graphics for Bloomberg Macro Desk Workstations (DLV, SWPM, CDSW, GWIRP, FXWB, FIATTR, REPO, VOLS).
import { useMemo } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';

const fmtCompactMoney = (v: number) =>
  Math.abs(v) >= 1e6 ? `${fixedDp(v / 1e6, 2)}M` : Math.abs(v) >= 1e3 ? `${fixedDp(v / 1e3, 1)}k` : fixedDp(v, 0);
const roundDp = (v: number, dp: number) => Number(fixedDp(v, dp));

export function DlvIrrChart({
  basket,
  repoRatePct,
}: {
  basket: Array<{ cusip: string; implied_repo_pct: number; is_ctd: boolean }>;
  repoRatePct: number;
}) {
  const theme = useChartTheme();
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 48, right: 18, top: 24, bottom: 26 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { type: 'category', data: basket.map((r) => r.cusip), ...ax, splitLine: { show: false } },
      yAxis: { ...ax, type: 'value', scale: true, axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      series: [
        {
          name: 'Implied Repo %',
          type: 'bar',
          barMaxWidth: 34,
          data: basket.map((r) => ({
            value: roundDp(r.implied_repo_pct, 3),
            itemStyle: {
              borderRadius: [4, 4, 0, 0],
              color: r.is_ctd ? theme.accent : alpha(theme.series[0], 0.65),
            },
          })),
          label: { show: true, position: 'top', formatter: '{c}%', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: theme.green, type: 'dashed', width: 1.5 },
            label: { formatter: `Term Repo ${fixedDp(repoRatePct, 2)}%`, fontSize: 10, color: theme.green, position: 'insideEndTop' },
            data: [{ yAxis: repoRatePct }],
          },
        },
      ],
    };
  }, [basket, repoRatePct, theme]);

  if (!basket.length) return null;
  return <EChart height={190} ariaLabel="Deliverable basket implied repo rates" option={option} />;
}

export function SwpmKrdChart({ krd }: { krd: Record<string, number> }) {
  const theme = useChartTheme();
  const entries = Object.entries(krd);
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 52, right: 14, top: 18, bottom: 24 },
      toolbox: { show: false },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        valueFormatter: (v: unknown) => (typeof v === 'number' ? fmtCompactMoney(v) : String(v)),
      },
      xAxis: { type: 'category', data: entries.map(([k]) => k), ...ax, splitLine: { show: false } },
      yAxis: {
        ...ax,
        type: 'value',
        axisLabel: { formatter: (v: number) => fmtCompactMoney(v), color: theme.mutedText, fontSize: 10 },
      },
      series: [
        {
          name: 'Key-Rate DV01',
          type: 'bar',
          barMaxWidth: 28,
          data: entries.map(([, v]) => ({
            value: roundDp(v, 2),
            itemStyle: {
              borderRadius: v >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4],
              color: v >= 0 ? theme.series[0] : theme.accent,
            },
          })),
        },
      ],
    };
  }, [entries, theme]);

  if (!entries.length) return null;
  return <EChart height={175} ariaLabel="Key-rate DV01 profile bar chart" option={option} />;
}

export function SwpmShockChart({ shocks }: { shocks: Record<string, number> }) {
  const theme = useChartTheme();
  const entries = Object.entries(shocks).sort((a, b) => parseFloat(a[0]) - parseFloat(b[0]));
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 54, right: 14, top: 18, bottom: 24 },
      toolbox: { show: false },
      tooltip: {
        trigger: 'axis',
        valueFormatter: (v: unknown) => (typeof v === 'number' ? fmtCompactMoney(v) : String(v)),
      },
      xAxis: { type: 'category', data: entries.map(([k]) => k), ...ax, splitLine: { show: false } },
      yAxis: {
        ...ax,
        type: 'value',
        axisLabel: { formatter: (v: number) => fmtCompactMoney(v), color: theme.mutedText, fontSize: 10 },
      },
      series: [
        {
          name: 'Shock P&L',
          type: 'line',
          smooth: 0.25,
          symbolSize: 6,
          data: entries.map(([, v]) => ({
            value: roundDp(v, 2),
            itemStyle: { color: v >= 0 ? theme.green : theme.red },
          })),
          lineStyle: { width: 2.25, color: theme.series[0] },
          areaStyle: { color: alpha(theme.series[0], 0.12) },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: theme.borderStrong, type: 'dashed' },
            label: { show: false },
            data: [{ yAxis: 0 }],
          },
        },
      ],
    };
  }, [entries, theme]);

  if (!entries.length) return null;
  return <EChart height={175} ariaLabel="Swap parallel curve shock P&L convexity chart" option={option} />;
}

export function CdswDefaultChart({
  curve,
}: {
  curve: Array<{ tenor: string; survival_prob: number; cum_default_prob: number }>;
}) {
  const theme = useChartTheme();
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 46, right: 18, top: 30, bottom: 24 },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { type: 'category', boundaryGap: false, data: curve.map((r) => r.tenor), ...ax, splitLine: { show: false } },
      yAxis: { ...ax, type: 'value', min: 0, max: 100, axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      series: [
        {
          name: 'Survival Prob %',
          type: 'line',
          smooth: 0.25,
          symbolSize: 6,
          lineStyle: { width: 2.2, color: theme.green },
          itemStyle: { color: theme.green },
          areaStyle: { color: alpha(theme.green, 0.1) },
          data: curve.map((r) => roundDp(r.survival_prob * 100, 2)),
        },
        {
          name: 'Cum. Default %',
          type: 'line',
          smooth: 0.25,
          symbolSize: 6,
          lineStyle: { width: 2.2, color: theme.red },
          itemStyle: { color: theme.red },
          areaStyle: { color: alpha(theme.red, 0.12) },
          data: curve.map((r) => roundDp(r.cum_default_prob * 100, 2)),
        },
      ],
    };
  }, [curve, theme]);

  if (!curve.length) return null;
  return <EChart height={195} ariaLabel="CDS survival and default probability term curve" option={option} />;
}

export function GwirpPathChart({
  meetings,
  currentRatePct,
  bank,
}: {
  meetings: Array<{ meeting_date: string; implied_rate_pct: number; move_bps: number }>;
  currentRatePct: number;
  bank: string;
}) {
  const theme = useChartTheme();
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 48, right: 48, top: 30, bottom: 26 },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: meetings.map((m) => m.meeting_date), ...ax, splitLine: { show: false } },
      yAxis: [
        { ...ax, type: 'value', name: 'Rate %', scale: true, axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
        { ...ax, type: 'value', name: 'Move bp', axisLabel: { formatter: '{value}', color: theme.mutedText, fontSize: 10 }, splitLine: { show: false } },
      ],
      series: [
        {
          name: 'Meeting Move (bp)',
          type: 'bar',
          yAxisIndex: 1,
          barMaxWidth: 26,
          data: meetings.map((m) => ({
            value: roundDp(m.move_bps, 1),
            itemStyle: {
              borderRadius: m.move_bps >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4],
              color: m.move_bps > 0 ? alpha(theme.red, 0.72) : alpha(theme.green, 0.72),
            },
          })),
        },
        {
          name: `${bank} Implied Rate`,
          type: 'line',
          step: 'middle',
          symbolSize: 7,
          lineStyle: { width: 2.5, color: theme.accent },
          itemStyle: { color: theme.accent },
          data: meetings.map((m) => roundDp(m.implied_rate_pct, 3)),
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: theme.series[0], type: 'dashed', width: 1.2 },
            label: { formatter: `Current ${fixedDp(currentRatePct, 2)}%`, fontSize: 10, color: theme.series[0], position: 'insideEndTop' },
            data: [{ yAxis: currentRatePct }],
          },
        },
      ],
    };
  }, [bank, currentRatePct, meetings, theme]);

  if (!meetings.length) return null;
  return <EChart height={210} ariaLabel={`${bank} OIS implied policy rate path`} option={option} />;
}

export function FxwbComparisonChart({
  sovereigns,
  baseCurrency,
}: {
  sovereigns: Array<{ country: string; currency: string; unhedged_10y_pct: number; hedged_10y_pct: number }>;
  baseCurrency: string;
}) {
  const theme = useChartTheme();
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 24, top: 28, bottom: 22, containLabel: true },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      yAxis: {
        type: 'category',
        inverse: true,
        data: sovereigns.map((s) => `${s.country} (${s.currency})`),
        ...ax,
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Unhedged 10Y',
          type: 'bar',
          barMaxWidth: 11,
          itemStyle: { color: alpha(theme.series[0], 0.55), borderRadius: [0, 3, 3, 0] },
          data: sovereigns.map((s) => roundDp(s.unhedged_10y_pct, 2)),
        },
        {
          name: `${baseCurrency}-Hedged 10Y`,
          type: 'bar',
          barMaxWidth: 11,
          itemStyle: { color: theme.accent, borderRadius: [0, 3, 3, 0] },
          data: sovereigns.map((s) => roundDp(s.hedged_10y_pct, 2)),
        },
      ],
    };
  }, [baseCurrency, sovereigns, theme]);

  if (!sovereigns.length) return null;
  return <EChart height={Math.max(195, sovereigns.length * 32 + 36)} ariaLabel="Unhedged versus FX-hedged sovereign yields" option={option} />;
}

export function FiattrWaterfallChart({ componentsPnl }: { componentsPnl: Record<string, number> }) {
  const theme = useChartTheme();
  const entries = Object.entries(componentsPnl).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 56, top: 14, bottom: 22, containLabel: true },
      toolbox: { show: false },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        valueFormatter: (v: unknown) => (typeof v === 'number' ? fmtCompactMoney(v) : String(v)),
      },
      xAxis: {
        ...ax,
        type: 'value',
        axisLabel: { formatter: (v: number) => fmtCompactMoney(v), color: theme.mutedText, fontSize: 10 },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: entries.map(([k]) => k.replace(/_/g, ' ')),
        ...ax,
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Attribution P&L',
          type: 'bar',
          barMaxWidth: 16,
          data: entries.map(([, v]) => ({
            value: roundDp(v, 2),
            itemStyle: {
              borderRadius: v >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
              color: v >= 0 ? alpha(theme.green, 0.8) : alpha(theme.red, 0.8),
            },
          })),
          label: {
            show: true,
            position: 'right',
            formatter: (p: { value?: unknown }) => fmtCompactMoney(Number(p.value ?? 0)),
            fontSize: 10,
            fontFamily: theme.mono,
            color: theme.textStrong,
          },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: theme.borderStrong },
            label: { show: false },
            data: [{ xAxis: 0 }],
          },
        },
      ],
    };
  }, [entries, theme]);

  if (!entries.length) return null;
  return <EChart height={Math.max(165, entries.length * 26 + 34)} ariaLabel="Multi-asset P&L attribution breakdown" option={option} />;
}

export function RepoRatesChart({
  series,
}: {
  series: Record<string, { value: number }>;
}) {
  const theme = useChartTheme();
  // Filter to percentage money-market rate series (exclude volume/fails in $bn)
  const rateEntries = Object.entries(series).filter(([k, pt]) => !k.endsWith('_bn') && pt.value >= 0 && pt.value < 25);
  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    return {
      grid: { left: 46, right: 16, top: 20, bottom: 32 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: {
        type: 'category',
        data: rateEntries.map(([k]) => k.replace(/_pct$/i, '').replace(/_/g, ' ').toUpperCase()),
        ...ax,
        axisLabel: { color: theme.mutedText, fontSize: 10, rotate: rateEntries.length > 5 ? 18 : 0 },
        splitLine: { show: false },
      },
      yAxis: {
        ...ax,
        type: 'value',
        scale: true,
        axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 },
      },
      series: [
        {
          name: 'Funding Rate %',
          type: 'bar',
          barMaxWidth: 32,
          data: rateEntries.map(([k, pt]) => ({
            value: roundDp(pt.value, 3),
            itemStyle: {
              borderRadius: [4, 4, 0, 0],
              color: k.toLowerCase().includes('sofr') ? theme.accent : alpha(theme.series[0], 0.78),
            },
          })),
          label: { show: true, position: 'top', formatter: '{c}%', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        },
      ],
    };
  }, [rateEntries, theme]);

  if (!rateEntries.length) return null;
  return <EChart height={190} ariaLabel="OFR short-term money market rates comparison" option={option} />;
}

export function VolTermCurveChart({
  term,
}: {
  term: { vix9d?: number | null; vix_1m?: number | null; vix_3m?: number | null; vix_6m?: number | null; regime?: string };
}) {
  const theme = useChartTheme();
  const points = [
    { label: 'VIX9D (9d)', val: term.vix9d },
    { label: 'VIX (1M)', val: term.vix_1m },
    { label: 'VIX3M (3M)', val: term.vix_3m },
    { label: 'VIX6M (6M)', val: term.vix_6m },
  ].filter((p): p is { label: string; val: number } => typeof p.val === 'number' && Number.isFinite(p.val));

  const option = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    const col =
      term.regime === 'BACKWARDATION_STRESS'
        ? theme.red
        : term.regime === 'FLAT_ELEVATED'
          ? theme.amber
          : theme.green;
    return {
      grid: { left: 42, right: 18, top: 24, bottom: 26 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: points.map((p) => p.label), ...ax, splitLine: { show: false } },
      yAxis: { type: 'value', scale: true, ...ax },
      series: [
        {
          name: 'Implied Volatility',
          type: 'line',
          smooth: 0.2,
          symbolSize: 8,
          lineStyle: { width: 2.6, color: col },
          itemStyle: { color: col },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: alpha(col, 0.24) },
                { offset: 1, color: alpha(col, 0.02) },
              ],
            },
          },
          label: { show: true, position: 'top', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
          data: points.map((p) => roundDp(p.val, 2)),
        },
      ],
    };
  }, [points, term.regime, theme]);

  if (points.length < 2) return null;
  return <EChart height={195} ariaLabel="CBOE VIX implied volatility term structure curve" option={option} />;
}
