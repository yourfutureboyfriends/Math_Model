// Phase 8 — Regime Classification Section (Redesigned) + Phase 1E Store Integration
// Dense panel using macroStore for live regime data

import { cn } from '@/lib/utils';
import { ComputedTag } from '@/components/ui/ComputedTag';
import { SkeletonCard } from '@/components/ui';
import { useMacroStore } from '@/store/macroStore';
import { fmtDuration, fmtProbability, fmtRegime } from '@/utils/format';
import type { RegimeData } from '@/types';
import { RegimeCrossCheck } from './RegimeCrossCheck';
import { RegimeEvidence } from './RegimeEvidence';

interface RegimeSectionProps {
  data?: RegimeData;
}

export function RegimeSection({ data: dataProp }: RegimeSectionProps) {
  // Use macro store for live regime data; the full dashboard payload carries the
  // interpretations the store's summary doesn't keep.
  const regime = useMacroStore((state) => state.regime);
  const fullRegime: RegimeData | undefined = useMacroStore((state) => state.fullDashboard?.regime);
  const data = dataProp ?? fullRegime;
  const probs = Object.entries(regime.probabilities ?? {}).filter(([, p]) => p !== null && p !== undefined);
  const isLoading = useMacroStore((state) => state.meta.dataStatus === 'loading');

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

  // Prioritize store data, fallback to props
  const currentRegime = regime.current || data?.current;

  // Normalize confidence to a 0-100 percentage (handles string, null, undefined).
  // The store holds regime.confidence as a 0-1 fraction (e.g. 0.762); this component
  // treats confidence as a 0-100 percentage (width %, /100 for fmtProbability). Without
  // rescaling, 0.762 rendered as "1% CONFIDENCE" instead of 76%.
  const rawConfidence = regime.confidence ?? data?.confidenceScore ?? null;
  let confidence = typeof rawConfidence === 'number' ? rawConfidence
    : typeof rawConfidence === 'string' ? parseFloat(rawConfidence) || null
    : null;
  if (confidence !== null && confidence > 0 && confidence <= 1) {
    confidence = confidence * 100;  // fraction -> percentage
  }

  const duration = regime.duration ?? data?.duration;   // 0 is a real reading (a regime confirmed this month), not missing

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
      {/* Section Header */}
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
        {/* Current Regime Card */}
        <div className={cn('p-3 border', getRegimeBg(currentRegime))}>
          <div className="flex items-center justify-between mb-2">
            <div>
              <div className="text-2xs text-text-secondary uppercase tracking-wider mb-0.5">
                Current Regime
              </div>
              <div className={cn('text-lg font-mono font-bold', getRegimeColor(currentRegime))}>
                {fmtRegime(currentRegime)}
              </div>
            </div>
            <div className="text-right">
              <div className="text-2xs text-text-secondary uppercase tracking-wider mb-0.5">
                Duration
              </div>
              <div className="text-sm font-mono text-text-primary">
                {duration == null ? '—' : duration < 1 ? '< 1 month' : fmtDuration(duration)}
              </div>
            </div>
          </div>

          {/* Confidence Score Bar */}
          {confidence && (
            <div className="mt-3">
              <div className="flex items-center justify-between text-2xs mb-1">
                <span className="text-text-tertiary">Confidence</span>
                <span className="font-mono text-text-primary">{fmtProbability(confidence / 100)}</span>
              </div>
              <div className="h-1 bg-surface-4">
                <div
                  className="h-full bg-bloomberg transition-all duration-500"
                  style={{ width: `${Math.min(100, confidence)}%` }}
                />
              </div>
            </div>
          )}

          {/* Regime Probabilities from Store */}
          {probs.length > 0 && (
            <div className="mt-3 pt-3 border-t border-border-subtle">
              <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2">Probabilities</div>
              <div className="grid grid-cols-2 gap-2">
                {probs.map(([key, prob]) => (
                  prob != null && (
                    <div key={key} className="flex items-center justify-between">
                      <span className="text-xs text-text-secondary capitalize">{key}</span>
                      <span className="font-mono text-xs text-text-primary">{fmtProbability(prob)}</span>
                    </div>
                  )
                ))}
              </div>
            </div>
          )}
          <RegimeCrossCheck signalRegime={currentRegime} />
        </div>

        {/* Factor Impacts Table */}
        {data?.interpretations && data.interpretations.length > 0 && (
          <div className="border border-border bg-surface-1">
            <div className="px-3 py-2 border-b border-border-subtle bg-surface-2">
              <span className="text-2xs text-text-tertiary uppercase tracking-wider">Factor Impacts</span>
            </div>
            <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label="Scrollable data table"><table className="w-full">
              <thead>
                <tr className="border-b border-border-subtle">
                  <th className="text-left py-1.5 px-3 text-2xs text-text-tertiary uppercase font-medium">Factor</th>
                  <th className="text-left py-1.5 px-3 text-2xs text-text-tertiary uppercase font-medium">Impact</th>
                  <th className="text-right py-1.5 px-3 text-2xs text-text-tertiary uppercase font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {(data.interpretations ?? []).map((interp) => (
                  <tr key={interp.factor} className="border-b border-border-subtle last:border-0">
                    <td className="py-2 px-3 text-sm text-text-primary">{interp.factor}</td>
                    <td className="py-2 px-3 text-sm text-text-secondary">{interp.impact}</td>
                    <td className="py-2 px-3 text-right">
                      {/* An absent series arrives as impact "Unavailable" with a neutral colour.
                          Rendering that as NEUTRAL made missing data look like a dead-centre
                          reading, which is the one distinction this row has to preserve. */}
                      {/* "warning" rows (Rising inflation, Tight liquidity, Weak growth) used to fall through to
                          NEUTRAL, so the tag contradicted the reading beside it. */}
                      <span className={interp.color === 'success' ? 'signal-tag bullish' : interp.color === 'danger' ? 'signal-tag bearish'
                        : interp.color === 'warning' ? 'signal-tag warning' : 'signal-tag neutral'}>
                        {interp.color === 'success' ? 'UP' : interp.color === 'danger' ? 'DOWN' : interp.color === 'warning' ? 'WATCH'
                          : interp.impact === 'Unavailable' ? 'N/A' : 'NEUTRAL'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          </div>
        )}

        <RegimeEvidence drivers={data?.drivers} record={data?.callRecord} current={data?.current ?? ''} />

        {/* Regime History */}
        {data?.history && data.history.length > 0 && (
          <div className="p-3 border border-border bg-surface-1">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2">History</div>
            <div className="flex flex-wrap gap-1">
              {data.history.slice(-6).map((h, idx) => {
                const regimeColor = getRegimeColor(h.regime);
                const fmtRegimeDate = (d: string) => d.split('T')[0];
                const fmtRegimeName = (r: string) => {
                  const names: Record<string, string> = {
                    'Goldilocks': 'Goldilocks',
                    'Reflation': 'Reflation',
                    'Stagflation': 'Stagflation',
                    'Slowdown': 'Slowdown',
                    'Slow': 'Slowdown',
                  };
                  return names[r] || r;
                };
                return (
                  <div
                    key={idx}
                    className={cn(
                      'px-2 py-1 text-2xs font-mono',
                      regimeColor === 'text-green' ? 'text-green bg-green-dim' :
                      regimeColor === 'text-amber' ? 'text-amber bg-amber-dim' :
                      regimeColor === 'text-red' ? 'text-red bg-red-dim' :
                      regimeColor === 'text-blue' ? 'text-blue bg-blue-dim' :
                      'text-text-secondary bg-surface-2'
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
