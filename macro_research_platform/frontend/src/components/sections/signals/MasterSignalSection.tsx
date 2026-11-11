// Phase 8 — Master Signal Section (Redesigned) + Phase 1E Store Integration
// The centrepiece using macroStore ensemble data

import { Activity } from 'lucide-react';
import { cn } from '@/lib/utils';
import { AnimatedValue } from '@/components/ui';
import { useMacroStore } from '@/store/macroStore';
import { fmtConviction, fmtSignal } from '@/utils/format';
import type { EnsembleSignalData } from '@/types';

interface MasterSignalSectionProps {
  data?: EnsembleSignalData;
}

export function MasterSignalSection({ data }: MasterSignalSectionProps) {
  // Use macro store for live ensemble data
  const ensemble = useMacroStore((state) => state.ensemble);
  // raw ensemble: per-input evidence status/weights and the independence-adjusted agreement
  const ensRaw = useMacroStore((state) => (state.fullDashboard as any)?.ensemble) as any;
  const isLoading = useMacroStore((state) => state.meta.dataStatus === 'loading');

  if (isLoading && !data) {
    return (
      <div className="h-22 bg-surface-2 border-b border-border p-4">
        <div className="flex items-center gap-2 text-text-tertiary">
          <Activity className="w-4 h-4 animate-pulse" />
          <span className="text-xs">Initializing ensemble models...</span>
        </div>
      </div>
    );
  }

  // Prioritize store data, fallback to props
  // Missing inputs stay missing: a 0 score reads "neutral", a 1.0x budget "full risk".
  const scoreRaw: number | null = ensemble.score ?? data?.ensembleScore ?? null;
  const score = scoreRaw ?? 0;                                  // for geometry only
  const conviction = ensemble.conviction ?? data?.conviction ?? 'neutral';
  const agreement: number | null = ensemble.agreement ?? data?.agreementRatio ?? null;
  const riskBudget: number | null = ensemble.riskBudget ?? data?.riskBudgetFinal ?? null;
  // Prefer the live ensemble mode ("Dynamic"/"Adaptive") from the store; fall back
  // to the legacy adaptiveWeightingActive prop.
  const weightingLabel =
    ensemble.mode ?? (data?.adaptiveWeightingActive ? 'Adaptive' : 'Static');

  // Derive signal from score
  const getSignalFromScore = (s: number): string => {
    if (s > 0.6) return 'Strong Risk-On';
    if (s > 0.2) return 'Risk-On';
    if (s < -0.6) return 'Strong Risk-Off';
    if (s < -0.2) return 'Risk-Off';
    return 'Neutral';
  };

  const signal = data?.ensembleSignal ?? (scoreRaw == null ? 'Unavailable' : getSignalFromScore(scoreRaw));

  const getSignalColor = (sig: string) => {
    if (sig.includes('Strong Bullish') || sig.includes('Risk-On')) {
      return { color: 'text-green', bg: 'bg-green', border: 'border-green' };
    }
    if (sig.includes('Bullish')) {
      return { color: 'text-green', bg: 'bg-green', border: 'border-green' };
    }
    if (sig.includes('Strong Bearish') || sig.includes('Risk-Off')) {
      return { color: 'text-red', bg: 'bg-red', border: 'border-red' };
    }
    if (sig.includes('Bearish')) {
      return { color: 'text-red', bg: 'bg-red', border: 'border-red' };
    }
    return { color: 'text-text-secondary', bg: 'bg-text-tertiary', border: 'border-text-tertiary' };
  };

  const signalColors = getSignalColor(signal);

  // Calculate position on -1 to +1 scale
  const scalePosition = ((score + 1) / 2) * 100;

  // Model agreement dots from prop data
  const modelDots = data?.modelBreakdown?.map((m: any) => ({
    signal: m.signal,
    color: m.signal.includes('Bullish') || m.signal.includes('Risk-On') ? 'green' :
           m.signal.includes('Bearish') || m.signal.includes('Risk-Off') ? 'red' : 'neutral'
  })) ?? [];

  // Get conviction display
  const convictionDisplay = fmtConviction(conviction);

  return (
    <div className="h-22 bg-surface-2 border-b border-border">
      <div className="h-full flex items-center px-4 gap-6">
        {/* Left: Ensemble Signal */}
        <div className="w-44 flex-shrink-0">
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-0.5">
            Composite signal
          </div>
          <div className={cn('text-xl font-mono font-bold', signalColors.color)}>
            {signal}
          </div>
          <div className="text-xs text-text-secondary mt-0.5">
            {modelDots.length > 0
              ? `${modelDots.length} model${modelDots.length === 1 ? '' : 's'} · ${weightingLabel}`
              : weightingLabel}
          </div>
        </div>

        {/* Center: Score Scale Bar */}
        <div className="flex-1 max-w-md">
          {/* Three anchors, never wrapped: five labels collided once the scale was narrower than ~420px. */}
          <div className="flex items-center justify-between text-2xs text-text-tertiary mb-1 whitespace-nowrap">
            <span>Risk-off</span>
            <span className="text-text-secondary">Neutral</span>
            <span>Risk-on</span>
          </div>

          {/* Scale track */}
          <div className="relative h-1 bg-surface-4">
            {/* Tick marks */}
            <div className="absolute inset-0 flex justify-between pointer-events-none">
              {[0, 25, 50, 75, 100].map((pos) => (
                <div
                  key={pos}
                  className="w-px h-2 -mt-0.5 bg-border-strong"
                  style={{ marginLeft: pos === 0 ? 0 : undefined, marginRight: pos === 100 ? 0 : undefined }}
                />
              ))}
            </div>

            {/* Position marker */}
            {scoreRaw != null && <div
              className={cn(
                'absolute top-1/2 -translate-y-1/2 w-3 h-3 rounded-full border-2 border-surface-2 transition-all duration-500',
                score > 0 ? 'bg-green' : 'bg-red'
              )}
              style={{ left: `${Math.max(0, Math.min(100, scalePosition))}%`, transform: `translate(-50%, -50%)` }}
            />}
          </div>

          <div className="flex items-center justify-between text-xs mt-2">
            <span className={cn('font-mono font-bold', score < 0 ? signalColors.color : 'text-text-tertiary')}>
              {score < 0 ? (
                fmtSignal(score)
              ) : '—'}
            </span>
            <span className={cn('font-mono font-bold', score > 0 ? signalColors.color : 'text-text-tertiary')}>
              {score > 0 ? (
                fmtSignal(score)
              ) : '—'}
            </span>
          </div>
        </div>

        {/* Right: Metrics */}
        <div className="flex items-center gap-6">
          {/* Conviction */}
          <div className="text-right">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-0.5">
              Conviction
            </div>
            <div className={cn('text-sm font-mono font-bold', convictionDisplay.colorClass)}>
              {convictionDisplay.text.toUpperCase()}
            </div>
          </div>

          {/* Agreement */}
          <div className="text-right">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-0.5"
              title={ensRaw?.effectiveVotes != null
                ? `Each data driver counted once (${ensRaw.effectiveVotes} independent drivers: ${Object.entries(ensRaw.driverShares ?? {}).map(([d, v]) => `${d} ${Math.round((v as number) * 100)}% bullish`).join(', ')}). Raw vote share ${Math.round((ensRaw.rawAgreement ?? 0) * 100)}%.`
                : undefined}>
              Agreement{ensRaw?.effectiveVotes != null && <span className="normal-case"> · {ensRaw.effectiveVotes} drivers</span>}
            </div>
            <div className={cn(
              'text-sm font-mono font-bold',
              agreement == null ? 'text-text-tertiary' : agreement >= 0.8 ? 'text-green' : agreement >= 0.6 ? 'text-amber' : 'text-red'
            )}>
              {agreement == null ? '—' : (
                <AnimatedValue
                  value={agreement * 100}
                  decimals={0}
                  suffix="%"
                  colorize={false}
                />
              )}
            </div>
          </div>

          {/* Risk Budget */}
          <div className="text-right">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-0.5">
              Risk budget
            </div>
            <div className="text-sm font-mono font-bold text-text-primary">
              {riskBudget == null ? '—' : <AnimatedValue value={riskBudget} decimals={2} suffix="x" colorize={false} />}
            </div>
          </div>

          {/* Model Agreement Dots */}
          {modelDots.length > 0 && (
            <div className="text-right">
              <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">
                Model alignment
              </div>
              <div className="flex gap-1">
                {modelDots.map((dot, i) => (
                  <div
                    key={i}
                    className={cn(
                      'w-2 h-2 rounded-full',
                      dot.color === 'green' ? 'bg-green' :
                      dot.color === 'red' ? 'bg-red' : 'bg-text-tertiary'
                    )}
                    title={dot.signal}
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
