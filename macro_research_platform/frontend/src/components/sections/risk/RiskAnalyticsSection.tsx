// Risk Dashboard Scenarios — Hedge Fund Grade Risk Analytics + Phase 2 Format Library
// Shows macro scenarios, position-level risk using format library
// REFACTORED: Now uses useApiData hook instead of direct fetch()

import { useState } from 'react';
import { CorrelationHeatmap } from '@/components/ui/CorrelationHeatmap';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { cn } from '@/lib/utils';
import { AlertTriangle, Target } from 'lucide-react';
import { useMacroStore } from '@/store/macroStore';
import { fmtChange, fmtPriceInt } from '@/utils/format';
import { useApiData } from '@/hooks/useApiData';
import { Beta, Correlation, Ratio } from '@/components/ui/FormattedNumber';
import { fixedDp } from '@/lib/format';
import { describeTail, tailSample } from './tailRisk.lib';

interface DrawdownMetrics {
  currentDrawdown?: number;
  currentSeverity: string;
  maxDrawdown12m?: number;
  daysInDrawdown: number;
  expectedRecoveryDays?: number;
  recoveryTimeEstimate: string;
}

interface RiskAdjustedReturns {
  sharpeRatio?: number;
  sortinoRatio?: number;
  calmarRatio?: number;
  informationRatio?: number;
  betaVsSpy?: number;
  var95?: number | null;
  cvar95?: number | null;
  var95Return?: number | null;
  cvar95Return?: number | null;
  varConfidence?: number;
  varHorizonDays?: number;
  varTailObservations?: number | null;
  observations?: number | null;
  droppedObservations?: number;
  varMethod?: string | null;
  available?: boolean;
  unavailableReason?: string | null;
  annualReturn?: number;
  annualVolatility?: number;
}

interface StressScenario {
  name: string;
  description: string;
  portfolioPnlPct?: number;
  worstComponent?: string;
  status: string;
}

interface CorrelationData {
  assets: string[];
  matrix3m: number[][];
  diversificationScore: number;
  diversificationRating: string;
  highCorrelationPairs?: Array<{ pair: string; corr: number }>;
  window_days?: number;
}

// Macro Scenario Analysis
interface MacroScenario {
  name: string;
  probability: number;
  spyShock: number;
  tltShock: number;
  gldShock: number;
  hygShock: number;
  dxyShock: number;
  portfolioImpact: number;
  hedgeSuggestion: string;
}

// Position-Level Risk
interface PositionRisk {
  ticker: string;
  weight: number;
  contributionPct: number;
  var95: number;
  beta: number;
  stressLoss: number;
  flags: string[];
}

interface RiskAnalyticsData {
  drawdown: DrawdownMetrics;
  riskAdjustedReturns: RiskAdjustedReturns;
  correlation: CorrelationData;
  stressTests: StressScenario[];
  // New fields
  macroScenarios?: MacroScenario[];
  positions?: PositionRisk[];
  totalPortfolioVar?: number;
  /** What the numbers describe, e.g. the reference 60/40 when the book has no positions. */
  basis?: string;
}

type TabType = 'returns' | 'drawdown' | 'correlation' | 'stress' | 'scenarios' | 'positions';

