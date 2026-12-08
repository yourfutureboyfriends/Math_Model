/**
 * FactorValidationSection — factor out-of-sample validation (Phase 4, AQR discipline).
 *
 * For each factor: in-sample vs out-of-sample R², with factors whose explanatory power does not
 * survive out-of-sample explicitly flagged UNSTABLE (overfitting), plus each factor's own max
 * drawdown so tail risk is visible. Reads /api/v1/factor-validation.
 */
import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, FlaskConical, RefreshCw } from 'lucide-react';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { FactorValidationResponse } from '@/types/signals';

export function FactorValidationSection() {
  const [data, setData] = useState<FactorValidationResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [reason, setReason] = useState<string | null>(null);

  const load = useCallback(async (attempt = 0) => {
    setLoading(true); setReason(null);
    const timeout = new Promise<null>((r) => setTimeout(() => r(null), 8000));
    try {
      const res = await Promise.race([fetch('/api/v1/factor-validation').then((r) => r.json()), timeout]);
      if (!res) { if (attempt < 6) { setTimeout(() => load(attempt + 1), Math.min(30_000, 2000 * 2 ** attempt)); return; } setReason('Timed out.'); setData(null); }
      else if (res.available === false) { setReason(res.reason || 'Unavailable.'); setData(null); }
      else setData(res);
    } catch (e) {
      if (attempt < 6) { setTimeout(() => load(attempt + 1), Math.min(30_000, 2000 * 2 ** attempt)); return; }   // network error / 5xx while the server restarts
      setReason(errorMessage(e) || 'Failed.'); setData(null); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const factors = (data?.factors ?? []).filter((f) => f.available);
  const r2Max = Math.max(0.01, ...factors.flatMap((f) => [f.in_sample_r2 ?? 0, f.out_of_sample_r2 ?? 0]));

  return (
    <div id="factor-validation" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><FlaskConical className="w-3 h-3" /></span>
          <h2 className="section-title">Factor Out-of-Sample Tests</h2>
          {data && <DataLineagePopover lineage={{ source: data.benchmark, fetched_at: data.as_of, formula: data.method, notes: data.citation }} />}
        </div>
        <button onClick={() => load()} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !data && <div className="p-3 text-2xs text-text-tertiary">Splitting in/out-of-sample…</div>}
      {!loading && reason && <div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {reason}</div>}

      {data && factors.length > 0 && (
        <div className="space-y-2">
          {/* column header */}
          <div className="flex items-center gap-2 text-2xs text-text-tertiary uppercase tracking-wider px-2">
            <span className="flex-1">Factor</span>
            <span className="w-28 hidden sm:block" title="In-sample (grey) vs out-of-sample (blue / amber) R²">IS vs OOS</span>
            <span className="w-14 text-right">R² IS</span>
            <span className="w-14 text-right">R² OOS</span>
            <span className="w-14 text-right">Max DD</span>
          </div>
          {factors.map((f) => (
            <div key={f.factor} className={`flex items-center gap-2 px-2 py-1.5 border text-xs ${f.unstable ? 'border-amber/40 bg-amber-dim' : 'border-border-subtle bg-surface-1'}`}>
              <span className="flex-1 flex items-center gap-1.5 text-text-secondary">
                {f.unstable ? <AlertTriangle className="w-3 h-3 text-amber" /> : <CheckCircle2 className="w-3 h-3 text-green" />}
                {f.factor}
              </span>
              <span className="w-28 hidden sm:flex flex-col gap-0.5" aria-hidden="true">
                <span className="h-1.5 rounded-r-sm bg-text-tertiary/60" style={{ width: `${Math.max(0, (f.in_sample_r2 ?? 0) / r2Max) * 100}%` }} />
                <span className={`h-1.5 rounded-r-sm ${f.unstable ? 'bg-amber' : 'bg-bloomberg'}`} style={{ width: `${Math.max(0, (f.out_of_sample_r2 ?? 0) / r2Max) * 100}%` }} />
              </span>
              <span className="w-14 text-right font-mono text-text-primary tabular-nums">{fixedDp(f.in_sample_r2, 2)}</span>
              <span className={`w-14 text-right font-mono tabular-nums ${f.unstable ? 'text-amber' : 'text-text-primary'}`}>{fixedDp(f.out_of_sample_r2, 2)}</span>
              <span className="w-14 text-right font-mono text-red tabular-nums">{f.factor_max_drawdown_pct}%</span>
            </div>
          ))}
          <div className={`text-2xs p-2 border ${data.n_unstable ? 'text-amber border-amber/30 bg-amber-dim' : 'text-text-tertiary border-border-subtle'}`}>{data.note}</div>
        </div>
      )}
    </div>
  );
}
