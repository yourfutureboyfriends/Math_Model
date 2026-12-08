/**
 * RegimeOutlookSection — Phase 6B regime-transition early-warning.
 *
 * Turns the static current-regime label into a forward-looking statement: the empirical
 * next-period probability of staying vs shifting, ranked, with implied persistence.
 * Reads /api/v1/regime-transition with bounded cleanup.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { AlertTriangle, GitBranch, RefreshCw } from 'lucide-react';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { errorMessage } from '@/lib/errors';
import type { RegimeOutlookResponse } from '@/types/macro';

export function RegimeOutlookSection() {
  const [data, setData] = useState<RegimeOutlookResponse | null>(null);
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
      const r = await fetch('/api/v1/regime-transition', { signal: ctrl.signal });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const res = (await r.json()) as RegimeOutlookResponse & { available?: boolean; reason?: string };
      if (!mountedRef.current) return;
      if (!res.available) {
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

  const o = data?.outlook;
  const change = o?.most_likely_change;
  const pctChange = change ? Math.round(change.prob * 100) : 0;
  const warn = pctChange >= 25;

  const chartOption = useMemo<EChartsCoreOption | null>(() => {
    if (!data || !o?.ranked?.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 44, top: 8, bottom: 8, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { type: 'value', min: 0, max: 100, show: false },
      yAxis: {
        type: 'category',
        inverse: true,
        data: o.ranked.map((r) => r.regime),
        ...ax,
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 16,
          data: o.ranked.map((r) => {
            const isCurrent = r.regime === data.current_regime;
            return {
              value: Math.round(r.prob * 100),
              itemStyle: {
                borderRadius: [0, 4, 4, 0],
                color: isCurrent ? theme.accent : alpha(theme.series[0], 0.75),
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
  }, [data, o, theme]);

  return (
    <div id="regime-outlook" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><GitBranch className="w-3 h-3" /></span>
          <h2 className="section-title">Regime Outlook</h2>
          <span className="section-meta">
            growth×inflation quadrant
            {data?.cycle_regime ? (
              <>
                {' '}· complements cycle regime <span className="text-text-secondary">{String(data.cycle_regime)}</span>
              </>
            ) : (
              ' model'
            )}
          </span>
          {data && (
            <DataLineagePopover
              lineage={{
                source: data.source,
                fetched_at: data.as_of,
                formula: `Empirical P(next|current) over ${data.months_analysed} monthly regime classifications`,
                notes: data.note,
              }}
            />
          )}
        </div>
        <button onClick={() => void load()} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !data && <div className="p-3 text-2xs text-text-tertiary">Computing transition probabilities…</div>}
      {!loading && reason && <div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {reason}</div>}

      {data && o && (
        <div className="space-y-3">
          {/* Early-warning headline */}
          <div className={`rounded-lg p-3 border ${warn ? 'border-amber/50 bg-amber-dim' : 'border-border bg-surface-1'}`}>
            <div className="flex items-center gap-2">
              {warn && <AlertTriangle className="w-4 h-4 text-amber shrink-0" />}
              <span className="text-sm text-text-primary">
                {change ? (
                  <>
                    Current quadrant <span className="font-bold text-bloomberg">{data.current_regime}</span> —{' '}
                    <span className={`font-bold font-mono ${warn ? 'text-amber' : 'text-text-primary'}`}>{pctChange}%</span> probability of
                    shifting to <span className="font-bold">{change.to}</span> next month
                  </>
                ) : (
                  <>
                    Current quadrant <span className="font-bold text-bloomberg">{data.current_regime}</span> — no recorded transitions
                  </>
                )}
              </span>
            </div>
            <div className="text-2xs text-text-tertiary mt-1">
              Stay probability {o.stay_prob != null ? `${Math.round(o.stay_prob * 100)}%` : '—'} · expected persistence ≈{' '}
              {o.expected_persistence_periods ?? '—'} months · {data.months_analysed} months analysed
            </div>
          </div>

          {/* Forward probability distribution graphic */}
          {chartOption && (
            <div className="rounded-lg border border-border bg-surface-1 p-2.5">
              <div className="mb-1 text-2xs font-semibold text-text-tertiary uppercase tracking-wider">
                Next-period probabilities (from {data.current_regime})
              </div>
              <EChart
                height={Math.max(108, o.ranked.length * 26 + 16)}
                ariaLabel="Next-period regime transition probabilities"
                option={chartOption}
              />
            </div>
          )}
          <div className="text-2xs text-text-tertiary">{data.note}</div>
        </div>
      )}
    </div>
  );
}
