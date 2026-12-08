// Sentiment Section + Phase 4A Format Library

import { Card } from '@/components/ui/Card';
import { useMacroStore } from '@/store/macroStore';
import { fmtChange } from '@/utils/format';
import type { SentimentRiskData } from '@/types';
import { fixedDp } from '@/lib/format';
import { AaiiEntry } from './AaiiEntry';

interface SentimentSectionProps {
  data?: SentimentRiskData;
}

export function SentimentSection({ data: dataProp }: SentimentSectionProps) {
  const _fullDash = useMacroStore((s) => s.fullDashboard);
  let data = dataProp;
  if (!data) data = _fullDash?.sentiment;
  const regime = useMacroStore((state) => state.regime);

  if (!data) {
    return (
      <div className="terminal-section">
        <div className="section-header mb-3">
          <div className="section-header-left">
            <span className="section-tag" aria-hidden />
            <h2 className="section-title">Market Sentiment</h2>
            <span className="section-meta">Regime: {regime.current ? regime.current.toUpperCase() : '—'}</span>
          </div>
        </div>
        <Card className="p-6">
          <div className="animate-pulse bg-surface-2 rounded h-32" />
        </Card>
      </div>
    );
  }

  const getRiskAppetiteColor = (score: number) => {
    if (score >= 70) return 'text-green';
    if (score >= 50) return 'text-amber';
    if (score >= 30) return 'text-amber';
    return 'text-red';
  };

  // The score is linear in VIX (score = 1 − (VIX − 10)/30), so label it with the same VIX
  // bands as the risk signal (<15 complacent, 15–20 normal, 20–25 elevated, ≥25 stress);
  // fixed 0–100 bands called VIX 15.5 "Extreme Greed" while other panels said "normal".
  const getRiskAppetiteLabel = (score: number) => {
    const vix = 10 + 30 * (1 - score / 100);
    if (vix < 12) return 'Extreme Greed';
    if (vix < 15) return 'Greed (complacent)';
    if (vix < 20) return 'Neutral';
    if (vix < 25) return 'Fear';
    return 'Extreme Fear';
  };

  const getContrarianColor = (signal: string) => {
    if (signal?.toLowerCase().includes('bull')) return 'text-green';
    if (signal?.toLowerCase().includes('bear')) return 'text-red';
    return 'text-text-secondary';
  };

  return (
    <div className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Market Sentiment</h2>
          <span className="section-meta">Regime: {regime.current ? regime.current.toUpperCase() : '—'}</span>
        </div>
      </div>

      <Card className="p-4">
        {/* Risk Appetite Score */}
        <div className="mb-4 pb-4 border-b border-border-subtle">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-text-secondary">Risk Appetite</span>
            <span className={`text-lg font-bold font-mono ${getRiskAppetiteColor(data.compositeRiskAppetite)}`}>
              {data.compositeRiskAppetite != null ? Math.round(data.compositeRiskAppetite) : '--'}
            </span>
          </div>
          <div className="w-full bg-surface-3 h-1">
            <div
              className="bg-gradient-to-r from-red via-amber to-green h-1 transition-all"
              style={{ width: `${data.compositeRiskAppetite == null ? 0 : Math.min(100, Math.max(0, data.compositeRiskAppetite))}%` }}
            />
          </div>
          <div className="mt-2 text-xs text-text-secondary">
            {data.compositeRiskAppetite == null ? 'Risk appetite unavailable' : getRiskAppetiteLabel(data.compositeRiskAppetite)}
            <span className="text-text-tertiary ml-2">— {data.regime || 'Unknown'} regime</span>
          </div>
        </div>

        {/* Gauges */}
        {data.gauges && data.gauges.length > 0 && (
          <div className="grid grid-cols-2 gap-3 mb-4 pb-4 border-b border-border-subtle">
            {data.gauges.slice(0, 4).map((gauge, idx) => (
              <div key={idx} className="bg-surface-2 p-2 rounded">
                <div className="text-2xs text-text-tertiary uppercase">{gauge.name}</div>
                <div className="flex items-baseline gap-2">
                  {gauge.format === 'ratio' ? (
                    <span className="font-mono font-medium text-text-primary">{gauge.value != null ? fixedDp(gauge.value, 2) : '—'}</span>
                  ) : gauge.format === 'points' ? (
                    <span className={`font-mono font-medium ${gauge.value > 0 ? 'text-green' : gauge.value < 0 ? 'text-red' : 'text-text-secondary'}`}>
                      {gauge.value != null ? `${gauge.value > 0 ? '+' : ''}${fixedDp(gauge.value, 1)} pts` : '—'}
                    </span>
                  ) : (
                    <span className={`font-mono font-medium ${gauge.value > 0 ? 'text-green' : gauge.value < 0 ? 'text-red' : 'text-text-secondary'}`}>
                      {fmtChange(gauge.value)}
                    </span>
                  )}
                  <span className="text-2xs text-text-tertiary">{gauge.signal}</span>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* VIX & AAII */}
        <div className="grid grid-cols-2 gap-4 mb-4">
          {data.vixTermStructure && (
            <div>
              <div className="text-2xs text-text-tertiary uppercase mb-1">VIX Term Structure</div>
              <div className="text-sm font-medium text-text-primary">
                {data.vixTermStructure.structure || '—'}
              </div>
              <div className="text-2xs text-text-secondary">
                Ratio: {data.vixTermStructure.ratio != null ? fixedDp(data.vixTermStructure.ratio, 2) : '—'}
              </div>
            </div>
          )}
          {data.aaiiSentiment && (
            <div>
              <div className="text-2xs text-text-tertiary uppercase mb-1">AAII Sentiment</div>
              <div className="text-sm font-medium text-text-primary">
                {data.aaiiSentiment.bullish != null
                  ? `${data.aaiiSentiment.bullish}% bull · ${data.aaiiSentiment.bearish}% bear`
                  : (data.aaiiSentiment.signal || '—')}
              </div>
              <div className="text-2xs text-text-secondary">
                {data.aaiiSentiment.spread != null
                  ? `Spread ${data.aaiiSentiment.spread > 0 ? '+' : ''}${data.aaiiSentiment.spread} pts · ${data.aaiiSentiment.spreadPercentile ?? '—'}th pct ${data.aaiiSentiment.percentileWeeks && data.aaiiSentiment.percentileWeeks < 52 ? `over only ${data.aaiiSentiment.percentileWeeks} weeks` : `since ${(data.aaiiSentiment.since ?? '1987').slice(0, 4)}`} · contrarian ${data.aaiiSentiment.contrarian} · week of ${data.aaiiSentiment.date}`
                  : `Spread: ${fmtChange(data.aaiiSentiment.bullBearSpread ?? null)}`}
              </div>
              <AaiiEntry blocked={Boolean(data.aaiiSentiment.downloadBlocked)} />
            </div>
          )}
          {!data.aaiiSentiment && <div><div className="text-2xs text-text-tertiary uppercase mb-1">AAII Sentiment</div><div className="text-xs text-text-tertiary">Unavailable — aaii.com blocks automated downloads.</div><AaiiEntry blocked /></div>}
        </div>

        {/* Cross Asset Momentum */}
        {data.crossAssetMomentum?.assets && data.crossAssetMomentum.assets.length > 0 && (
          <div className="mb-4">
            <div className="text-2xs text-text-tertiary uppercase mb-2">Cross Asset Momentum</div>
            <div className="flex flex-wrap gap-2">
              {data.crossAssetMomentum.assets.slice(0, 5).map((asset, idx) => (
                <span
                  key={idx}
                  className={`text-xs px-2 py-1 rounded ${
                    asset.signal?.toLowerCase().includes('bull') ? 'bg-green-dim text-green' :
                    asset.signal?.toLowerCase().includes('bear') ? 'bg-red-dim text-red' :
                    'bg-surface-3 text-text-secondary'
                  }`}
                >
                  {asset.asset}: {fmtChange(asset.momentum3m)}
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Contrarian Signal & Description */}
        <div className="pt-3 border-t border-border-subtle">
          <div className="flex items-center gap-2 mb-2">
            <span className="text-2xs text-text-tertiary uppercase">Contrarian Signal</span>
            <span className={`text-sm font-medium ${getContrarianColor(data.contrarianSignal)}`}>
              {data.contrarianSignal || 'Neutral'}
            </span>
          </div>
          <p className="text-xs text-text-secondary leading-relaxed">
            {data.description || 'No sentiment data available.'}
          </p>
        </div>
      </Card>
    </div>
  );
}
