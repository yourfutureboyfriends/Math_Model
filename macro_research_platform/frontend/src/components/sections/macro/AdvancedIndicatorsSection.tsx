// Phase 8 — Advanced Indicators Section (Redesigned)
// 2x2 compact grid, 120px card height max

import { cn } from '@/lib/utils';
import { ComputedTag } from '@/components/ui/ComputedTag';
import type { AdvancedIndicatorRaw, AdvancedIndicatorsData } from '@/types';
import { useMacroStore } from '@/store/macroStore';
import { fixedDp } from '@/lib/format';

interface AdvancedIndicatorsSectionProps {
  data?: AdvancedIndicatorsData;
}

export function AdvancedIndicatorsSection({ data }: AdvancedIndicatorsSectionProps) {
  const _fullDash = useMacroStore((s) => s.fullDashboard);
  if (!data) data = _fullDash?.advancedIndicators;

  if (!data) return null;

  const getTrendSymbol = (trend: string) => {
    switch (trend) {
      case 'improving':
      case 'steepening':
        return '↑';
      case 'deteriorating':
      case 'flattening':
        return '↓';
      default:
        return '—';
    }
  };

  const getTrendColor = (trend: string) => {
    switch (trend) {
      case 'improving':
      case 'steepening':
        return 'text-green';
      case 'deteriorating':
      case 'flattening':
        return 'text-red';
      default:
        return 'text-text-tertiary';
    }
  };

  const getSignalTag = (status: string) => {
    switch (status.toLowerCase()) {
      case 'normal':
      case 'expanding':
        return 'signal-tag bullish';
      case 'inverted':
      case 'contracting':
        return 'signal-tag bearish';
      default:
        return 'signal-tag neutral';
    }
  };

  // Backend sub-objects use {value, signal, ...} (and lei/riskParity have their own
  // shapes); normalize each to the {name, status, value, trend, description} this grid
  // renders, skipping any that are absent, so it shows real values instead of crashing.
  const rawIndicators: Array<[string, AdvancedIndicatorRaw | undefined]> = [
    ['Sahm Rule', data.sahmRule],
    ['Credit Impulse', data.creditImpulse],
    ['Activity (CFNAI 3M)', data.leiComposite ?? data.lei],
    ['Risk Parity', data.riskParity],
  ];
  const indicators = rawIndicators
    .filter((e): e is [string, AdvancedIndicatorRaw] => !!e[1])
    .map(([name, v]) => {
      const status = v.status ?? v.signal ?? v.regime ?? 'n/a';      // never an invented 'Neutral'
      let value = v.value;
      let description: string = v.description ?? '';
      if (name === 'Risk Parity' && v.allocations) {
        const a = v.allocations;
        const pc = (x: unknown) => (typeof x === 'number' ? Math.round(x * 100) : '—');
        value = `S${pc(a.stocks)}/B${pc(a.bonds)}/C${pc(a.commodities)}`;
        description = description || `Regime: ${v.regime ?? '—'}`;
      }
      const trend = v.trend ?? (typeof v.change === 'number'
        ? (v.change > 0 ? 'improving' : v.change < 0 ? 'deteriorating' : 'stable') : 'stable');
      return { key: name, data: { name, status, value: value ?? '—', trend, description } };
    });

  return (
    <div className="terminal-section">
      {/* Section Header */}
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Leading Indicators</h2>
        </div>
        <ComputedTag section="advancedIndicators" />
      </div>

      {/* 2x2 Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {indicators.map(({ key, data: indicator }) => (
          <div
            key={key}
            className="p-3 bg-surface-1 border border-border"
          >
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-medium text-text-primary">
                {indicator.name}
              </span>
              <span className={getSignalTag(String(indicator.status))}>
                {String(indicator.status).toUpperCase()}
              </span>
            </div>

            <div className="flex items-baseline gap-2 mb-1">
              <span className="text-lg font-mono font-bold text-text-primary">
                {typeof indicator.value === 'number' ? fixedDp(indicator.value, 2) : indicator.value}
              </span>
              <span className={cn('text-sm', getTrendColor(indicator.trend))}>
                {getTrendSymbol(indicator.trend)}
              </span>
            </div>

            <p className="text-2xs text-text-secondary leading-relaxed">
              {indicator.description}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
