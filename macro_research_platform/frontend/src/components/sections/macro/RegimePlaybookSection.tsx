// Regime Playbook — Tactical Allocation Guide
// Shows regime-specific recommendations: asset bias, factor preferences, risk guidelines

import { useEffect, useState } from 'react';
import { Card } from '@/components/ui/Card';
import { HeatGrid } from '@/components/ui/HeatGrid';
import { Badge } from '@/components/ui/Badge';
import { cn } from '@/lib/utils';
import { AlertTriangle, Clock, History, Minus, Target, TrendingDown, TrendingUp } from 'lucide-react';
import type { RegimePlaybookData } from '@/types';
import { useMacroStore } from '@/store/macroStore';
import { fixedDp } from '@/lib/format';

interface Props {
  data?: RegimePlaybookData | null;
  currentRegime?: string;
}

// Default playbook data by regime
const DEFAULT_PLAYBOOKS: Record<string, RegimePlaybookData> = {
  'Expansion': {
    regime: 'Expansion',
    summary: 'Growth accelerating with manageable inflation. Risk-on: overweight equities and cyclicals.',
    assetAllocation: [
      { asset: 'Equities', bias: 'LONG', conviction: 'HIGH', sizing: '40-50%', rationale: 'Cyclicals, industrials, tech lead' },
      { asset: 'Credit', bias: 'LONG', conviction: 'MEDIUM', sizing: '15-20%', rationale: 'Spreads tight, carry favourable' },
      { asset: 'Commodities', bias: 'LONG', conviction: 'MEDIUM', sizing: '10-15%', rationale: 'Energy and base metals demand' },
      { asset: 'Treasuries', bias: 'SHORT', conviction: 'MEDIUM', sizing: '5-10%', rationale: 'Short-to-mid duration; rates firm' },
      { asset: 'Cash', bias: 'NEUTRAL', conviction: 'LOW', sizing: '5%', rationale: 'Opportunity reserve' },
    ],
    factorPreferences: [
      { factor: 'Momentum', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Trend persistence strong' },
      { factor: 'Value', preference: 'OVERWEIGHT', conviction: 'MEDIUM', rationale: 'Cyclical value participates' },
      { factor: 'Size', preference: 'OVERWEIGHT', conviction: 'MEDIUM', rationale: 'Small caps geared to growth' },
      { factor: 'Quality', preference: 'NEUTRAL', conviction: 'MEDIUM', rationale: 'Balanced vs cyclical tilt' },
    ],
    riskGuidelines: [
      { rule: 'Max Net Exposure', priority: 'CRITICAL', description: '130% gross, 100% net maximum' },
      { rule: 'VIX Trigger', priority: 'HIGH', description: 'Reduce 20% if VIX > 25' },
      { rule: 'Credit Watch', priority: 'HIGH', description: 'Trim risk if HY spreads widen > 100bps' },
      { rule: 'Sector Limit', priority: 'MEDIUM', description: 'Max 25% in single sector' },
    ],
    historicalPerformance: {
      avgReturn: 16.0,
      winRate: 74,
      avgDuration: 14,
      bestAsset: 'Cyclical Equities',
      worstAsset: 'Long Treasuries',
    },
    tradeSetup: {
      primaryTrade: 'Long SPY / Short TLT',
      secondaryTrade: 'Long XLI (Industrials)',
      exitTrigger: 'ISM Manufacturing < 50 OR credit spreads widening',
      timeHorizon: '3-6 months',
    },
  },
  'Goldilocks': {
    regime: 'Goldilocks',
    summary: 'Strong growth, contained inflation. Risk-on regime favoring equities and cyclicals.',
    assetAllocation: [
      { asset: 'Equities', bias: 'LONG', conviction: 'HIGH', sizing: '40-50%', rationale: 'Earnings growth acceleration' },
      { asset: 'Credit', bias: 'LONG', conviction: 'HIGH', sizing: '20-25%', rationale: 'Spread compression likely' },
      { asset: 'Commodities', bias: 'NEUTRAL', conviction: 'MEDIUM', sizing: '10-15%', rationale: 'Selective demand strength' },
      { asset: 'Treasuries', bias: 'SHORT', conviction: 'MEDIUM', sizing: '5-10%', rationale: 'Rates drifting higher' },
      { asset: 'Cash', bias: 'NEUTRAL', conviction: 'LOW', sizing: '5%', rationale: 'Opportunity reserve' },
    ],
    factorPreferences: [
      { factor: 'Momentum', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Trend persistence high' },
      { factor: 'Quality', preference: 'UNDERWEIGHT', conviction: 'MEDIUM', rationale: 'Cyclicals outperform' },
      { factor: 'Value', preference: 'OVERWEIGHT', conviction: 'MEDIUM', rationale: 'Reflation beneficiaries' },
      { factor: 'Size', preference: 'OVERWEIGHT', conviction: 'MEDIUM', rationale: 'Small cap leverage' },
    ],
    riskGuidelines: [
      { rule: 'Max Net Exposure', priority: 'CRITICAL', description: '130% gross, 100% net maximum' },
      { rule: 'VIX Trigger', priority: 'HIGH', description: 'Reduce 20% if VIX > 25' },
      { rule: 'Stop Loss', priority: 'HIGH', description: '8% trailing on all equity positions' },
      { rule: 'Sector Limit', priority: 'MEDIUM', description: 'Max 25% in single sector' },
    ],
    historicalPerformance: {
      avgReturn: 18.5,
      winRate: 78,
      avgDuration: 8,
      bestAsset: 'Small Cap Value',
      worstAsset: 'Long Treasuries',
    },
    tradeSetup: {
      primaryTrade: 'Long SPY / Short TLT',
      secondaryTrade: 'Long XLI (Industrials)',
      exitTrigger: 'ISM Manufacturing < 50 OR CPI > 4%',
      timeHorizon: '3-6 months',
    },
  },
  'Reflation': {
    regime: 'Reflation',
    summary: 'Accelerating growth and inflation. Commodities and value leadership.',
    assetAllocation: [
      { asset: 'Equities', bias: 'LONG', conviction: 'MEDIUM', sizing: '35-40%', rationale: 'Nominal growth positive' },
      { asset: 'Commodities', bias: 'LONG', conviction: 'HIGH', sizing: '25-30%', rationale: 'Inflation proxy' },
      { asset: 'Credit', bias: 'NEUTRAL', conviction: 'MEDIUM', sizing: '15-20%', rationale: 'Monitor spreads' },
      { asset: 'Treasuries', bias: 'SHORT', conviction: 'HIGH', sizing: '0-5%', rationale: 'Duration risk elevated' },
      { asset: 'Cash', bias: 'NEUTRAL', conviction: 'MEDIUM', sizing: '10%', rationale: 'Dry powder for dips' },
    ],
    factorPreferences: [
      { factor: 'Value', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Energy/materials/Financials' },
      { factor: 'Momentum', preference: 'NEUTRAL', conviction: 'MEDIUM', rationale: 'Rotational environment' },
      { factor: 'Quality', preference: 'UNDERWEIGHT', conviction: 'HIGH', rationale: 'Low duration assets preferred' },
      { factor: 'Size', preference: 'OVERWEIGHT', conviction: 'MEDIUM', rationale: 'Domestic cyclicals' },
    ],
    riskGuidelines: [
      { rule: 'Duration Limit', priority: 'CRITICAL', description: 'Max 2yr duration in fixed income' },
      { rule: 'Inflation Hedge', priority: 'CRITICAL', description: 'Maintain 20%+ inflation protection' },
      { rule: 'Rate Sensitivity', priority: 'HIGH', description: 'Avoid rate-sensitive sectors' },
      { rule: 'Commodity Cap', priority: 'MEDIUM', description: 'Max 30% commodity exposure' },
    ],
    historicalPerformance: {
      avgReturn: 12.3,
      winRate: 65,
      avgDuration: 6,
      bestAsset: 'Commodities (DBC)',
      worstAsset: 'Long Duration Bonds',
    },
    tradeSetup: {
      primaryTrade: 'Long XLE / Short XLU',
      secondaryTrade: 'Long DBC, Gold',
      exitTrigger: 'Fed pause OR commodity peak',
      timeHorizon: '2-4 months',
    },
  },
  'Stagflation': {
    regime: 'Stagflation',
    summary: 'High inflation, slowing growth. Defensive positioning required.',
    assetAllocation: [
      { asset: 'Equities', bias: 'SHORT', conviction: 'HIGH', sizing: '20-30%', rationale: 'Earnings compression' },
      { asset: 'Commodities', bias: 'LONG', conviction: 'HIGH', sizing: '25-30%', rationale: 'Inflation hedge' },
      { asset: 'Credit', bias: 'SHORT', conviction: 'HIGH', sizing: '5-10%', rationale: 'Default risk rising' },
      { asset: 'Treasuries', bias: 'NEUTRAL', conviction: 'LOW', sizing: '20-25%', rationale: 'Mixed signals' },
      { asset: 'Cash', bias: 'LONG', conviction: 'HIGH', sizing: '15-20%', rationale: 'Preserve capital' },
    ],
    factorPreferences: [
      { factor: 'Quality', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Balance sheet strength' },
      { factor: 'Low Vol', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Defensive positioning' },
      { factor: 'Value', preference: 'NEUTRAL', conviction: 'MEDIUM', rationale: 'Energy exception' },
      { factor: 'Momentum', preference: 'UNDERWEIGHT', conviction: 'HIGH', rationale: 'Trend reversals likely' },
    ],
    riskGuidelines: [
      { rule: 'Net Exposure', priority: 'CRITICAL', description: 'Reduce to 50% net max' },
      { rule: 'Volatility', priority: 'CRITICAL', description: 'Long VIX protection' },
      { rule: 'Credit', priority: 'HIGH', description: 'Avoid HY, focus on IG' },
      { rule: 'Liquidity', priority: 'HIGH', description: 'Maintain 15%+ cash' },
    ],
    historicalPerformance: {
      avgReturn: -8.5,
      winRate: 35,
      avgDuration: 10,
      bestAsset: 'Gold',
      worstAsset: 'Growth Equities',
    },
    tradeSetup: {
      primaryTrade: 'Long GLD / Short QQQ',
      secondaryTrade: 'Defensive Sector Rotation',
      exitTrigger: 'CPI peak OR growth stabilizes',
      timeHorizon: '3-6 months',
    },
  },
  'Slowdown': {
    regime: 'Slowdown',
    summary: 'Decelerating growth, falling inflation. Bonds rally, defensive sectors outperform.',
    assetAllocation: [
      { asset: 'Equities', bias: 'SHORT', conviction: 'MEDIUM', sizing: '30-40%', rationale: 'Earnings risk' },
      { asset: 'Commodities', bias: 'SHORT', conviction: 'HIGH', sizing: '0-5%', rationale: 'Demand destruction' },
      { asset: 'Credit', bias: 'SHORT', conviction: 'MEDIUM', sizing: '10-15%', rationale: 'Spread widening' },
      { asset: 'Treasuries', bias: 'LONG', conviction: 'HIGH', sizing: '35-45%', rationale: 'Flight to safety' },
      { asset: 'Cash', bias: 'LONG', conviction: 'MEDIUM', sizing: '10-15%', rationale: 'Dry powder' },
    ],
    factorPreferences: [
      { factor: 'Quality', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Defensive leadership' },
      { factor: 'Low Vol', preference: 'OVERWEIGHT', conviction: 'HIGH', rationale: 'Volatility compression' },
      { factor: 'Value', preference: 'UNDERWEIGHT', conviction: 'HIGH', rationale: 'Cyclicals underperform' },
      { factor: 'Momentum', preference: 'NEUTRAL', conviction: 'LOW', rationale: 'Choppy trends' },
    ],
    riskGuidelines: [
      { rule: 'Duration Target', priority: 'CRITICAL', description: 'Target 7-10yr duration' },
      { rule: 'Equity Beta', priority: 'HIGH', description: 'Reduce to <0.5 portfolio beta' },
      { rule: 'Recession Watch', priority: 'HIGH', description: 'Monitor leading indicators' },
      { rule: 'Stop Tightening', priority: 'MEDIUM', description: 'Tighter stops (5-6%)' },
    ],
    historicalPerformance: {
      avgReturn: 2.1,
      winRate: 45,
      avgDuration: 5,
      bestAsset: 'Long Treasuries',
      worstAsset: 'Cyclical Equities',
    },
    tradeSetup: {
      primaryTrade: 'Long TLT / Short SPY',
      secondaryTrade: 'Long Defensive Sectors (XLU, XLP)',
      exitTrigger: 'ISM > 45 OR Fed cuts begin',
      timeHorizon: '2-4 months',
    },
  },
};

export function RegimePlaybookSection({ data, currentRegime }: Props) {
  const storeRegime = useMacroStore((s) => s.regime);
  const fullDash = useMacroStore((s) => s.fullDashboard);
  // Real history: annualised mean return of each asset class in each regime, from the
  // systematic macro model (monthly data since the 1980s) — not hand-entered figures.
  const [hist, setHist] = useState<{ assets: string[]; regimes: string[]; returns: Record<string, Record<string, number>>; months: Record<string, number> } | null>(null);
  useEffect(() => {
    let cancelled = false;
    fetch('/api/v1/model').then((r) => (r.ok ? r.json() : null)).then((j) => {
      if (cancelled || !j?.expected_returns) return;
      const assets = Object.keys(j.expected_returns);
      const regimes = Object.keys(j.expected_returns[assets[0]]?.by_regime ?? {});
      setHist({ assets, regimes, returns: Object.fromEntries(assets.map((a) => [a, j.expected_returns[a].by_regime])),
                months: j.regime?.observations_per_regime ?? {} });
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  // Resolve regime name: prop > store
  const resolvedRegime = currentRegime || storeRegime.current || '';

  // Capitalise first letter for DEFAULT_PLAYBOOKS lookup
  const regimeKey = resolvedRegime.charAt(0).toUpperCase() + resolvedRegime.slice(1);

  // The backend regimePlaybook is a lighter {summary,keyRisks,...} shape that lacks
  // the assetAllocation/factorPreferences/tradeSetup arrays this view maps over, so
  // only use it when it actually has that shape; otherwise use the keyed default.
  const backendPlaybook = fullDash?.regimePlaybook;
  const playbook: RegimePlaybookData | null =
    (data ??
    (backendPlaybook?.assetAllocation ? (backendPlaybook as unknown as RegimePlaybookData) : null)) ??
    DEFAULT_PLAYBOOKS[regimeKey] ??
    null;                      // unknown regime → say so, never another regime's playbook

  if (!playbook) {
    return (
      <section className="terminal-section">
        <div className="section-header">
          <span className="section-tag">Playbook</span>
          <h2 className="section-title">Regime Allocation</h2>
        </div>
        <div className="p-6 text-text-secondary text-sm bg-surface-1 border border-border">
          No active regime. Await regime classification.
        </div>
      </section>
    );
  }

  // Treasuries follow the model's live duration call (growth momentum against curve carry — the same call the regime
  // playbook text makes), not the regime template's fixed bias. When they disagree, say so: the page used to tell the
  // reader to go long duration in one panel and to hold 0–5% Treasuries in this one.
  const liveTilt = (fullDash?.regime?.durationTilt ?? null) as 'short' | 'neutral' | 'long' | null;
  const liveBias = liveTilt ? liveTilt.toUpperCase() : null;
  const templateTsy = playbook.assetAllocation.find((a) => a.asset === 'Treasuries');
  const tiltDisagrees = !!(liveBias && templateTsy && templateTsy.bias !== liveBias);
  const allocation = playbook.assetAllocation.map((a) => (a.asset === 'Treasuries' && liveBias
    ? { ...a, bias: liveBias as typeof a.bias, sizing: tiltDisagrees ? `model call · template ${a.sizing} assumed ${a.bias.toLowerCase()}` : a.sizing }
    : a));

  const getBiasIcon = (bias: string) => {
    switch (bias) {
      case 'LONG': return <TrendingUp className="w-4 h-4 text-green" />;
      case 'SHORT': return <TrendingDown className="w-4 h-4 text-red" />;
      default: return <Minus className="w-4 h-4 text-text-tertiary" />;
    }
  };

  const getBiasColor = (bias: string) => {
    switch (bias) {
      case 'LONG': return 'text-green border-green bg-green-dim';
      case 'SHORT': return 'text-red border-red bg-red-dim';
      default: return 'text-text-secondary border-border bg-surface-3';
    }
  };

  const getConvictionBadge = (conviction: string) => {
    switch (conviction) {
      case 'HIGH': return 'bg-green-dim text-green';
      case 'MEDIUM': return 'bg-amber-dim text-amber';
      case 'LOW': return 'bg-surface-3 text-text-tertiary';
      default: return 'bg-surface-3 text-text-secondary';
    }
  };

  const getPriorityColor = (priority: string) => {
    switch (priority) {
      case 'CRITICAL': return 'text-red';
      case 'HIGH': return 'text-amber';
      case 'MEDIUM': return 'text-text-secondary';
      default: return 'text-text-tertiary';
    }
  };

  return (
    <section className="terminal-section">
      <div className="section-header">
        <span className="section-tag">Playbook</span>
        <h2 className="section-title">Regime Allocation</h2>
        <Badge variant="neutral" className="ml-2">{playbook.regime}</Badge>
      </div>

      {/* Regime Summary */}
      <div className="mb-4 p-4 border-l-2 rounded-md border-bloomberg bg-surface-1">
        <p className="text-sm text-text-secondary">{playbook.summary}</p>
      </div>

      <div className="grid grid-cols-2 gap-4">
        {/* Asset Allocation */}
        <Card title="Tactical allocation" className="h-full">
          {tiltDisagrees && (
            <p className="mb-2 text-xs text-amber" role="note">
              Duration: the model's live call is {liveTilt} ({templateTsy!.bias.toLowerCase()} in this regime's template). The Treasuries row
              follows the model; the duration rules below are the template's.
            </p>
          )}
          <div className="space-y-2">
            {allocation.map((asset, idx) => (
              <div
                key={idx}
                className={cn(
                  'flex items-center justify-between p-2 border rounded',
                  getBiasColor(asset.bias)
                )}
              >
                <div className="flex items-center gap-2">
                  {getBiasIcon(asset.bias)}
                  <div>
                    <div className="font-medium text-sm">{asset.asset}</div>
                    <div className="text-2xs opacity-80">{asset.sizing}</div>
                  </div>
                </div>
                <div className="text-right">
                  <span className={cn('px-2 py-0.5 rounded text-xs', getConvictionBadge(asset.conviction))}>
                    {asset.conviction}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </Card>

        {/* Factor Preferences */}
        <Card title="Factor preferences" className="h-full">
          <div className="space-y-2">
            {playbook.factorPreferences.map((factor, idx) => (
              <div key={idx} className="p-2 border border-border-subtle bg-surface-2">
                <div className="flex items-center justify-between mb-1">
                  <span className="font-medium text-sm">{factor.factor}</span>
                  <span className={cn(
                    'text-xs px-2 py-0.5 rounded',
                    factor.preference === 'OVERWEIGHT' ? 'bg-green-dim text-green' :
                    factor.preference === 'UNDERWEIGHT' ? 'bg-red-dim text-red' :
                    'bg-surface-3 text-text-tertiary'
                  )}>
                    {factor.preference}
                  </span>
                </div>
                <div className="text-2xs text-text-tertiary">{factor.rationale}</div>
              </div>
            ))}
          </div>
        </Card>

        {/* Risk Guidelines */}
        <Card title="Risk guidelines" className="h-full">
          <div className="space-y-2">
            {playbook.riskGuidelines.map((guideline, idx) => (
              <div key={idx} className="flex items-start gap-2 p-2 border border-border-subtle bg-surface-2">
                <AlertTriangle className={cn('w-4 h-4 flex-shrink-0 mt-0.5', getPriorityColor(guideline.priority))} />
                <div>
                  <div className={cn('text-sm font-medium', getPriorityColor(guideline.priority))}>
                    {guideline.rule}
                  </div>
                  <div className="text-2xs text-text-tertiary">{guideline.description}</div>
                </div>
              </div>
            ))}
          </div>
        </Card>

        {/* Trade Setup */}
        <Card title="Trade setup" className="h-full">
          <div className="space-y-3">
            <div className="p-3 border border-bloomberg/30 bg-bloomberg/5">
              <div className="text-2xs text-text-tertiary uppercase mb-1">Primary Trade</div>
              <div className="font-mono font-bold text-bloomberg">{playbook.tradeSetup.primaryTrade}</div>
            </div>
            <div className="p-3 border border-border-subtle bg-surface-2">
              <div className="text-2xs text-text-tertiary uppercase mb-1">Secondary Trade</div>
              <div className="font-mono text-text-primary">{playbook.tradeSetup.secondaryTrade}</div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="p-2 border border-border-subtle bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase mb-1 flex items-center gap-1">
                  <Target className="w-3 h-3" /> Exit Trigger
                </div>
                <div className="text-xs text-text-secondary">{playbook.tradeSetup.exitTrigger}</div>
              </div>
              <div className="p-2 border border-border-subtle bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase mb-1 flex items-center gap-1">
                  <Clock className="w-3 h-3" /> Horizon
                </div>
                <div className="text-xs text-text-secondary">{playbook.tradeSetup.timeHorizon}</div>
              </div>
            </div>
          </div>
        </Card>
      </div>

      {/* Historical performance — computed, not hand-entered */}
      <div className="mt-4 p-4 border border-border bg-surface-1">
        <div className="flex items-center gap-2 mb-3">
          <History className="w-4 h-4 text-text-secondary" />
          <span className="text-sm font-medium text-text-secondary">Historical returns by regime</span>
          <span className="text-2xs text-text-tertiary">annualised mean, monthly data — systematic macro model</span>
        </div>
        {hist ? (() => {
          const col = hist.regimes.find((r) => r.toLowerCase().startsWith(playbook.regime.toLowerCase().slice(0, 5)))
            ?? (playbook.regime === 'Slowdown' ? hist.regimes.find((r) => r.toLowerCase().includes('slowdown')) : undefined);
          const ranked = col ? [...hist.assets].sort((a, b) => hist.returns[b][col] - hist.returns[a][col]) : [];
          return (
            <>
              {col && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-center mb-3">
                  <div><div className="text-2xs text-text-tertiary uppercase">History in this regime</div>
                    <div className="font-mono text-lg font-bold text-text-primary">{hist.months[col] ?? '—'} months</div></div>
                  <div><div className="text-2xs text-text-tertiary uppercase">Best asset</div>
                    <div className="font-mono text-sm font-bold text-green">{ranked[0]} {fixedDp((hist.returns[ranked[0]][col] * 100), 1)}%</div></div>
                  <div><div className="text-2xs text-text-tertiary uppercase">Worst asset</div>
                    <div className="font-mono text-sm font-bold text-red">{ranked[ranked.length - 1]} {fixedDp((hist.returns[ranked[ranked.length - 1]][col] * 100), 1)}%</div></div>
                </div>
              )}
              <HeatGrid labelWidth="10rem" fmt={(v) => `${v >= 0 ? '+' : ''}${fixedDp((v * 100), 1)}%`}
                columns={hist.regimes.map((r) => (r === col ? `▸ ${r}` : r))}
                rows={(col ? ranked : hist.assets).map((a) => ({ label: a, values: hist.regimes.map((r) => hist.returns[a][r] ?? null) }))} />
              {!col && <div className="text-2xs text-text-tertiary mt-2">The macro model has no {playbook.regime} regime; all four of its regimes are shown.</div>}
            </>
          );
        })() : <div className="text-xs text-text-tertiary">Loading historical returns…</div>}
        <div className="text-[10px] text-text-tertiary mt-2">The allocation, factor and risk guidance above are rules of thumb for the regime; the returns here are measured history.</div>
      </div>
    </section>
  );
}
