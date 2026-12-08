/**
 * AnomaliesStripSection — Phase 3 system-wide anomaly strip, pinned to the top of Overview.
 *
 * Lists every tracked metric currently outside 2σ of its own history, ranked by |z-score|,
 * so extremes surface without being asked for. Reads /api/v1/anomalies.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { AnomalyBadge } from '@/components/ui/AnomalyBadge';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { openChart } from '@/components/ui/ChartModal.lib';
import { errorMessage } from '@/lib/errors';
import type { AnomaliesResponse } from '@/types/macro';

export function AnomaliesStripSection() {
  const [data, setData] = useState<AnomaliesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [reason, setReason] = useState<string | null>(null);
  const mountedRef = useRef(true);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);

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
      const r = await fetch('/api/v1/anomalies', { signal: ctrl.signal });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const res = (await r.json()) as AnomaliesResponse & { available?: boolean; reason?: string };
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

  const metrics = data?.metrics ?? [];
  const flagged = metrics.filter((m) => m.is_anomalous);
  const fmt = (m: AnomaliesResponse['metrics'][number]) =>
    m.unit === '$' ? `$${m.current.toLocaleString()}` : m.current.toLocaleString();

  return (
    <div id="anomalies" className="terminal-section">
      <div className="section-header mb-2">
        <div className="section-header-left">
          <span className="section-tag"><Activity className="w-3 h-3" /></span>
          <h2 className="section-title">Anomalies</h2>
          {data && (
            <span
              className={`ml-2 rounded text-2xs font-mono px-1.5 py-0.5 border ${
                flagged.length ? 'text-amber border-amber/40 bg-amber-dim' : 'text-green border-green/30 bg-green/5'
              }`}
            >
              {flagged.length ? `${flagged.length} outside 2σ` : 'all within range'}
            </span>
          )}
        </div>
        <button onClick={() => void load()} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !data && <div className="p-2 text-2xs text-text-tertiary">Scanning metrics…</div>}
      {!loading && reason && <div className="p-2 text-2xs text-amber">Unavailable — {reason}</div>}

      {data && (
        <div className="workspace-controls flex flex-wrap gap-2">
          {(flagged.length ? flagged : metrics.slice(0, 4)).map((m) => (
            <div
              key={m.ticker}
              className={`flex items-center gap-2 rounded-md px-2.5 py-1.5 border text-xs transition-colors ${
                m.is_anomalous ? 'border-amber/40 bg-amber-dim' : 'border-border bg-surface-1 hover:border-bloomberg/40'
              }`}
            >
              <button
                type="button"
                onClick={() => openChart(m.ticker, `${m.metric} (${m.ticker})`)}
                title={`Chart ${m.metric} — ${m.ticker}`}
                className="flex items-center gap-2 hover:text-bloomberg"
              >
                <span className="font-mono text-text-secondary uppercase text-2xs tracking-wider">{m.metric}</span>
                <span className="font-mono font-bold text-text-primary tabular-nums">{fmt(m)}</span>
              </button>
              <AnomalyBadge zScore={m.z_score} isAnomalous={m.is_anomalous} />
              <span className="text-2xs text-text-tertiary">μ {m.historical_mean.toLocaleString()}</span>
              <DataLineagePopover
                lineage={{
                  value: m.current,
                  raw_value: m.current,
                  source: `yfinance · ${m.ticker}`,
                  fetched_at: data.as_of,
                  staleness_threshold_seconds: 3600,
                  formula: `z = (current − μ${m.historical_mean}) / σ${m.historical_std} over ${m.observations} obs → ${m.z_score >= 0 ? '+' : ''}${m.z_score}σ`,
                  notes: m.is_anomalous ? 'Flagged: |z| > 2 (outside normal range)' : 'Within 2σ of history',
                }}
              />
            </div>
          ))}
          {!flagged.length && (
            <span className="self-center text-2xs text-text-tertiary">
              No metric outside 2σ — showing highest deviations. Source: {data.source}, {data.window}d.
            </span>
          )}
        </div>
      )}
    </div>
  );
}
