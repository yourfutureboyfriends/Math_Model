// Phase 8 — Correlation Regime Adjustment Section (Redesigned)
// Correlation regime monitor with terminal aesthetic

import { AlertTriangle, GitBranch, Link2, Unlink } from 'lucide-react';
import { BarList } from '@/components/ui/BarList';
import { ComputedTag } from '@/components/ui/ComputedTag';
import { useMacroStore } from '@/store/macroStore';
import { fixedDp } from '@/lib/format';

export function CorrelationRegimeSection() {
  // Get correlation data from store
  const data = useMacroStore((state) => state.correlationRegime);

  if (!data) {
    return (
      <div className="terminal-section">
        <div className="section-header mb-3">
          <div className="section-header-left">
            <span className="section-tag" aria-hidden />
            <h2 className="section-title">Stock–Bond Correlation</h2>
          </div>
        </div>
        <div className="p-4 text-text-secondary text-sm">No correlation data available</div>
      </div>
    );
  }

  // Safe destructuring with defaults
  const currentRegime = data?.currentRegime ?? 'STANDARD';
  const switchTriggered = data?.switchTriggered ?? false;
  const equityBondCorrelation: number | null = data?.equityBondCorrelation ?? null;
  const fallbackStrategy = data?.fallbackStrategy ?? 'STANDARD';
  const correlations = data?.correlations ?? [];
  const normalWeights = data?.riskParityAdjustment?.normalWeights ?? {};
  const adjustedWeights = data?.riskParityAdjustment?.adjustedWeights ?? {};
  const riskParityRationale = data?.riskParityAdjustment?.rationale ?? '';

  const getCorrelationIcon = (correlation: number) => {
    if (Math.abs(correlation) > 0.3) return <Link2 className="w-3 h-3 text-red" />;
    return <Unlink className="w-3 h-3 text-green" />;
  };

  const getCorrelationColor = (correlation: number) => {
    if (correlation > 0.3) return 'text-red';
    if (correlation > 0) return 'text-amber';
    if (correlation > -0.3) return 'text-green';
    return 'text-blue';
  };

  const getRegimeTag = (regime: string) => {
    return regime === 'positive' ? 'signal-tag bearish' : 'signal-tag bullish';
  };

  return (
    <div className="terminal-section">
      {/* Section Header */}
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Stock–Bond Correlation</h2>
          <span className={`section-meta ${switchTriggered ? 'text-red' : 'text-green'}`}>
            {(currentRegime ?? '').replace(/_/g, ' ').toUpperCase()}
          </span>
        </div>
        <ComputedTag section="correlationRegime" />
      </div>

      <div className="space-y-3">
        {/* Current Regime Header */}
        <div className={`p-3 border ${switchTriggered ? 'bg-red-dim border-red' : 'bg-green-dim border-green'}`}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <GitBranch className={`w-4 h-4 ${switchTriggered ? 'text-red' : 'text-green'}`} />
              <div>
                <div className="text-2xs text-text-tertiary uppercase tracking-wider">Current Regime</div>
                <div className={`text-xl font-mono font-bold ${switchTriggered ? 'text-red' : 'text-green'}`}>
                  {(currentRegime ?? '').replace(/_/g, ' ').toUpperCase()}
                </div>
              </div>
            </div>
            <div className="text-right">
              <div className="text-2xs text-text-tertiary">Equity-Bond ρ</div>
              <div className={`text-base font-mono ${equityBondCorrelation == null ? 'text-text-tertiary' : getCorrelationColor(equityBondCorrelation)}`}>
                {equityBondCorrelation == null ? '—' : fixedDp(equityBondCorrelation, 3)}
              </div>
            </div>
          </div>

          {switchTriggered && (
            <div className="mt-2 p-2 border border-red bg-red/10 flex items-center gap-2">
              <AlertTriangle className="w-3 h-3 text-red" />
              <span className="text-xs text-red">Switch: {(fallbackStrategy ?? '').replace(/_/g, ' ')}</span>
            </div>
          )}
        </div>

        {/* Rolling Correlations */}
        <div className="border border-border bg-surface-1">
          <div className="px-3 py-1.5 border-b border-border-subtle bg-surface-2">
            <span className="text-2xs text-text-tertiary uppercase tracking-wider">60-Day Rolling Correlations</span>
          </div>
          {correlations.filter((c: any) => typeof c?.correlation60d === 'number').length > 1 && (
            <div className="p-2 border-b border-border-subtle">
              <BarList title="60-day correlation by pair, ranked" diverging max={1} labelWidth="8rem" fmt={(v) => `${v >= 0 ? '+' : ''}${fixedDp(v, 2)}`}
                data={correlations.filter((c: any) => typeof c?.correlation60d === 'number')
                  .sort((a: any, b: any) => b.correlation60d - a.correlation60d)
                  .map((c: any) => ({ label: c.assetPair, value: c.correlation60d, note: c.regime }))} />
            </div>
          )}
          <div className="p-2 space-y-2">
            {correlations.map((corr) => (
              <div key={corr?.assetPair ?? 'unknown'} className="p-2 border border-border-subtle bg-surface-2">
                <div className="flex items-center justify-between mb-1">
                  <span className="text-xs font-medium text-text-primary">{corr?.assetPair ?? 'Unknown'}</span>
                  {corr?.correlation60d != null && getCorrelationIcon(corr.correlation60d)}
                </div>
                <div className="flex items-center gap-2">
                  <span className={`text-base font-mono font-bold ${corr?.correlation60d == null ? 'text-text-tertiary' : getCorrelationColor(corr.correlation60d)}`}>
                    {corr?.correlation60d == null ? '—' : `${corr.correlation60d > 0 ? '+' : ''}${fixedDp(corr.correlation60d, 3)}`}
                  </span>
                  <span className={getRegimeTag(corr?.regime ?? 'neutral')}>
                    {corr?.regime ?? 'n/a'}
                  </span>
                </div>
                <p className="text-2xs text-text-secondary mt-1">{corr?.interpretation ?? ''}</p>
              </div>
            ))}
          </div>
        </div>

        {/* Risk Parity Adjustment */}
        <div className="p-3 border border-border bg-surface-1">
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2">Risk Parity Adjustment</div>

          <div className="grid grid-cols-2 gap-3 mb-2">
            <div>
              <div className="text-2xs text-text-tertiary mb-1">Standard</div>
              <div className="space-y-1">
                {Object.entries(normalWeights).map(([asset, weight]) => (
                  <div key={asset} className="flex items-center justify-between text-xs">
                    <span className="text-text-secondary capitalize">{asset}</span>
                    <span className="font-mono text-text-primary">{weight != null ? `${fixedDp(((weight as number) * 100), 0)}%` : '—'}</span>
                  </div>
                ))}
              </div>
            </div>

            <div>
              <div className="text-2xs text-text-tertiary mb-1">{switchTriggered ? 'Adjusted' : 'Current'}</div>
              <div className="space-y-1">
                {Object.entries(adjustedWeights).map(([asset, weight]) => (
                  <div key={asset} className="flex items-center justify-between text-xs">
                    <span className="text-text-secondary capitalize">{asset}</span>
                    <span className={`font-mono ${switchTriggered && weight !== normalWeights[asset] ? 'text-amber' : 'text-text-primary'}`}>
                      {weight != null ? `${fixedDp(((weight as number) * 100), 0)}%` : '—'}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <p className="text-xs text-text-secondary border-t border-border-subtle pt-2">
            {riskParityRationale}
          </p>
        </div>
      </div>
    </div>
  );
}
