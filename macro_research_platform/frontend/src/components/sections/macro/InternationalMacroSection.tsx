// Phase 8 — International Macro Section (Redesigned)
// Global macro regime comparison with terminal aesthetic

import { Activity, AlertTriangle, ArrowRightLeft, Globe } from 'lucide-react';
import { ComputedTag } from '@/components/ui/ComputedTag';
import type { InternationalMacroData } from '@/types';
import { useMacroStore } from '@/store/macroStore';
import { fixedDp } from '@/lib/format';
import type { RegionMacroData } from '@/types/dashboard';

interface InternationalMacroSectionProps {
  data?: InternationalMacroData;
}

export function InternationalMacroSection({ data }: InternationalMacroSectionProps) {
  const _fullDash = useMacroStore((s) => s.fullDashboard);
  if (!data) data = _fullDash?.internationalMacro;

  if (!data) return null;

  // Backend returns regions as an array ([{region:'US'|'Europe'|'Asia', regime,
  // confidence, divergence}]); build a keyed lookup (with name aliases) so the grid
  // below can resolve each region instead of getting undefined off an array index.
  const regionList: RegionMacroData[] = Array.isArray(data.regions) ? data.regions : [];
  const regionByName: Record<string, RegionMacroData> = {};
  regionList.forEach((r) => { if (r?.region) regionByName[String(r.region).toLowerCase()] = r; });
  const resolveRegion = (aliases: string[]) => {
    for (const a of aliases) { if (regionByName[a]) return regionByName[a]; }
    return undefined;
  };

  const regions = [
    { key: 'US', label: 'US', flag: '🇺🇸', aliases: ['us'] },
    { key: 'EU', label: 'EU', flag: '🇪🇺', aliases: ['eu', 'europe'] },
    { key: 'UK', label: 'UK', flag: '🇬🇧', aliases: ['uk'] },
    { key: 'Japan', label: 'JP', flag: '🇯🇵', aliases: ['japan', 'asia'] },
  ] as const;

  // globalSync is the mean pairwise 60d equity-return correlation across regions — a
  // synchronisation gauge, not liquidity — so it gets its own row below.
  const globalLiquidity = data.globalLiquidityComposite;
  const globalSync: number | undefined = typeof data.globalSync === 'number' ? data.globalSync : undefined;

  const getRegimeTag = (regime: string) => {
    if (regime.includes('On') || regime.includes('Expansion')) return 'signal-tag bullish';
    if (regime.includes('Off') || regime.includes('Contraction')) return 'signal-tag bearish';
    return 'signal-tag neutral';
  };

  const getLiquidityTag = (score: number) => {
    if (score > 50) return 'signal-tag bullish';
    if (score < 30) return 'signal-tag bearish';
    return 'signal-tag warning';
  };

  return (
    <div className="terminal-section">
      {/* Section Header */}
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Regional Equity Regimes</h2>
        </div>
        <ComputedTag section="internationalMacro" />
      </div>

      <div className="space-y-3">
        {globalSync != null && (
          <div className="flex items-center justify-between p-2 bg-surface-1 border border-border">
            <span className="text-2xs text-text-tertiary uppercase tracking-wider">
              Cross-market sync (avg 60d equity corr)
            </span>
            <span className="font-mono text-sm text-text-primary">{fixedDp(globalSync, 2)}</span>
          </div>
        )}

        {/* Global Liquidity Summary */}
        {globalLiquidity != null && (
        <div className="p-3 bg-surface-1 border border-border">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Globe className="w-3 h-3 text-text-secondary" />
              <div>
                <div className="text-2xs text-text-tertiary uppercase tracking-wider">
                  Global Liquidity
                </div>
                <div className="text-xl font-mono font-bold text-text-primary">
                  {globalLiquidity != null ? fixedDp(globalLiquidity, 1) : 'N/A'}
                </div>
              </div>
            </div>
            <span className={globalLiquidity == null ? 'signal-tag neutral' : getLiquidityTag(globalLiquidity)}>
              {globalLiquidity == null ? 'n/a'
                : globalLiquidity > 50 ? 'Accommodative'
                : globalLiquidity < 30 ? 'Tight' : 'Neutral'}
            </span>
          </div>

          {/* Liquidity Gauge */}
          <div className="mt-2">
            <div className="h-1 bg-surface-4 relative">
              <div
                className="absolute top-0 bottom-0 bg-bloomberg"
                style={{ width: `${globalLiquidity ?? 0}%` }}
              />
            </div>
            <div className="flex justify-between text-2xs text-text-tertiary mt-1">
              <span>Tight</span>
              <span>Neutral</span>
              <span>Accommodative</span>
            </div>
          </div>
        </div>
        )}

        {/* Regional Comparison Grid */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
          {regions.map(({ key, label, flag, aliases }) => {
            const region = resolveRegion(aliases as unknown as string[]);
            if (!region) return null;
            return (
              <div key={key} className="p-2 bg-surface-1 border border-border">
                <div className="flex items-center gap-2 mb-2">
                  <span className="text-sm">{flag}</span>
                  <span className="text-xs font-medium text-text-primary">{label}</span>
                </div>

                <div className="space-y-1.5">
                  {/* Removed slice(0, 8) truncation */}
                  <div className="flex items-center justify-between">
                    <span className="text-2xs text-text-tertiary">Regime</span>
                    <span className={getRegimeTag(region.regime || '')}>
                      {(region.regime || 'Unknown')}
                    </span>
                  </div>

                  {typeof region.growth === 'number' && (
                    <div className="flex items-center justify-between">
                      <span className="text-2xs text-text-tertiary">Growth</span>
                      <span className={`font-mono text-xs ${region.growth > 0 ? 'text-green' : 'text-red'}`}>
                        {region.growth > 0 ? '+' : ''}{fixedDp(region.growth, 1)}%
                      </span>
                    </div>
                  )}

                  {typeof region.inflation === 'number' && (
                    <div className="flex items-center justify-between">
                      <span className="text-2xs text-text-tertiary">Inflation</span>
                      <span className="font-mono text-xs text-text-primary">
                        {fixedDp(region.inflation, 1)}%
                      </span>
                    </div>
                  )}

                  {typeof region.divergence === 'number' && (
                    <div className="flex items-center justify-between">
                      <span className="text-2xs text-text-tertiary">Divergence</span>
                      <span className="font-mono text-xs text-text-primary">
                        {fixedDp(region.divergence, 2)}
                      </span>
                    </div>
                  )}

                  {typeof region.confidence === 'number' && (
                    <div className="flex items-center justify-between">
                      <span className="text-2xs text-text-tertiary">Conf</span>
                      <div className="w-10 h-1 bg-surface-4">
                        <div
                          className="h-full bg-bloomberg"
                          style={{ width: `${region.confidence * 100}%` }}
                        />
                      </div>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Regime Divergences */}
        {data.regimeDivergences?.length > 0 && (
          <div className="p-3 border border-amber bg-amber-dim">
            <div className="flex items-center gap-2 mb-2">
              <AlertTriangle className="w-3 h-3 text-amber" />
              <span className="text-xs font-medium text-amber">
                Regime Divergences
              </span>
            </div>
            <div className="space-y-1">
              {(data.regimeDivergences ?? []).map((div, idx) => (
                <div key={idx} className="flex items-center gap-2 p-1.5 bg-surface-1">
                  <span className="text-xs text-text-secondary">{div.pair}</span>
                  <div className="flex items-center gap-2 text-2xs">
                    <span className="signal-tag neutral">{div.us}</span>
                    <ArrowRightLeft className="w-3 h-3 text-text-tertiary" />
                    <span className="signal-tag neutral">{div.other}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* FX Implications */}
        {data.fxImplications?.length > 0 && (
          <div className="border border-border bg-surface-1">
            <div className="px-3 py-1.5 border-b border-border-subtle bg-surface-2 flex items-center gap-2">
              <Activity className="w-3 h-3 text-text-tertiary" />
              <span className="text-2xs text-text-tertiary uppercase tracking-wider">FX Implications</span>
            </div>
            <div className="p-2 grid grid-cols-1 md:grid-cols-2 gap-2">
              {(data.fxImplications ?? []).map((fx, idx) => (
                <div key={idx} className="p-2 bg-surface-2 border border-border-subtle">
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-mono font-medium text-text-primary">
                      {fx.pair}
                    </span>
                    <span className={`signal-tag ${fx.bias === 'bullish' ? 'bullish' : fx.bias === 'bearish' ? 'bearish' : 'neutral'} text-2xs`}>
                      {fx.bias}
                    </span>
                  </div>
                  <p className="text-2xs text-text-secondary">{fx.reason}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Interpretation / Last Updated */}
        {data.interpretation && (
          <div className="text-2xs text-text-secondary">{data.interpretation}</div>
        )}
        {(() => {
          const d = data.lastUpdated ? new Date(data.lastUpdated) : null;
          const iso = d && !isNaN(d.getTime()) ? d.toISOString().split('T')[0] : null;
          return iso ? (
            <div className="text-2xs text-text-tertiary text-right">Last: {iso}</div>
          ) : null;
        })()}
      </div>
    </div>
  );
}
