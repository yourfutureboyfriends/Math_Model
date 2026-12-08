/**
 * Cross-Asset Visual Command Strip & Interactive Graphics for Markets Overview & Launchpad.
 *
 * Renders two synchronized institutional market-breadth panels using Apache ECharts:
 *   1. Session Breadth Bar (Advancers vs. Decliners), Top Gainer/Loser callouts, and Asset-Class Pulse Pills.
 *   2. Interactive Diverging Performance Bar Chart & Asset-Class Treemap across 1D / 1M / YTD horizons;
 *      clicking any bar or treemap tile drills directly into the instrument security page (`onOpen`).
 *
 * Formatting invariants:
 *   - Uses `fixedDp()` from `@/lib/format` (never raw `.toFixed()`).
 *   - Spreads `...axisStyle(theme)` before custom `axisLabel` formatters to prevent TS2783 overwrites.
 */
import { useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { BarChart2, LayoutGrid, TrendingDown, TrendingUp } from 'lucide-react';
import { EChart, type ECharts } from '@/components/charts/EChart';
import { alpha, axisStyle, inkOn, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';
import type { OverviewGroup, OverviewRow } from '@/types/markets/misc';

type Horizon = '1d' | '1m' | 'ytd';
type VizMode = 'bars' | 'treemap';

interface EnrichedRow extends OverviewRow {
  group: string;
}

function metricPct(r: OverviewRow, h: Horizon): number | null {
  if (r.is_yield) return null;
  const raw = h === '1d' ? r.change_1d : h === '1m' ? r.change_1m : r.change_ytd;
  return typeof raw === 'number' && Number.isFinite(raw) ? raw * 100 : null;
}

function heatColor(pct: number, green: string, red: string, neutral: string): string {
  if (Math.abs(pct) < 0.05) return neutral;
  const intensity = Math.min(0.92, 0.28 + Math.min(Math.abs(pct), 4.0) / 4.0 * 0.64);
  return pct > 0 ? alpha(green, intensity) : alpha(red, intensity);
}

export function MarketVisualSummary({
  groups,
  onOpen,
  onGo,
  compact = false,
}: {
  groups: OverviewGroup[];
  onOpen: (symbol: string) => void;
  onGo?: (fn: string) => void;
  compact?: boolean;
}) {
  const [horizon, setHorizon] = useState<Horizon>('1d');
  const [mode, setMode] = useState<VizMode>('bars');
  const theme = useChartTheme();

  const priceRows = useMemo<EnrichedRow[]>(() => {
    const out: EnrichedRow[] = [];
    for (const g of groups) {
      for (const r of g.rows ?? []) {
        if (!r.is_yield) out.push({ ...r, group: g.group });
      }
    }
    return out;
  }, [groups]);

  const stats = useMemo(() => {
    const scored = priceRows
      .map((r) => ({ row: r, pct: metricPct(r, horizon) }))
      .filter((x): x is { row: EnrichedRow; pct: number } => x.pct != null);
    const up = scored.filter((x) => x.pct > 0.02).length;
    const down = scored.filter((x) => x.pct < -0.02).length;
    const flat = scored.length - up - down;
    const sorted = [...scored].sort((a, b) => b.pct - a.pct);
    const leader = sorted[0] ?? null;
    const laggard = sorted.length > 1 ? sorted[sorted.length - 1] : null;

    const groupAvg = groups
      .map((g) => {
        const vals = (g.rows ?? [])
          .map((r) => (r.is_yield ? null : metricPct(r, horizon)))
          .filter((v): v is number => v != null);
        if (!vals.length) {
          // For pure-yield groups, average 1D/1M/YTD bp change
          const bps = (g.rows ?? [])
            .map((r) => (horizon === '1d' ? r.change_1d_bp : horizon === '1m' ? r.change_1m_bp : r.change_ytd_bp))
            .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
          if (!bps.length) return null;
          const avgBp = bps.reduce((a, b) => a + b, 0) / bps.length;
          return { name: g.group, value: avgBp, unit: 'bp' as const, up: bps.filter((v) => v < 0).length, total: bps.length };
        }
        const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
        return { name: g.group, value: avg, unit: '%' as const, up: vals.filter((v) => v > 0).length, total: vals.length };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    return { total: scored.length, up, down, flat, leader, laggard, sorted, groupAvg };
  }, [groups, horizon, priceRows]);

  const barsOption = useMemo<EChartsCoreOption | null>(() => {
    if (!stats.sorted.length) return null;
    const limit = compact ? 10 : 14;
    // Pick top half gainers + bottom half losers so both tails are always visible
    const half = Math.ceil(limit / 2);
    const picks =
      stats.sorted.length <= limit
        ? stats.sorted
        : [...stats.sorted.slice(0, half), ...stats.sorted.slice(-(limit - half))];
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 48, top: 10, bottom: 20, containLabel: true },
      toolbox: { show: false },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const p = arr[0] as { dataIndex?: number } | undefined;
          const item = p?.dataIndex != null ? picks[p.dataIndex] : null;
          if (!item) return '';
          const v = item.pct;
          return `<b>${item.row.name}</b> (${item.row.symbol})<br/>${item.row.group} · ${horizon.toUpperCase()}: <b>${v >= 0 ? '+' : ''}${fixedDp(v, 2)}%</b>`;
        },
      },
      xAxis: {
        ...ax,
        type: 'value',
        axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: picks.map((x) => x.row.name.length > 18 ? `${x.row.name.slice(0, 17)}…` : x.row.name),
        ...ax,
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 14,
          data: picks.map((x) => ({
            value: Number(fixedDp(x.pct, 2)),
            symbol: x.row.symbol,
            itemStyle: {
              borderRadius: x.pct >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
              color: x.pct >= 0 ? alpha(theme.green, 0.82) : alpha(theme.red, 0.82),
            },
          })),
          label: {
            show: true,
            position: 'right',
            formatter: (p: { value?: unknown }) => {
              const n = Number(p.value ?? 0);
              return `${n >= 0 ? '+' : ''}${fixedDp(n, 2)}%`;
            },
            fontSize: 10,
            fontFamily: theme.mono,
            color: theme.textStrong,
          },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: theme.borderStrong, width: 1 },
            label: { show: false },
            data: [{ xAxis: 0 }],
          },
        },
      ],
    };
  }, [compact, horizon, stats.sorted, theme]);

  const treemapOption = useMemo<EChartsCoreOption | null>(() => {
    if (!stats.sorted.length) return null;
    const byGroup = new Map<string, Array<{ row: EnrichedRow; pct: number }>>();
    for (const item of stats.sorted) {
      const list = byGroup.get(item.row.group) ?? [];
      list.push(item);
      byGroup.set(item.row.group, list);
    }
    const treeData = [...byGroup.entries()].map(([grp, items]) => ({
      name: grp,
      children: items.map(({ row, pct }) => {
        const bg = heatColor(pct, theme.green, theme.red, theme.surface);
        return {
          name: `${row.name}\n${pct >= 0 ? '+' : ''}${fixedDp(pct, 2)}%`,
          value: Math.max(0.6, Math.abs(pct) + 0.8),
          pct,
          symbol: row.symbol,
          fullName: row.name,
          itemStyle: { color: bg, borderColor: theme.surface1, borderWidth: 1.5, gapWidth: 1 },
          label: { color: inkOn(bg), fontSize: 10, fontFamily: theme.mono, lineHeight: 13 },
        };
      }),
    }));

    return {
      toolbox: { show: false },
      tooltip: {
        formatter: (info: unknown) => {
          const d = (info as { data?: { fullName?: string; symbol?: string; pct?: number; name?: string } })?.data;
          if (!d?.symbol || d.pct == null) return d?.name ?? '';
          return `<b>${d.fullName}</b> (${d.symbol})<br/>${horizon.toUpperCase()}: <b>${d.pct >= 0 ? '+' : ''}${fixedDp(d.pct, 2)}%</b>`;
        },
      },
      series: [
        {
          type: 'treemap',
          roam: false,
          nodeClick: false,
          breadcrumb: { show: false },
          left: 2,
          right: 2,
          top: 4,
          bottom: 2,
          upperLabel: {
            show: true,
            height: 18,
            color: theme.textStrong,
            backgroundColor: theme.surface,
            fontSize: 10,
            fontWeight: 600,
            padding: [2, 6],
          },
          itemStyle: { borderColor: theme.border, borderWidth: 1, gapWidth: 2 },
          data: treeData,
        },
      ],
    };
  }, [horizon, stats.sorted, theme]);

  const handleChartReady = (chart: ECharts) => {
    chart.off('click');
    chart.on('click', (params: unknown) => {
      const sym = (params as { data?: { symbol?: string } })?.data?.symbol;
      if (sym) onOpen(sym);
    });
  };

  if (!groups.length || stats.total === 0) return null;

  const upPct = Math.round((stats.up / stats.total) * 100);
  const downPct = Math.round((stats.down / stats.total) * 100);
  const activeOption = mode === 'bars' ? barsOption : treemapOption;

  return (
    <section
      aria-label="Cross-asset market pulse"
      className="mkt-panel overflow-hidden rounded-xl border border-border bg-surface-1 shadow-sm"
    >
      {/* Top Strip: Breadth + Leaders + Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border-subtle bg-gradient-to-r from-surface-2/80 via-surface-1 to-surface-1 px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold tracking-tight text-text-primary">Cross-Asset Pulse</span>
            <div className="flex items-center gap-1.5 font-mono text-2xs">
              <span className="text-green font-semibold">{stats.up}▲</span>
              <div className="flex h-1.5 w-20 overflow-hidden rounded-full bg-surface-3" aria-label={`Breadth ${upPct}% advancing`}>
                <div className="bg-green transition-all duration-300" style={{ width: `${upPct}%` }} />
                <div className="bg-red transition-all duration-300" style={{ width: `${downPct}%` }} />
              </div>
              <span className="text-red font-semibold">{stats.down}▼</span>
            </div>
          </div>

          {stats.leader && (
            <button
              type="button"
              onClick={() => onOpen(stats.leader!.row.symbol)}
              className="inline-flex items-center gap-1 rounded-md border border-green/30 bg-green/10 px-2 py-0.5 text-2xs font-mono text-green transition-colors hover:bg-green/20"
              title={`Open ${stats.leader.row.name}`}
            >
              <TrendingUp size={11} aria-hidden />
              <span className="max-w-[8rem] truncate">{stats.leader.row.name}</span>
              <span className="font-semibold">
                {stats.leader.pct >= 0 ? '+' : ''}
                {fixedDp(stats.leader.pct, 2)}%
              </span>
            </button>
          )}

          {stats.laggard && (
            <button
              type="button"
              onClick={() => onOpen(stats.laggard!.row.symbol)}
              className="inline-flex items-center gap-1 rounded-md border border-red/30 bg-red/10 px-2 py-0.5 text-2xs font-mono text-red transition-colors hover:bg-red/20"
              title={`Open ${stats.laggard.row.name}`}
            >
              <TrendingDown size={11} aria-hidden />
              <span className="max-w-[8rem] truncate">{stats.laggard.row.name}</span>
              <span className="font-semibold">
                {stats.laggard.pct >= 0 ? '+' : ''}
                {fixedDp(stats.laggard.pct, 2)}%
              </span>
            </button>
          )}
        </div>

        {/* Horizon & Chart Mode Controls */}
        <div className="flex items-center gap-2">
          <div role="group" aria-label="Performance horizon" className="flex rounded-md border border-border-subtle bg-surface-2 p-0.5">
            {(['1d', '1m', 'ytd'] as const).map((h) => (
              <button
                key={h}
                type="button"
                aria-pressed={horizon === h}
                onClick={() => setHorizon(h)}
                className={cn(
                  'rounded px-2 py-0.5 text-[10px] font-mono uppercase transition-colors',
                  horizon === h ? 'bg-surface-1 font-semibold text-bloomberg shadow-sm' : 'text-text-secondary hover:text-text-primary',
                )}
              >
                {h}
              </button>
            ))}
          </div>

          <div role="group" aria-label="Chart view mode" className="flex rounded-md border border-border-subtle bg-surface-2 p-0.5">
            <button
              type="button"
              aria-pressed={mode === 'bars'}
              onClick={() => setMode('bars')}
              className={cn(
                'inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] font-mono transition-colors',
                mode === 'bars' ? 'bg-surface-1 font-semibold text-text-primary shadow-sm' : 'text-text-secondary hover:text-text-primary',
              )}
            >
              <BarChart2 size={11} aria-hidden />
              Movers
            </button>
            <button
              type="button"
              aria-pressed={mode === 'treemap'}
              onClick={() => setMode('treemap')}
              className={cn(
                'inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] font-mono transition-colors',
                mode === 'treemap' ? 'bg-surface-1 font-semibold text-text-primary shadow-sm' : 'text-text-secondary hover:text-text-primary',
              )}
            >
              <LayoutGrid size={11} aria-hidden />
              Heatmap
            </button>
          </div>
        </div>
      </div>

      {/* Asset-Class Summary Tiles */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-px border-b border-border-subtle bg-border-subtle">
        {stats.groupAvg.slice(0, 5).map((g) => {
          const positive = g.unit === 'bp' ? g.value < 0 : g.value > 0;
          const neutral = Math.abs(g.value) < 0.05;
          return (
            <div key={g.name} className="bg-surface-1 px-3 py-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate text-[10px] uppercase tracking-wider text-text-tertiary">{g.name}</div>
                <div className="text-2xs font-mono text-text-tertiary">
                  {g.up}/{g.total} {g.unit === 'bp' ? 'bids' : 'up'}
                </div>
              </div>
              <span
                className={cn(
                  'rounded px-1.5 py-0.5 font-mono text-xs font-semibold tabular-nums',
                  neutral
                    ? 'bg-surface-2 text-text-secondary'
                    : positive
                      ? 'bg-green/10 text-green'
                      : 'bg-red/10 text-red',
                )}
              >
                {g.value >= 0 ? '+' : ''}
                {fixedDp(g.value, g.unit === 'bp' ? 1 : 2)}
                {g.unit}
              </span>
            </div>
          );
        })}
      </div>

      {/* Main Interactive Graphic */}
      {activeOption && (
        <div className="p-2.5">
          <EChart
            height={compact ? 210 : 265}
            option={activeOption}
            onReady={handleChartReady}
            ariaLabel={mode === 'bars' ? `Cross-asset ${horizon} performance bars` : `Cross-asset ${horizon} market heatmap`}
          />
          <div className="mt-1 flex flex-wrap items-center justify-between gap-2 px-1 text-[10px] text-text-tertiary">
            <span>Click any bar or heatmap tile to launch its instrument workstation.</span>
            {onGo && (
              <div className="flex flex-wrap items-center gap-1">
                <span>Macro Desk:</span>
                {(['REPO', 'VOLS', 'FXWB', 'SWPM', 'DLV', 'GWIRP'] as const).map((code) => (
                  <button
                    key={code}
                    type="button"
                    onClick={() => onGo(code)}
                    className="rounded border border-border-subtle bg-surface-2 px-1.5 py-0.5 font-mono text-bloomberg hover:border-bloomberg"
                  >
                    {code}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