export function RiskAnalyticsSection() {
  const [activeTab, setActiveTab] = useState<TabType>('returns');

  // REFACTORED: Use useApiData hook instead of direct fetch()
  const { data, loading, error, refetch } = useApiData<RiskAnalyticsData>('/api/risk/full');

  // Use macro store for regime context
  const regime = useMacroStore((state) => state.regime);

  if (loading) {
    return (
      <div className="terminal-section">
        <Card title="Risk analytics">
          <div className="h-64 bg-surface-1 border border-border animate-pulse flex items-center justify-center">
            <span className="text-text-secondary font-mono text-sm">Loading risk analytics...</span>
          </div>
        </Card>
      </div>
    );
  }

  if (error ?? !data) {
    return (
      <div className="terminal-section">
        <Card title="Risk analytics">
          <div className="h-32 bg-surface-1 border border-border flex flex-col items-center justify-center gap-2">
            <span className="text-text-secondary font-mono text-sm">Risk analytics temporarily unavailable</span>
            <span className="text-text-tertiary font-mono text-xs">{error?.message || 'No data received'}</span>
            <button
              onClick={refetch}
              className="mt-2 px-3 py-1 text-xs border border-border-subtle hover:bg-surface-2"
            >
              Retry
            </button>
          </div>
        </Card>
      </div>
    );
  }

  const tabs: { key: TabType; label: string }[] = [
    { key: 'returns', label: 'Returns' },
    { key: 'drawdown', label: 'Drawdown' },
    { key: 'correlation', label: 'Correlation' },
    { key: 'stress', label: 'Stress test' },
    { key: 'scenarios', label: 'Scenarios' },
    { key: 'positions', label: 'Positions' },
  ];

  const renderReturnsTab = () => (
    <div className="space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Sharpe</div>
          <div className={cn(
            'font-mono text-lg font-bold',
            data?.riskAdjustedReturns?.sharpeRatio && data.riskAdjustedReturns.sharpeRatio > 1 ? 'text-green' : 'text-text-primary'
          )}>
            <Ratio value={data?.riskAdjustedReturns?.sharpeRatio} />
          </div>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Sortino</div>
          <div className="font-mono text-lg font-bold">
            <Ratio value={data?.riskAdjustedReturns?.sortinoRatio} />
          </div>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Calmar</div>
          <div className="font-mono text-lg font-bold">
            <Ratio value={data?.riskAdjustedReturns?.calmarRatio} />
          </div>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Info Ratio</div>
          <div className="font-mono text-lg font-bold">
            <Ratio value={data?.riskAdjustedReturns?.informationRatio} />
          </div>
        </div>
      </div>

      {data?.basis && <div className="text-2xs text-text-tertiary">Portfolio: {data.basis}</div>}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Annual return</div>
          <div className={cn('font-mono text-lg', (data?.riskAdjustedReturns?.annualReturn ?? 0) >= 0 ? 'text-green' : 'text-red')}>
            {data?.riskAdjustedReturns?.annualReturn != null ? fmtChange(data.riskAdjustedReturns.annualReturn / 100) : '--'}
          </div>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Annual volatility</div>
          <div className="font-mono text-lg">
            {data?.riskAdjustedReturns?.annualVolatility != null ? `${fixedDp(data.riskAdjustedReturns.annualVolatility, 1)}%` : '--'}
          </div>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Beta vs SPY</div>
          <div className="font-mono text-lg">
            <Beta value={data?.riskAdjustedReturns?.betaVsSpy} />
          </div>
          <div className="text-2xs text-text-tertiary">
            {data?.riskAdjustedReturns?.betaVsSpy && data.riskAdjustedReturns.betaVsSpy < 0.5
              ? 'Low equity beta (< 0.5)'
              : ''}
          </div>
        </div>
        {(['var95', 'cvar95'] as const).map((key) => {
          const rar = data?.riskAdjustedReturns;
          const d = describeTail(rar?.[key]);
          const conf = Math.round((rar?.varConfidence ?? 0.95) * 100);
          const h = rar?.varHorizonDays ?? 1;
          const label = key === 'var95' ? `VaR ${conf}%` : `CVaR ${conf}%`;
          return (
            <div key={key} className="p-3 border border-border-subtle bg-surface-2" title={rar?.varMethod ?? undefined}>
              <div className="text-2xs text-text-tertiary uppercase">{label} · {h}-day · historical</div>
              <div className={cn('font-mono text-lg', d.isLoss ? 'text-red' : d.isLoss === false ? 'text-green' : 'text-text-secondary')}>
                {d.text}
              </div>
              <div className="text-2xs text-text-tertiary">
                {d.note || (key === 'var95'
                  ? tailSample(rar?.varTailObservations, rar?.observations) && `${tailSample(rar?.varTailObservations, rar?.observations)} · the cut-off`
                  : tailSample(rar?.varTailObservations, rar?.observations) && `average of the ${tailSample(rar?.varTailObservations, rar?.observations)}`)}
              </div>
            </div>
          );
        })}
      </div>
      <details className="text-2xs text-text-tertiary">
        <summary className="cursor-pointer">How VaR and CVaR are measured</summary>
        <p className="mt-1">
          {data?.riskAdjustedReturns?.varMethod ?? 'Method not reported by the server.'}
          {' '}Sample: {data?.riskAdjustedReturns?.observations ?? '?'} daily returns
          {data?.riskAdjustedReturns?.droppedObservations ? ` (${data.riskAdjustedReturns.droppedObservations} missing days dropped, not zero-filled)` : ''}.
          {' '}Limits: one year of history, today's weights held constant, no liquidity or intraday moves; a
          historical tail only repeats losses that happened in the sample.
        </p>
        {data?.riskAdjustedReturns?.available === false && (
          <p className="mt-1 text-amber">Unavailable: {data.riskAdjustedReturns.unavailableReason}</p>
        )}
      </details>
    </div>
  );

  const renderDrawdownTab = () => (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Current Drawdown</div>
          <div className={cn(
            'font-mono text-lg font-bold',
            data?.drawdown?.currentDrawdown && data.drawdown.currentDrawdown < -10 ? 'text-red' : 'text-text-primary'
          )}>
            {data?.drawdown?.currentDrawdown != null ? fmtChange(data.drawdown.currentDrawdown / 100) : '--'}
          </div>
          <Badge
            variant={
              data?.drawdown?.currentSeverity === 'SEVERE' ? 'danger' :
              data?.drawdown?.currentSeverity === 'SIGNIFICANT' ? 'warning' : 'neutral'
            }
          >
            {data?.drawdown?.currentSeverity}
          </Badge>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Max 12M Drawdown</div>
          <div className="font-mono text-lg font-bold">
            {data?.drawdown?.maxDrawdown12m != null ? fmtChange(data.drawdown.maxDrawdown12m / 100) : '--'}
          </div>
        </div>
        <div className="p-3 border border-border-subtle bg-surface-2">
          <div className="text-2xs text-text-tertiary uppercase">Days in DD</div>
          <div className="font-mono text-lg">
            {data?.drawdown?.daysInDrawdown ?? '—'}
          </div>
          <div className="text-2xs text-text-tertiary">
            Est. recovery: {data?.drawdown?.recoveryTimeEstimate}
          </div>
        </div>
      </div>
    </div>
  );

  const renderCorrelationTab = () => (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-2xs text-text-tertiary uppercase">Diversification Score</div>
          <div className="flex items-center gap-2">
            <span className={cn(
              'font-mono text-xl font-bold',
              data?.correlation?.diversificationScore && data.correlation.diversificationScore > 0.5 ? 'text-green' :
              data?.correlation?.diversificationScore && data.correlation.diversificationScore > 0.3 ? 'text-amber' : 'text-red'
            )}>
              <Ratio value={data?.correlation?.diversificationScore} />
            </span>
            <Badge
              variant={
                data?.correlation?.diversificationRating === 'GOOD' ? 'success' :
                data?.correlation?.diversificationRating === 'FAIR' ? 'warning' : 'danger'
              }
            >
              {data?.correlation?.diversificationRating}
            </Badge>
          </div>
        </div>
      </div>

      {/* UPGRADE-3: Concentration Risk Flags */}
      {data?.correlation?.highCorrelationPairs && data.correlation.highCorrelationPairs.length > 0 && (
        <div className="p-3 border border-red/30 bg-red/5">
          <div className="flex items-center gap-2 text-red mb-2">
            <AlertTriangle className="w-4 h-4" />
            <span className="font-medium text-sm">Concentration Risk Detected</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {data.correlation.highCorrelationPairs.map((pair, idx) => (
              <span key={idx} className="text-xs bg-red-dim/20 text-red px-2 py-1 rounded">
                {pair.pair} (<Correlation value={pair.corr} />)
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Correlation matrix — labelled rows and columns, any number of assets */}
      {(data?.correlation?.assets?.length ?? 0) > 1 && (
        <div>
          <div className="text-2xs text-text-tertiary mb-1">{data?.correlation?.window_days ?? 63}-day correlation of daily returns</div>
          <div className="workspace-chart"><CorrelationHeatmap labels={data!.correlation!.assets!} matrix={data!.correlation!.matrix3m ?? []} /></div>
        </div>
      )}
    </div>
  );

  const renderStressTab = () => (
    <div className="space-y-2">
      {data?.stressTests?.map((scenario, idx) => (
        <div
          key={idx}
          className="flex items-center justify-between p-3 border border-border-subtle bg-surface-2"
        >
          <div>
            <div className="text-sm font-medium">{scenario.name}</div>
            <div className="text-2xs text-text-tertiary">{scenario.description}</div>
          </div>
          <div className="text-right">
            <div className={cn(
              'font-mono font-bold',
              scenario.portfolioPnlPct && scenario.portfolioPnlPct < -15 ? 'text-red' :
              scenario.portfolioPnlPct && scenario.portfolioPnlPct < -10 ? 'text-amber' : 'text-text-primary'
            )}>
              {scenario.portfolioPnlPct != null ? fmtChange(scenario.portfolioPnlPct / 100) : '--'}
            </div>
            <div className="text-2xs text-text-tertiary">
              Worst: {scenario.worstComponent}
            </div>
          </div>
          <Badge
            variant={
              scenario.status.includes('analog') ? 'warning' :
              scenario.status === 'Recent' ? 'info' : 'neutral'
            }
          >
            {scenario.status}
          </Badge>
        </div>
      ))}
    </div>
  );

  // Macro Scenario Analysis Table
  const renderScenariosTab = () => {
    const scenarios = data?.macroScenarios ?? [];

    if (scenarios.length === 0) {
      return (
        <div className="p-6 text-center text-text-secondary text-sm border border-dashed border-border-subtle">
          No macro scenario data available. Upload a portfolio to enable scenario analysis.
        </div>
      );
    }

    const totalProb = scenarios.reduce((sum, s) => sum + s.probability, 0);
    const weightedReturn = scenarios.reduce((sum, s) => sum + (s.probability / 100) * s.portfolioImpact, 0);

    return (
      <div className="space-y-4">
        {/* Scenario Table Header */}
        <div className="text-2xs text-text-tertiary uppercase mb-2">
          Macro Scenario Analysis · Probabilities Sum to {totalProb}%
        </div>

        {/* Scenario Rows */}
        <div className="space-y-2">
          {scenarios.map((scenario, idx) => (
            <div
              key={idx}
              className={cn(
                'p-3 border bg-surface-2 transition-colors',
                scenario.probability > 30 ? 'border-amber/50' : 'border-border-subtle'
              )}
            >
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-3">
                  <span className="font-medium text-sm">{scenario.name}</span>
                  <Badge variant={scenario.probability > 30 ? 'warning' : 'neutral'}>
                    {scenario.probability}% Prob
                  </Badge>
                  {scenario.probability === Math.max(...scenarios.map(s => s.probability)) && (
                    <span className="flex items-center gap-1 text-2xs text-amber">
                      <Target className="w-3 h-3" />
                      Base Case
                    </span>
                  )}
                </div>
                <div className={cn(
                  'font-mono font-bold',
                  scenario.portfolioImpact < -5 ? 'text-red' :
                  scenario.portfolioImpact > 0 ? 'text-green' : 'text-text-primary'
                )}>
                  {fmtChange(scenario.portfolioImpact / 100)}
                </div>
              </div>

              {/* Asset Shocks Grid */}
              <div className="grid grid-cols-3 md:grid-cols-6 gap-2 mb-2">
                <div className="text-center p-1.5 bg-surface-3">
                  <div className="text-2xs text-text-tertiary">SPY</div>
                  <div className={cn(
                    'font-mono text-xs',
                    scenario.spyShock < 0 ? 'text-red' : 'text-green'
                  )}>
                    {fmtChange(scenario.spyShock / 100)}
                  </div>
                </div>
                <div className="text-center p-1.5 bg-surface-3">
                  <div className="text-2xs text-text-tertiary">TLT</div>
                  <div className={cn(
                    'font-mono text-xs',
                    scenario.tltShock < 0 ? 'text-red' : 'text-green'
                  )}>
                    {fmtChange(scenario.tltShock / 100)}
                  </div>
                </div>
                <div className="text-center p-1.5 bg-surface-3">
                  <div className="text-2xs text-text-tertiary">GLD</div>
                  <div className={cn(
                    'font-mono text-xs',
                    scenario.gldShock < 0 ? 'text-red' : 'text-green'
                  )}>
                    {fmtChange(scenario.gldShock / 100)}
                  </div>
                </div>
                <div className="text-center p-1.5 bg-surface-3">
                  <div className="text-2xs text-text-tertiary">HYG</div>
                  <div className={cn(
                    'font-mono text-xs',
                    scenario.hygShock < 0 ? 'text-red' : 'text-green'
                  )}>
                    {fmtChange(scenario.hygShock / 100)}
                  </div>
                </div>
                <div className="text-center p-1.5 bg-surface-3">
                  <div className="text-2xs text-text-tertiary">DXY</div>
                  <div className={cn(
                    'font-mono text-xs',
                    scenario.dxyShock < 0 ? 'text-red' : 'text-green'
                  )}>
                    {fmtChange(scenario.dxyShock / 100)}
                  </div>
                </div>
              </div>

              {/* Hedge Suggestion */}
              <div className="text-xs text-text-secondary flex items-center gap-2">
                <span className="text-2xs text-text-tertiary uppercase">Hedge:</span>
                <span className="text-amber">{scenario.hedgeSuggestion}</span>
              </div>
            </div>
          ))}
        </div>

        {/* Expected Value Summary */}
        <div className="p-3 border border-border bg-surface-1">
          <div className="flex items-center justify-between">
            <div className="text-sm font-medium">Probability-Weighted Expected Return</div>
            <div className={cn(
              'font-mono font-bold text-lg',
              weightedReturn < 0 ? 'text-red' : 'text-green'
            )}>
              {fmtChange(weightedReturn / 100)}
            </div>
          </div>
        </div>
      </div>
    );
  };

  // Position-Level Risk Contribution
  const renderPositionsTab = () => {
    const positions = data?.positions ?? [];
    const totalVar: number | null = data?.totalPortfolioVar ?? null;

    if (positions.length === 0) {
      return (
        <div className="p-6 text-center text-text-secondary text-sm bg-surface-1 border border-border">
          No active positions. Load trade ideas to see position-level risk.
        </div>
      );
    }

    return (
      <div className="space-y-4">
        {/* Portfolio VaR Summary */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="p-3 border border-border-subtle bg-surface-2">
            <div className="text-2xs text-text-tertiary uppercase">Portfolio VaR 95%</div>
            <div className="font-mono text-lg font-bold text-red">
              {totalVar == null ? '—' : `-${fmtPriceInt(totalVar)}`}
            </div>
          </div>
          <div className="p-3 border border-border-subtle bg-surface-2">
            <div className="text-2xs text-text-tertiary uppercase">Total Positions</div>
            <div className="font-mono text-lg font-bold">{positions.length}</div>
          </div>
          <div className="p-3 border border-border-subtle bg-surface-2">
            <div className="text-2xs text-text-tertiary uppercase">High Risk Flags</div>
            <div className="font-mono text-lg font-bold text-amber">
              {positions.filter(p => p.flags.length > 0).length}
            </div>
          </div>
        </div>

        {/* Position Table */}
        <div className="space-y-1">
          <div className="grid grid-cols-7 gap-2 text-2xs text-text-tertiary uppercase px-2">
            <div>Ticker</div>
            <div className="text-right">Weight</div>
            <div className="text-right">Risk Contr %</div>
            <div className="text-right">VaR 95%</div>
            <div className="text-right">Beta</div>
            <div className="text-right">Stress Loss</div>
            <div>Flags</div>
          </div>

          {positions.map((pos, idx) => (
            <div
              key={idx}
              className={cn(
                'grid grid-cols-7 gap-2 p-2 text-sm border',
                pos.flags.length > 0 ? 'bg-red/5 border-red/30' : 'bg-surface-2 border-border-subtle'
              )}
            >
              <div className="font-mono font-medium">{pos.ticker}</div>
              <div className="text-right font-mono">{fmtChange(pos.weight)}</div>
              <div className="text-right font-mono">{fmtChange(pos.contributionPct / 100)}</div>
              <div className="text-right font-mono text-red">
                -{fmtPriceInt(pos.var95)}
              </div>
              <div className={cn(
                'text-right font-mono',
                pos.beta > 1.2 ? 'text-amber' : 'text-text-primary'
              )}>
                <Beta value={pos.beta} />
              </div>
              <div className={cn(
                'text-right font-mono',
                pos.stressLoss < -15 ? 'text-red' : pos.stressLoss < -10 ? 'text-amber' : 'text-text-primary'
              )}>
                {fmtChange(pos.stressLoss / 100)}
              </div>
              <div className="flex gap-1">
                {pos.flags.map((flag, fidx) => (
                  <span key={fidx} className="text-2xs bg-red/20 text-red px-1 rounded">{flag}</span>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* Legend */}
        <div className="text-2xs text-text-tertiary flex flex-wrap gap-3">
          <span className="flex items-center gap-1"><span className="w-2 h-2 bg-red rounded-full"/>Concentration</span>
          <span className="flex items-center gap-1"><span className="w-2 h-2 bg-amber rounded-full"/>High Beta</span>
          <span className="flex items-center gap-1"><span className="w-2 h-2 bg-text-tertiary rounded-full"/>Vol Spike</span>
        </div>
      </div>
    );
  };

  return (
    <div className="terminal-section">
    <Card title={`RISK ANALYTICS | Regime: ${regime.current ? regime.current.toUpperCase() : '—'}`}>
      <div className="space-y-4">
        {/* Tabs */}
        <div className="flex gap-1">
          {tabs.map(tab => (
            <button
              key={tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={cn(
                'px-3 py-1.5 text-xs border transition-colors',
                activeTab === tab.key
                  ? 'bg-bloomberg text-bg border-bloomberg'
                  : 'bg-surface-2 text-text-secondary border-border-subtle hover:bg-surface-3'
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Tab Content */}
        {activeTab === 'returns' && renderReturnsTab()}
        {activeTab === 'drawdown' && renderDrawdownTab()}
        {activeTab === 'correlation' && renderCorrelationTab()}
        {activeTab === 'stress' && renderStressTab()}
        {activeTab === 'scenarios' && renderScenariosTab()}
        {activeTab === 'positions' && renderPositionsTab()}
      </div>
    </Card>
    </div>
  );
}
