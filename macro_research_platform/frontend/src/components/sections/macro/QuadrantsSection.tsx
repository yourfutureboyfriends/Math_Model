/**
 * QuadrantsSection — Bridgewater Four Quadrants (Phase 1 + Interactive 2D Quadrant Map).
 *
 * Classifies the environment on two independent axes — growth surprise × inflation surprise —
 * into Reflation / Goldilocks / Stagflation / Slowdown (the API's "Deflation"), shows the favored/unfavored asset
 * playbook, and cross-validates against the app's 6-regime label. Reads /api/v1/quadrants.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { AlertTriangle, CheckCircle2, Grid2x2, RefreshCw } from 'lucide-react';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { QuadrantsResponse } from '@/types/macro';

const CELLS = ['Stagflation', 'Reflation', 'Deflation', 'Goldilocks'];
// The API calls growth ↓ / inflation ↓ "Deflation"; the regime engine, transition matrix and playbook call the same
// state "Slowdown". Show one word everywhere, with the definition on hover.
const LABEL: Record<string, string> = { Deflation: 'Slowdown' };
const HINT: Record<string, string> = {
  Reflation: 'growth ↑, inflation ↑',
  Goldilocks: 'growth ↑, inflation ↓',
  Stagflation: 'growth ↓, inflation ↑',
  Deflation: 'growth ↓, inflation ↓ (deflationary slowdown)',
};

export function QuadrantsSection() {
  const [data, setData] = useState<QuadrantsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [reason, setReason] = useState<string | null>(null);
  const mountedRef = useRef(true);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const theme = useChartTheme();

  const load = useCallback(async (attempt = 0) => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const reqTimer = setTimeout(() => ctrl.abort(), 8000);

    setLoading(true);
    setReason(null);
    try {
      const r = await fetch('/api/v1/quadrants', { signal: ctrl.signal });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const res = (await r.json()) as QuadrantsResponse & { available?: boolean; reason?: string };
      if (!mountedRef.current) return;
      if (res.available === false) {
        setReason(res.reason || 'Unavailable.');
        setData(null);
      } else {
        setData(res);
      }
    } catch (e) {
      if (!mountedRef.current) return;
      if (attempt < 4) {
        timerRef.current = setTimeout(() => {
          if (mountedRef.current) void load(attempt + 1);
        }, Math.min(20_000, 2000 * 2 ** attempt));
        return;
      }
      setReason(ctrl.signal.aborted ? 'Timed out.' : errorMessage(e) || 'Failed.');
      setData(null);
    } finally {
      clearTimeout(reqTimer);
      if (mountedRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void load();
    return () => {
      mountedRef.current = false;
      if (timerRef.current) clearTimeout(timerRef.current);
      abortRef.current?.abort();
    };
  }, [load]);

  const current = data?.quadrant;
  const xv = data?.cross_validation as string | undefined;
  const agrees = data?.agreement === true;

  const mapOption = useMemo<EChartsCoreOption | null>(() => {
    if (!data || !Number.isFinite(data.growth_surprise) || !Number.isFinite(data.inflation_surprise)) return null;
    const g = data.growth_surprise;
    const inf = data.inflation_surprise;
    const bound = Math.max(2.2, Math.ceil(Math.max(Math.abs(g), Math.abs(inf)) * 1.35 * 2) / 2);
    const ax = axisStyle(theme);
    const dotColor =
      current === 'Goldilocks'
        ? theme.green
        : current === 'Reflation'
          ? theme.series[0]
          : current === 'Stagflation'
            ? theme.red
            : theme.amber;

    return {
      grid: { left: 40, right: 20, top: 20, bottom: 34 },
      toolbox: { show: false },
      tooltip: {
        trigger: 'item',
        formatter: () =>
          `<b>${LABEL[current ?? ''] ?? current ?? 'Regime'}</b><br/>Growth surprise: ${g >= 0 ? '+' : ''}${fixedDp(g, 2)}σ<br/>Inflation surprise: ${inf >= 0 ? '+' : ''}${fixedDp(inf, 2)}σ`,
      },
      xAxis: {
        type: 'value',
        name: 'Growth (σ)',
        nameLocation: 'middle',
        nameGap: 20,
        min: -bound,
        max: bound,
        ...ax,
      },
      yAxis: {
        type: 'value',
        name: 'Inflation (σ)',
        min: -bound,
        max: bound,
        ...ax,
      },
      series: [
        {
          type: 'scatter',
          silent: true,
          data: [],
          markArea: {
            silent: true,
            label: { show: true, position: 'inside', fontSize: 10, fontWeight: 600, color: theme.mutedText },
            data: [
              [{ name: 'STAGFLATION', xAxis: -bound, yAxis: 0, itemStyle: { color: alpha(theme.red, 0.06) } }, { xAxis: 0, yAxis: bound }],
              [{ name: 'REFLATION', xAxis: 0, yAxis: 0, itemStyle: { color: alpha(theme.series[0], 0.06) } }, { xAxis: bound, yAxis: bound }],
              [{ name: 'SLOWDOWN', xAxis: -bound, yAxis: -bound, itemStyle: { color: alpha(theme.amber, 0.06) } }, { xAxis: 0, yAxis: 0 }],
              [{ name: 'GOLDILOCKS', xAxis: 0, yAxis: -bound, itemStyle: { color: alpha(theme.green, 0.06) } }, { xAxis: bound, yAxis: 0 }],
            ],
          },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: alpha(theme.borderStrong, 0.9), width: 1.2 },
            label: { show: false },
            data: [{ xAxis: 0 }, { yAxis: 0 }],
          },
        },
        {
          name: 'Current Environment',
          type: 'effectScatter',
          rippleEffect: { brushType: 'stroke', scale: 3.2 },
          symbolSize: 11,
          itemStyle: { color: dotColor, shadowBlur: 10, shadowColor: alpha(dotColor, 0.5) },
          data: [[Number(fixedDp(g, 2)), Number(fixedDp(inf, 2))]],
        },
      ],
    };
  }, [current, data, theme]);

  return (
    <div id="quadrants" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><Grid2x2 className="w-3 h-3" /></span>
          <h2 className="section-title">Growth/Inflation Quadrants</h2>
          {data && (
            <DataLineagePopover
              lineage={{
                source: data.source,
                fetched_at: data.as_of,
                formula: 'Growth surprise (z) × Inflation surprise (z) vs trailing trend → quadrant + playbook',
                notes: data.citation,
              }}
            />
          )}
        </div>
        <button onClick={() => void load()} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !data && <div className="p-3 text-2xs text-text-tertiary">Classifying environment…</div>}
      {!loading && reason && <div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {reason}</div>}

      {data && current && (
        <div className="space-y-3">
          {/* Interactive 2D Quadrant Coordinate Map + 2x2 Matrix */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
            {mapOption && (
              <div className="lg:col-span-7 rounded-lg border border-border bg-surface-1 p-2">
                <EChart height={215} ariaLabel="Growth vs inflation surprise quadrant map" option={mapOption} />
              </div>
            )}
            <div className="lg:col-span-5 flex flex-col justify-between gap-2.5">
              {/* 2×2 grid matching geometric orientation: top = high inflation, right = high growth */}
              <div className="grid grid-cols-2 gap-1.5">
                {CELLS.map((c) => {
                  const active = c === current;
                  return (
                    <div
                      key={c}
                      title={HINT[c]}
                      className={`rounded-md p-2.5 border text-center transition-colors ${
                        active ? 'border-bloomberg bg-bloomberg/15 shadow-sm' : 'border-border-subtle bg-surface-1'
                      }`}
                    >
                      <div className={`text-xs font-bold ${active ? 'text-bloomberg' : 'text-text-tertiary'}`}>{LABEL[c] ?? c}</div>
                      <div className="mt-0.5 text-[10px] text-text-tertiary">{HINT[c].split(' (')[0]}</div>
                    </div>
                  );
                })}
              </div>

              {/* Surprise axes */}
              <div className="grid grid-cols-2 gap-2 text-2xs">
                <div className="rounded-md p-2.5 border border-border bg-surface-1">
                  <div className="text-text-tertiary uppercase tracking-wider">Growth surprise</div>
                  <div className={`mt-0.5 font-mono font-bold text-base tabular-nums ${data.growth_surprise >= 0 ? 'text-green' : 'text-red'}`}>
                    {data.growth_surprise >= 0 ? '+' : ''}
                    {fixedDp(data.growth_surprise, 2)}σ
                  </div>
                </div>
                <div className="rounded-md p-2.5 border border-border bg-surface-1">
                  <div className="text-text-tertiary uppercase tracking-wider">Inflation surprise</div>
                  <div className={`mt-0.5 font-mono font-bold text-base tabular-nums ${data.inflation_surprise >= 0 ? 'text-amber' : 'text-green'}`}>
                    {data.inflation_surprise >= 0 ? '+' : ''}
                    {fixedDp(data.inflation_surprise, 2)}σ
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Playbook */}
          {data.playbook && (
            <div className="rounded-lg border border-border-subtle bg-surface-2/40 p-2.5 text-2xs space-y-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-green font-semibold uppercase tracking-wider mr-1">Favored:</span>
                {(data.playbook.favored || []).map((a) => (
                  <span key={a} className="rounded border border-green/30 bg-green/10 px-1.5 py-0.5 font-mono text-green">
                    {a}
                  </span>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-red font-semibold uppercase tracking-wider mr-1">Unfavored:</span>
                {(data.playbook.unfavored || []).map((a) => (
                  <span key={a} className="rounded border border-red/30 bg-red/10 px-1.5 py-0.5 font-mono text-red">
                    {a}
                  </span>
                ))}
              </div>
              {data.playbook.note && <div className="text-text-tertiary pt-0.5">{data.playbook.note}</div>}
            </div>
          )}

          {/* Cross-validation vs 6-regime */}
          {xv && (
            <div className={`flex items-start gap-2 rounded-md text-2xs p-2.5 border ${agrees ? 'border-green/30 bg-green/5' : 'border-amber/40 bg-amber-dim'}`}>
              {agrees ? <CheckCircle2 className="w-3.5 h-3.5 text-green shrink-0" /> : <AlertTriangle className="w-3.5 h-3.5 text-amber shrink-0" />}
              <span className="text-text-secondary">
                Cross-validation vs 6-regime ({data.regime_6}): {xv}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
