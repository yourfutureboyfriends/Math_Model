// Data health — contracted headline series (source chain, freshness, provenance) and per-source telemetry
// (calls, error rate, cache hit rate, latency, last success / error), from /api/v1/data/health (api/data_layer.py).
import { useCallback, useEffect, useState } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import { apiCall } from '@/lib/http';
import { cn } from '@/lib/utils';
import { pct } from '@/lib/format';
import { type Provenance, provenanceTitle } from '@/lib/provenance';

export interface SeriesResolution {
  id: string; label: string; value: number | null; units: string; status: 'ok' | 'degraded' | 'unavailable';
  reasons: string[]; provenance: Provenance | null;
}
export interface ContractRow {
  id: string; label: string; units: string; frequency: string; release_lag_days: number; expected_range: [number, number];
  freshness_days: number; sources: { name: string; ref: string }[]; last: SeriesResolution | null; resolved_at: string | null;
}
export interface SourceTelemetry {
  source: string; calls: number; errors: number; cache_hits: number; error_rate: number | null; cache_hit_rate: number | null;
  latency_p50_ms: number | null; latency_p95_ms: number | null; last_success: string | null; last_error: string | null; last_error_at: string | null;
}
export interface DataHealth { series: ContractRow[]; sources: SourceTelemetry[]; as_of: string }

const TONE = { ok: 'text-green', degraded: 'text-amber', unavailable: 'text-red' } as const;
const t = (s?: string | null) => (s ? s.slice(0, 19).replace('T', ' ') : '—');

export function DataHealthPanel() {
  const [d, setD] = useState<DataHealth | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async (resolve = false) => {
    setBusy(true); setErr(null);
    try { setD(await apiCall<DataHealth>(resolve ? '/api/v1/data/health/resolve' : '/api/v1/data/health', resolve ? 'POST' : 'GET')); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  return (
    <div className="p-3 bg-surface-1 border border-border space-y-3" aria-busy={busy}>
      <div className="flex items-center gap-2">
        <h3 className="text-sm font-semibold text-text-primary">Data health</h3>
        <span className="text-2xs text-text-tertiary">contracts, fallbacks and source telemetry · {d ? `as of ${t(d.as_of)} UTC` : ''}</span>
        <button onClick={() => load(true)} disabled={busy} className="ml-auto inline-flex items-center gap-1 px-2 py-1 text-2xs border border-border hover:border-bloomberg disabled:opacity-50">
          {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}Resolve now
        </button>
      </div>
      {err && (
        <div role="alert" className="text-2xs text-red">Data health unavailable: {err}{' '}
          <button onClick={() => load()} className="underline">retry</button></div>)}
      {!d && !err && <div className="text-2xs text-text-tertiary flex items-center gap-1"><Loader2 className="w-3 h-3 animate-spin" />Loading…</div>}
      {d && (
        <>
          <div className="overflow-x-auto"><table className="w-full text-2xs">
            <thead><tr className="text-left text-text-tertiary"><th>Series</th><th>Status</th><th className="text-right">Value</th><th>Source (chain)</th><th>As of</th><th>Freshness</th></tr></thead>
            <tbody>{d.series.map((s) => (
              <tr key={s.id} className="border-t border-border-subtle align-top">
                <td className="text-text-primary">{s.label}<div className="text-text-tertiary">{s.frequency} · {s.units} · lag ~{s.release_lag_days}d</div></td>
                <td className={cn(s.last ? TONE[s.last.status] : 'text-text-tertiary')}>
                  {s.last ? s.last.status : 'not resolved yet'}
                  {s.last?.reasons.map((r) => <div key={r} className="text-text-tertiary max-w-[22rem]">{r}</div>)}
                </td>
                <td className="text-right font-mono" title={provenanceTitle(s.last?.provenance)}>{s.last?.value == null ? '—' : s.last.value.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                <td>{s.sources.map((x, i) => (
                  <span key={x.name} className={cn(s.last?.provenance?.source === x.name && 'text-text-primary font-semibold')} title={x.ref}>{i ? ' → ' : ''}{x.name}</span>))}</td>
                <td className="font-mono">{s.last?.provenance?.as_of ?? '—'}</td>
                <td className="text-text-tertiary">≤ {s.freshness_days}d</td>
              </tr>))}
            </tbody></table></div>
          <div className="overflow-x-auto"><table className="w-full text-2xs">
            <thead><tr className="text-left text-text-tertiary"><th>Source</th><th className="text-right">Calls</th><th className="text-right">Error rate</th><th className="text-right">Cache hits</th><th className="text-right">p50 / p95 ms</th><th>Last success</th><th>Last error</th></tr></thead>
            <tbody>
              {d.sources.length === 0 && <tr><td colSpan={7} className="text-text-tertiary py-1">No source calls since the server started — press Resolve now.</td></tr>}
              {d.sources.map((s) => (
                <tr key={s.source} className="border-t border-border-subtle">
                  <td className="text-text-primary">{s.source}</td><td className="text-right font-mono">{s.calls}</td>
                  <td className={cn('text-right font-mono', (s.error_rate ?? 0) > 0.2 && 'text-red')}>{s.error_rate == null ? '—' : pct(s.error_rate)}</td>
                  <td className="text-right font-mono">{s.cache_hit_rate == null ? '—' : pct(s.cache_hit_rate)}</td>
                  <td className="text-right font-mono whitespace-nowrap">{s.latency_p50_ms ?? '—'} / {s.latency_p95_ms ?? '—'}</td>
                  <td className="font-mono whitespace-nowrap">{t(s.last_success)}</td>
                  <td className="text-text-tertiary truncate max-w-[18rem]" title={s.last_error ?? ''}>{s.last_error ? `${t(s.last_error_at)} · ${s.last_error}` : '—'}</td>
                </tr>))}
            </tbody></table></div>
        </>)}
    </div>
  );
}
