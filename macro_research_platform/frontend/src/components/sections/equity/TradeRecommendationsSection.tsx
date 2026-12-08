// Allocation Recommendations — regime-conditioned allocation guidance from
// /api/business/recommendations (regime, building-block expected returns, rule-based sizing).
// The extended layer-breakdown view only renders if the backend supplies those fields.

import { useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { ArrowDown, ArrowUp, BarChart3, BookOpen, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useMacroStore } from '@/store/macroStore';
import { fmtMagnitude, fmtProbability, fmtRegime, fmtSignal } from '@/utils/format';
import { useApiData } from '@/hooks/useApiData';
import { fixedDp } from '@/lib/format';

interface MetaLabel {
  act: boolean;
  meta_score: number;
  size_fraction: number;
  filters_triggered: string[];
  filter_scores: Record<string, number>;
  crowding_level: string;
  vol_regime: string;
  reasoning: string;
  action_text: string;
}

interface TradeRecommendation {
  ticker: string;
  name: string;
  asset_class: string;
  region?: string;
  sector?: string;
  factor?: string;
  composite_score: number;
  confidence: number;
  // v2.0: Layer contributions for attribution
  layer_contributions?: {
    regime: number;
    value: number;
    momentum: number;
    quality: number;
    bab: number;
    carry: number;
    trend: number;
  };
  // v2.0: Top signal drivers
  top_drivers?: string[];
  kelly_pct: number;
  position_pct?: number;
  market_cap: number;
  avg_volume: number;
  last_price: number;
  pe?: number;
  div_yield?: number;
  beta?: number;
  direction?: string;
  abs_score?: number;
  // v3.0: Meta-labeling
  meta?: MetaLabel;
}

interface PairTrade {
  long_ticker: string;
  long_name: string;
  short_ticker: string;
  short_name: string;
  sector?: string;
  regime: string;
  long_score: number;
  short_score: number;
  net_score: number;
  long_position: number;
  short_position: number;
}

interface FactorSummary {
  regime_weights: Record<string, number>;
  value_z: number;
  momentum_z: number;
  quality_z: number;
  bab_z: number;
  carry_z: number;
  trend_z: number;
}

// v3.0: Production upgrades
interface CrowdingResult {
  factor_crowding: Record<string, {
    score: number;
    level: string;
    direction: string;
    n_positions: number;
  }>;
  portfolio_crowding_score: number;
  size_multiplier: number;
  alert_level: string;
  worst_factor: string;
  unwind_signal: boolean;
  interpretation: string;
}

interface SignalHealthResult {
  layer_ic: Record<string, {
    rolling_ic: number;
    monthly_ics: number[];
    ic_stability: number;
    icir: number;
    health: string;
    weight_mult: number;
    months_tracked: number;
  }>;
  weight_adjustments: Record<string, number>;
  decayed_layers: string[];
  healthy_layers: string[];
  overall_signal_health: string;
  alert: string | null;
}

interface MetaStats {
  total_candidates: number;
  passed_meta: number;
  filtered_out: number;
  avg_meta_score: number;
  crowding_alert: string;
  signal_health: string;
  unwind_detected: boolean;
}

/** The lighter /api/business/recommendations shape: a summary and long-run expected returns, no trade lists. */
interface RecommendationsSummary {
  regime?: string;
  conviction?: string;
  conviction_basis?: string;
  regime_confidence?: number | null;
  overall_position?: string;
  key_themes?: string[];
  risk_assessment?: string;
  degraded_inputs?: string[];
}
interface ExpectedReturnLite { asset: string; return_1y: number | null; confidence: string; basis: string }

/** The full recommendation engine output; the lighter payload sends only `summary` and `expected_returns`. */
interface TradeRecommendationsData {
  expected_returns?: ExpectedReturnLite[];
  regime: string;
  macro_score: number;
  generated_at: string;
  longs: TradeRecommendation[];
  shorts: TradeRecommendation[];
  pair_trades: PairTrade[];
  // v2.0: Factor summary for methodology tab
  factor_summary?: FactorSummary;
  // v2.0: Regime probabilities
  regime_probabilities?: Record<string, number>;
  /** The engine's counts, or the lighter payload's RecommendationsSummary. */
  summary: RecommendationsSummary & {
    total_scored: number;
    qualified_count: number;
    long_count: number;
    short_count: number;
    avg_confidence: number;
    avg_long_score: number;
    avg_short_score: number;
    pair_trade_count: number;
  };
  duration_seconds?: number;
  // v2.0: Metadata
  _meta?: {
    engine_version: string;
    methodology: string;
    sources: string[];
    papers: string[];
    computed_at: string;
    parameters?: Record<string, unknown>;
  };
  // v3.0: Production upgrades
  crowding?: CrowdingResult;
  signal_health?: SignalHealthResult;
  meta_stats?: MetaStats;
}

interface TradeRecommendationsSectionProps {
  data?: {
    tradeRecommendations?: TradeRecommendationsData;
  };
  onRefresh?: () => void;
}

const FACTOR_COLORS: Record<string, string> = {
  value: '#22c55e',
  momentum: '#3b82f6',
  quality: '#8b5cf6',
  growth: '#f59e0b',
  low_vol: '#6b7280',
  size: '#ec4899',
  duration: '#14b8a6',
  credit: '#f97316',
  inflation: '#ef4444',
};

const LAYER_COLORS: Record<string, string> = {
  regime: '#f59e0b',
  value: '#22c55e',
  momentum: '#3b82f6',
  quality: '#8b5cf6',
  bab: '#ec4899',
  carry: '#14b8a6',
  trend: '#f97316',
};


export function TradeRecommendationsSection({ data, onRefresh }: TradeRecommendationsSectionProps) {
  const { data: _apiRec } = useApiData<TradeRecommendationsData>("/api/business/recommendations");
  if (!data && _apiRec) data = { tradeRecommendations: _apiRec };
  const [activeTab, setActiveTab] = useState<'longs' | 'shorts' | 'pairs' | 'factors' | 'methodology' | 'health'>('longs');
  const [showDetails, setShowDetails] = useState<string | null>(null);

  // Use macro store for regime data
  const storeRegime = useMacroStore((state) => state.regime);
  const recommendations = data?.tradeRecommendations;

  // The section is coupled to a rich longs/shorts/pair_trades payload. When the API
  // returns the lighter summary/expected_returns shape instead, render explicit
  // unavailability rather than crashing on the many missing nested fields.
  const hasTradeShape = !!recommendations &&
    (recommendations.longs || recommendations.shorts || recommendations.pair_trades);

  if (!recommendations || !hasTradeShape) {
    // The lighter /api/business/recommendations payload ({summary, expected_returns})
    // has no longs/shorts, but it IS real data — render it instead of "unavailable".
    const summaryLite = recommendations?.summary;
    const expectedReturns = recommendations?.expected_returns ?? [];
    if (summaryLite != null || expectedReturns.length > 0) {
      const posTone = (p: string) => /high risk|risk-on|aggressive/i.test(p) ? 'text-green'
        : /defensive|risk-off|low/i.test(p) ? 'text-amber' : 'text-text-primary';
      const confTone = (c: string) => /high/i.test(c) ? 'text-green' : /low/i.test(c) ? 'text-red' : 'text-amber';
      return (
        <div className="terminal-section">
          <div className="section-header mb-3">
            <div className="section-header-left">
              <span className="section-tag">REC</span>
              <h2 className="section-title">Allocation Recommendations</h2>
              {summaryLite?.regime && <span className="section-meta">{String(summaryLite.regime).toUpperCase()}</span>}
            </div>
          </div>
          <div className="space-y-3">
            {summaryLite && (
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                <div className="p-2 bg-surface-1 border border-border">
                  <div className="text-2xs text-text-tertiary uppercase" title="Confidence of the regime classification">Regime confidence</div>
                  <div className="text-sm font-mono text-text-primary">{summaryLite.conviction ?? '—'}</div>
                </div>
                <div className="p-2 bg-surface-1 border border-border">
                  <div className="text-2xs text-text-tertiary uppercase">Position</div>
                  <div className={`text-sm font-mono ${posTone(summaryLite.overall_position || '')}`}>{summaryLite.overall_position ?? '—'}</div>
                </div>
                <div className="p-2 bg-surface-1 border border-border">
                  <div className="text-2xs text-text-tertiary uppercase">Risk</div>
                  <div className="text-2xs font-mono text-text-secondary">{summaryLite.risk_assessment ?? '—'}</div>
                </div>
              </div>
            )}
            {summaryLite?.degraded_inputs && summaryLite.degraded_inputs.length > 0 && (
              <div className="p-2 bg-surface-1 border border-border" role="status">
                <div className="text-2xs text-text-tertiary uppercase tracking-wider">Degraded inputs</div>
                <div className="text-xs text-text-secondary mt-0.5">
                  {summaryLite.degraded_inputs.map((name: string) => name.replace(/_/g, ' ')).join(', ')}
                  {' '}unavailable. The stance is capped at BALANCED and recession-sensitive sizing uses the
                  midpoint of its range, so these targets are not a computed view.
                </div>
              </div>
            )}
            {summaryLite?.key_themes && summaryLite.key_themes.length > 0 && (
              <div className="p-3 bg-surface-1 border border-border">
                <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Key Themes</div>
                <ul className="text-xs text-text-secondary space-y-0.5">
                  {summaryLite.key_themes.map((t: string, i: number) => (
                    <li key={i} className="flex items-start gap-2"><span className="text-amber">›</span>{t}</li>
                  ))}
                </ul>
              </div>
            )}
            {expectedReturns.length > 0 && (() => {
              // The building-block model leaves every row "unrated" — a column of identical
              // placeholders says nothing, so it only appears when some row carries a rating.
              const rated = expectedReturns.some((r) => r.confidence && !/^unrated$/i.test(r.confidence));
              return (
              <div className="border border-border bg-surface-1 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-border-subtle bg-surface-2 text-2xs text-text-tertiary uppercase tracking-wider">
                  Expected returns · long-run, annualised (building blocks)
                </div>
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-border-subtle text-2xs text-text-tertiary uppercase">
                      <th className="text-left py-2 px-3 font-medium">Asset</th>
                      <th className="text-right py-2 px-3 font-medium">Exp. p.a.</th>
                      {rated && <th className="text-center py-2 px-3 font-medium">Confidence</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {expectedReturns.map((r, i) => (
                      <tr key={r.asset ?? i} className="border-b border-border-subtle last:border-0">
                        <td className="py-2 px-3 text-sm text-text-primary" title={r.basis ?? ''}>{r.asset}</td>
                        <td className={`py-2 px-3 text-right font-mono text-sm ${(r.return_1y ?? 0) >= 0 ? 'text-green' : 'text-red'}`}>
                          {typeof r.return_1y === 'number' ? `${r.return_1y >= 0 ? '+' : ''}${fixedDp(r.return_1y, 1)}%` : '—'}
                        </td>
                        {rated && <td className={`py-2 px-3 text-center text-xs font-mono ${confTone(r.confidence || '')}`}>{r.confidence ?? '—'}</td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              );
            })()}
          </div>
        </div>
      );
    }
    return (
      <div className="terminal-section">
        <div className="flex items-center gap-2 mb-4">
          <BarChart3 className="w-4 h-4 text-bloomberg" />
          <h2 className="terminal-section-title">Allocation recommendations</h2>
        </div>
        <Card className="bg-surface-1 border-border p-8 text-center">
          <p className="text-text-secondary text-sm mb-4">Trade recommendations unavailable</p>
          <button
            onClick={onRefresh}
            className="px-3 py-1.5 text-xs font-mono border border-border rounded hover:border-bloomberg hover:text-bloomberg transition-colors inline-flex items-center gap-2"
          >
            <RefreshCw className="w-3 h-3" />
            Generate
          </button>
        </Card>
      </div>
    );
  }

  // Default the trade arrays: the /api/business/recommendations payload may use a
  // different shape (summary/expected_returns) with no longs/shorts/pair_trades, and
  // longs.length / longs.slice() would otherwise crash the whole section.
  const { summary, macro_score, generated_at } = recommendations;
  const longs = recommendations.longs ?? [];
  const shorts = recommendations.shorts ?? [];
  const pair_trades = recommendations.pair_trades ?? [];
  const factorSummary = recommendations.factor_summary;
  const regimeProbs = recommendations.regime_probabilities;
  const meta = recommendations._meta;
  const crowding = recommendations.crowding;
  const signalHealth = recommendations.signal_health;
  const metaStats = recommendations.meta_stats;

  // Use store regime as authoritative, fallback to API data
  const regime = storeRegime.current || recommendations.regime;

  const getScoreColor = (score: number) => {
    if (score > 0.5) return 'text-green';
    if (score > 0.2) return 'text-green/70';
    if (score > -0.2) return 'text-text-secondary';
    if (score > -0.5) return 'text-red/70';
    return 'text-red';
  };

  // Format layer contribution using format library
  const formatLayerContrib = (contrib: number) => {
    if (contrib === undefined || isNaN(contrib)) return '—';
    return fmtSignal(contrib);
  };

  // Format position size using format library
  const formatPositionSize = (pct: number) => {
    // If value > 1, it's already a percentage (e.g., 9.5), not decimal (0.095)
    const normalized = pct > 1 ? pct : pct * 100;
    return fmtProbability(normalized / 100);
  };

  return (
    <div className="terminal-section">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <BarChart3 className="w-4 h-4 text-bloomberg" />
          <h2 className="terminal-section-title">Allocation recommendations</h2>
          {meta?.engine_version && (
            <Badge variant="neutral" className="text-2xs font-mono">
              v{meta.engine_version}
            </Badge>
          )}
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="neutral" className="text-xs font-mono">
            {fmtRegime(regime).toUpperCase()} Regime
          </Badge>
          <Badge variant={macro_score > 0 ? 'success' : macro_score < 0 ? 'danger' : 'neutral'} className="text-xs font-mono">
            Macro: {fmtSignal(macro_score)}
          </Badge>
          <button
            onClick={onRefresh}
            className="h-6 px-2 text-text-secondary hover:text-text-primary hover:bg-surface-3 transition-colors rounded"
          >
            <RefreshCw className="w-3 h-3" />
          </button>
        </div>
      </div>

      {/* Regime Probability Vector (v2.0) - Uses format library */}
      {regimeProbs && (
        <Card className="bg-surface-1 border-border p-3 mb-4">
          <div className="flex items-center gap-4">
            <span className="text-xs text-text-secondary whitespace-nowrap">Regime probabilities</span>
            <div className="flex-1 flex gap-1">
              {Object.entries(regimeProbs)
                .sort((a, b) => b[1] - a[1])
                .map(([reg, prob]) => (
                  <div key={reg} className="flex-1">
                    <div className="flex justify-between text-2xs mb-1">
                      <span className={cn(
                        'font-mono',
                        reg === regime ? 'text-text-primary font-medium' : 'text-text-tertiary'
                      )}>
                        {fmtRegime(reg)}
                      </span>
                      <span className="text-text-tertiary">{fmtProbability(prob)}</span>
                    </div>
                    <div className="h-1 bg-surface-4 rounded-sm overflow-hidden">
                      <div
                        className={cn(
                          'h-full rounded-sm',
                          reg === regime ? 'bg-bloomberg' : 'bg-surface-3'
                        )}
                        style={{ width: `${prob * 100}%` }}
                      />
                    </div>
                  </div>
                ))}
            </div>
          </div>
        </Card>
      )}

      {/* Summary Stats */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-4">
        <Card className="bg-surface-1 border-border p-3">
          <div className="text-xs text-text-secondary mb-1">Longs</div>
          <div className="text-lg font-mono text-green">{summary.long_count}</div>
        </Card>
        <Card className="bg-surface-1 border-border p-3">
          <div className="text-xs text-text-secondary mb-1">Shorts</div>
          <div className="text-lg font-mono text-red">{summary.short_count}</div>
        </Card>
        <Card className="bg-surface-1 border-border p-3">
          <div className="text-xs text-text-secondary mb-1">Pairs</div>
          <div className="text-lg font-mono text-bloomberg">{summary.pair_trade_count}</div>
        </Card>
        <Card className="bg-surface-1 border-border p-3">
          <div className="text-xs text-text-secondary mb-1">Avg confidence</div>
          <div className="text-lg font-mono text-text-primary">{fmtProbability(summary.avg_confidence)}</div>
        </Card>
      </div>

      {/* v3.0: Risk Dashboard Banner */}
      {metaStats && (
        <Card className={cn(
          "bg-surface-1 border-l-2 rounded-md p-3 mb-4",
          metaStats.crowding_alert === 'EXTREME' || metaStats.crowding_alert === 'HIGH' ? 'border-l-red bg-red/10' :
          metaStats.crowding_alert === 'MEDIUM' ? 'border-l-amber bg-amber/10' :
          'border-l-green bg-green/10'
        )}>
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-4">
              <div className="flex items-center gap-2">
                <span className="text-xs font-mono text-text-secondary">Crowding</span>
                <Badge
                  variant={metaStats.crowding_alert === 'LOW' ? 'success' : metaStats.crowding_alert === 'MEDIUM' ? 'warning' : 'danger'}
                  className="text-xs font-mono"
                >
                  {metaStats.crowding_alert}
                </Badge>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-mono text-text-secondary">Signal health</span>
                <Badge
                  variant={metaStats.signal_health === 'STRONG' ? 'success' : metaStats.signal_health === 'MODERATE' ? 'warning' : 'danger'}
                  className="text-xs font-mono"
                >
                  {metaStats.signal_health}
                </Badge>
              </div>
              {metaStats.unwind_detected && (
                <Badge variant="danger" className="text-xs font-mono animate-pulse">
                  Unwind detected
                </Badge>
              )}
            </div>
            <div className="flex items-center gap-4 text-xs font-mono">
              <span className="text-text-secondary">
                Candidates: <span className="text-text-primary">{metaStats.total_candidates}</span>
              </span>
              <span className="text-text-secondary">
                Passed: <span className="text-text-primary">{metaStats.passed_meta}</span>
              </span>
              <span className="text-text-secondary">
                Filtered: <span className="text-text-primary">{metaStats.filtered_out}</span>
              </span>
              <span className="text-text-secondary">
                Avg Meta: <span className="text-text-primary">{fmtProbability(metaStats.avg_meta_score)}</span>
              </span>
            </div>
          </div>
          {crowding && (
            <div className="mt-2 text-xs text-text-secondary">
              Worst factor: <span className="text-text-primary">{crowding.worst_factor}</span>
              {crowding.factor_crowding[crowding.worst_factor]?.score !== undefined && (
                <span className="ml-2">
                  (score {fmtSignal(crowding.factor_crowding[crowding.worst_factor].score)},
                  {crowding.factor_crowding[crowding.worst_factor].direction})
                </span>
              )}
              {crowding.unwind_signal && (
                <span className="ml-2 text-red">— correlation falling</span>
              )}
            </div>
          )}
        </Card>
      )}

      {/* Tab Navigation */}
      <div className="flex gap-2 mb-4 overflow-x-auto">
        {(['longs', 'shorts', 'pairs', 'factors', 'health', 'methodology'] as const).map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={cn(
              'px-3 py-1.5 text-xs font-mono border transition-colors whitespace-nowrap',
              activeTab === tab
                ? 'bg-bloomberg-muted border-bloomberg text-bloomberg'
                : 'bg-surface-1 border-border text-text-secondary hover:border-bloomberg-border hover:text-bloomberg'
            )}
          >
            {tab === 'longs' && `LONGS (${longs.length})`}
            {tab === 'shorts' && `SHORTS (${shorts.length})`}
            {tab === 'pairs' && `PAIRS (${pair_trades.length})`}
            {tab === 'factors' && 'FACTOR ROTATION'}
            {tab === 'health' && 'SIGNAL HEALTH'}
            {tab === 'methodology' && 'METHODOLOGY'}
          </button>
        ))}
      </div>

      {/* Longs Panel */}
      {activeTab === 'longs' && (
        <div className="space-y-2">
          {longs.slice(0, 10).map((rec, i) => (
            <div
              key={rec.ticker}
              onClick={() => setShowDetails(showDetails === rec.ticker ? null : rec.ticker)}
              className="cursor-pointer"
            >
            <Card className="bg-surface-1 border-border hover:border-bloomberg-border transition-colors">
              <CardContent className="p-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-mono text-text-tertiary w-4">{i + 1}</span>
                    <div>
                      <div className="font-mono font-medium">{rec.ticker}</div>
                      <div className="text-xs text-text-secondary truncate max-w-[200px]">{rec.name}</div>
                    </div>
                    {/* Signal Attribution Badges (v2.0) */}
                    {rec.top_drivers?.slice(0, 2).map((driver) => (
                      <span
                        key={driver}
                        className="inline-flex items-center px-1.5 py-0.5 rounded text-2xs font-medium border"
                        style={{
                          backgroundColor: `${LAYER_COLORS[driver]}20`,
                          color: LAYER_COLORS[driver],
                          borderColor: LAYER_COLORS[driver],
                        }}
                      >
                        {driver}
                      </span>
                    ))}
                    {/* v3.0: META Badge */}
                    {rec.meta && (
                      <span
                        className={cn(
                          "inline-flex items-center px-1.5 py-0.5 rounded text-2xs font-medium border",
                          rec.meta.meta_score >= 0.65 ? 'bg-bloomberg/20 text-bloomberg border-bloomberg' :
                          rec.meta.meta_score >= 0.40 ? 'bg-amber/20 text-amber border-amber' :
                          'bg-surface-3 text-text-tertiary border-border'
                        )}
                      >
                        META {fmtProbability(rec.meta.meta_score)}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <div className={cn('text-sm font-mono', getScoreColor(rec.composite_score))}>
                        {fmtSignal(rec.composite_score)}
                      </div>
                      <div className="text-xs text-text-secondary">score</div>
                    </div>
                    <div className="text-right min-w-[60px]">
                      <div className="text-sm font-mono text-bloomberg">
                        {fmtProbability(rec.confidence)}
                      </div>
                      <div className="text-xs text-text-secondary">conf</div>
                    </div>
                    <div className="text-right min-w-[60px]">
                      <div className="text-sm font-mono text-green">
                        {formatPositionSize(rec.position_pct ?? rec.kelly_pct ?? 0)}
                      </div>
                      <div className="text-xs text-text-secondary">size</div>
                    </div>
                    <ArrowUp className="w-4 h-4 text-green" />
                  </div>
                </div>

                {showDetails === rec.ticker && (
                  <div className="mt-3 pt-3 border-t border-border">
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs mb-2">
                      <div><span className="text-text-secondary">Sector:</span> {rec.sector || 'N/A'}</div>
                      <div><span className="text-text-secondary">Factor:</span> <span style={{ color: FACTOR_COLORS[rec.factor || 'value'] }}>{rec.factor || 'N/A'}</span></div>
                      <div><span className="text-text-secondary">Mkt Cap:</span> {fmtMagnitude(rec.market_cap)}</div>
                      <div><span className="text-text-secondary">Price:</span> ${fmtMagnitude(rec.last_price, 2)}</div>
                    </div>
                    {/* Layer Contributions (v2.0) */}
                    {rec.layer_contributions && (
                      <div className="mt-2">
                        <div className="text-xs text-text-tertiary mb-1">Signal attribution</div>
                        <div className="grid grid-cols-7 gap-1">
                          {Object.entries(rec.layer_contributions).map(([layer, value]) => (
                            <div key={layer} className="bg-surface-2 p-1.5 rounded text-center">
                              <div className="text-2xs text-text-tertiary uppercase">{layer.slice(0, 4)}</div>
                              <div
                                className={cn('font-mono text-xs', value > 0 ? 'text-green' : value < 0 ? 'text-red' : 'text-text-secondary')}
                                style={{ color: value !== 0 ? LAYER_COLORS[layer] : undefined }}
                              >
                                {formatLayerContrib(value)}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </CardContent>
            </Card>
            </div>
          ))}
        </div>
      )}

      {/* Shorts Panel */}
      {activeTab === 'shorts' && (
        <div className="space-y-2">
          {shorts.slice(0, 10).map((rec, i) => (
            <div
              key={rec.ticker}
              onClick={() => setShowDetails(showDetails === rec.ticker ? null : rec.ticker)}
              className="cursor-pointer"
            >
            <Card className="bg-surface-1 border-border hover:border-bloomberg-border transition-colors">
              <CardContent className="p-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-mono text-text-tertiary w-4">{i + 1}</span>
                    <div>
                      <div className="font-mono font-medium">{rec.ticker}</div>
                      <div className="text-xs text-text-secondary truncate max-w-[200px]">{rec.name}</div>
                    </div>
                    {/* Signal Attribution Badges (v2.0) */}
                    {rec.top_drivers?.slice(0, 2).map((driver) => (
                      <span
                        key={driver}
                        className="inline-flex items-center px-1.5 py-0.5 rounded text-2xs font-medium border"
                        style={{
                          backgroundColor: `${LAYER_COLORS[driver]}20`,
                          color: LAYER_COLORS[driver],
                          borderColor: LAYER_COLORS[driver],
                        }}
                      >
                        {driver}
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <div className={cn('text-sm font-mono', getScoreColor(rec.composite_score))}>
                        {fmtSignal(rec.composite_score)}
                      </div>
                      <div className="text-xs text-text-secondary">score</div>
                    </div>
                    <div className="text-right min-w-[60px]">
                      <div className="text-sm font-mono text-bloomberg">
                        {fmtProbability(rec.confidence)}
                      </div>
                      <div className="text-xs text-text-secondary">conf</div>
                    </div>
                    <div className="text-right min-w-[60px]">
                      <div className="text-sm font-mono text-red">
                        {formatPositionSize(Math.abs(rec.position_pct ?? rec.kelly_pct ?? 0))}
                      </div>
                      <div className="text-xs text-text-secondary">size</div>
                    </div>
                    <ArrowDown className="w-4 h-4 text-red" />
                  </div>
                </div>

                {showDetails === rec.ticker && (
                  <div className="mt-3 pt-3 border-t border-border">
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs mb-2">
                      <div><span className="text-text-secondary">Sector:</span> {rec.sector || 'N/A'}</div>
                      <div><span className="text-text-secondary">Factor:</span> <span style={{ color: FACTOR_COLORS[rec.factor || 'value'] }}>{rec.factor || 'N/A'}</span></div>
                      <div><span className="text-text-secondary">Mkt Cap:</span> {fmtMagnitude(rec.market_cap)}</div>
                      <div><span className="text-text-secondary">Price:</span> ${fmtMagnitude(rec.last_price, 2)}</div>
                    </div>
                    {/* Layer Contributions (v2.0) */}
                    {rec.layer_contributions && (
                      <div className="mt-2">
                        <div className="text-xs text-text-tertiary mb-1">Signal attribution</div>
                        <div className="grid grid-cols-7 gap-1">
                          {Object.entries(rec.layer_contributions).map(([layer, value]) => (
                            <div key={layer} className="bg-surface-2 p-1.5 rounded text-center">
                              <div className="text-2xs text-text-tertiary uppercase">{layer.slice(0, 4)}</div>
                              <div
                                className={cn('font-mono text-xs', value > 0 ? 'text-green' : value < 0 ? 'text-red' : 'text-text-secondary')}
                                style={{ color: value !== 0 ? LAYER_COLORS[layer] : undefined }}
                              >
                                {formatLayerContrib(value)}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </CardContent>
            </Card>
            </div>
          ))}
        </div>
      )}

      {/* Pair Trades Panel */}
      {activeTab === 'pairs' && (
        <div className="space-y-2">
          {pair_trades.length > 0 ? pair_trades.slice(0, 8).map((pair) => (
            <Card key={`${pair.long_ticker}-${pair.short_ticker}`} className="bg-surface-1 border-border">
              <CardContent className="p-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <div className="bg-green-dim text-green px-2 py-1 rounded text-xs font-mono">
                      +{pair.long_ticker}
                    </div>
                    <div className="text-text-tertiary">/</div>
                    <div className="bg-red-dim text-red px-2 py-1 rounded text-xs font-mono">
                      -{pair.short_ticker}
                    </div>
                    {pair.sector && (
                      <Badge variant="neutral" className="text-xs">
                        {pair.sector}
                      </Badge>
                    )}
                  </div>
                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <div className="text-sm font-mono text-bloomberg">
                        {fmtSignal(pair.net_score)}
                      </div>
                      <div className="text-xs text-text-secondary">net score</div>
                    </div>
                  </div>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-4 text-xs">
                  <div className="text-green">
                    <span className="text-text-secondary">Long:</span> {pair.long_name}
                  </div>
                  <div className="text-red">
                    <span className="text-text-secondary">Short:</span> {pair.short_name}
                  </div>
                </div>
              </CardContent>
            </Card>
          )) : (
            <Card className="bg-surface-1 border-border p-8 text-center">
              <p className="text-text-secondary text-sm">No pair trades available for current regime</p>
            </Card>
          )}
        </div>
      )}

      {/* Factor Rotation Panel */}
      {activeTab === 'factors' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Card className="bg-surface-1 border-border">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-mono text-text-secondary">
                Factor weights ({fmtRegime(regime)})
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="space-y-2">
                {/* Factor weights from factor_summary if available */}
                {factorSummary ? (
                  <>
                    {Object.entries(factorSummary.regime_weights || {})
                      .sort((a, b) => b[1] - a[1])
                      .map(([factor, weight]) => (
                        <div key={factor} className="flex items-center justify-between p-2 bg-bg border border-border">
                          <div className="flex items-center gap-2">
                            <div
                              className="w-2 h-2 rounded-full"
                              style={{ backgroundColor: FACTOR_COLORS[factor] || '#6b7280' }}
                            />
                            <span className="text-xs font-mono uppercase">{factor.replace('_', ' ')}</span>
                          </div>
                          <div className="flex items-center gap-3">
                            <div className="h-1 bg-surface-4 rounded" style={{ width: '60px' }}>
                              <div
                                className="h-full rounded"
                                style={{ width: `${Math.min(weight * 100, 100)}%`, backgroundColor: FACTOR_COLORS[factor] || '#6b7280' }}
                              />
                            </div>
                            <span className="text-xs font-mono min-w-[40px] text-right">{fmtProbability(weight)}</span>
                          </div>
                        </div>
                      ))}
                  </>
                ) : (
                  // Fallback to static display
                  ['growth', 'momentum', 'quality', 'value', 'low_vol'].map((factor) => (
                    <div key={factor} className="flex items-center justify-between p-2 bg-bg border border-border">
                      <div className="flex items-center gap-2">
                        <div
                          className="w-2 h-2 rounded-full"
                          style={{ backgroundColor: FACTOR_COLORS[factor] }}
                        />
                        <span className="text-xs font-mono uppercase">{factor.replace('_', ' ')}</span>
                      </div>
                      <Badge variant="neutral" className="text-xs">
                        Dynamic
                      </Badge>
                    </div>
                  ))
                )}
              </div>
            </CardContent>
          </Card>

          <Card className="bg-surface-1 border-border">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-mono text-text-secondary">
                Regime thesis
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-text-secondary">
                {regime.toLowerCase().includes('goldilocks') && 'Growth and momentum dominate in Goldilocks conditions. Quality provides downside protection.'}
                {regime.toLowerCase().includes('reflation') && 'Value and cyclical factors outperform during reflation. Momentum captures trending themes.'}
                {regime.toLowerCase().includes('slowdown') && 'Defensive factors (quality, low vol, duration) lead in slowdowns. Credit exposure provides carry.'}
                {regime.toLowerCase().includes('stagflation') && 'Inflation-sensitive assets and low volatility outperform. Quality screens for margin resilience.'}
                {!['goldilocks', 'reflation', 'slowdown', 'stagflation'].some(r => regime.toLowerCase().includes(r)) && 'Factor timing based on macro regime analysis.'}
              </p>
              {/* Signal Z-Scores (v2.0) */}
              {factorSummary && (
                <div className="mt-4 pt-4 border-t border-border">
                  <div className="text-xs text-text-tertiary mb-2">Signal z-scores</div>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="flex justify-between text-xs">
                      <span>Value</span>
                      <span className={factorSummary.value_z > 0 ? 'text-green' : 'text-red'}>
                        {fmtSignal(factorSummary.value_z)}
                      </span>
                    </div>
                    <div className="flex justify-between text-xs">
                      <span>Momentum</span>
                      <span className={factorSummary.momentum_z > 0 ? 'text-green' : 'text-red'}>
                        {fmtSignal(factorSummary.momentum_z)}
                      </span>
                    </div>
                    <div className="flex justify-between text-xs">
                      <span>Quality</span>
                      <span className={factorSummary.quality_z > 0 ? 'text-green' : 'text-red'}>
                        {fmtSignal(factorSummary.quality_z)}
                      </span>
                    </div>
                    <div className="flex justify-between text-xs">
                      <span>BAB</span>
                      <span className={factorSummary.bab_z > 0 ? 'text-green' : 'text-red'}>
                        {fmtSignal(factorSummary.bab_z)}
                      </span>
                    </div>
                    <div className="flex justify-between text-xs">
                      <span>Carry</span>
                      <span className={factorSummary.carry_z > 0 ? 'text-green' : 'text-red'}>
                        {fmtSignal(factorSummary.carry_z)}
                      </span>
                    </div>
                    <div className="flex justify-between text-xs">
                      <span>Trend</span>
                      <span className={factorSummary.trend_z > 0 ? 'text-green' : 'text-red'}>
                        {fmtSignal(factorSummary.trend_z)}
                      </span>
                    </div>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Methodology Panel (v2.0) */}
      {activeTab === 'methodology' && (
        <div className="space-y-4">
          {/* How recommendations are produced — what the backend actually computes. */}
          <Card className="bg-surface-1 border-border">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-mono text-text-secondary flex items-center gap-2">
                <BookOpen className="w-3 h-3" />
                Methodology
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="space-y-2">
                {[
                  { key: 'regime', name: 'Macro regime', desc: 'Growth (S&P 500 momentum), inflation (CPI and 10Y breakeven), liquidity (DXY, policy rate vs 10Y) and risk appetite (VIX) signals classify the regime.' },
                  { key: 'value', name: 'Expected returns', desc: 'Building-block capital market assumptions: equities = earnings yield + 10Y breakeven inflation; bonds = current yield; TIPS = real yield + breakeven.' },
                  { key: 'momentum', name: 'Position sizing', desc: 'Rule-based target weights for SPY, QQQ, TLT, GLD and a volatility hedge, scaled by the growth, liquidity and inflation signals and the 12-month recession probability.' },
                  { key: 'quality', name: 'Recession risk', desc: 'Estrella–Mishkin probit on the 10Y–3M spread, a logistic model, and the real-time Sahm rule.' },
                  { key: 'trend', name: 'Momentum filter', desc: 'Absolute 12-1 month momentum; a negative reading dampens risk-on recommendations.' },
                ].map((layer) => (
                  <div key={layer.key} className="flex items-start gap-3 p-2 bg-bg border border-border rounded">
                    <div className="w-2 h-2 mt-1.5 rounded-full shrink-0" style={{ backgroundColor: LAYER_COLORS[layer.key] }} />
                    <div>
                      <div className="text-sm font-medium">{layer.name}</div>
                      <div className="text-xs text-text-secondary">{layer.desc}</div>
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>

          {/* References for the methods above */}
          <Card className="bg-surface-1 border-border">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-mono text-text-secondary">
                References
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                {[
                  { paper: 'The Yield Curve as a Predictor of U.S. Recessions', authors: 'Estrella, Mishkin (1998)', journal: 'Review of Economics and Statistics' },
                  { paper: 'Direct Stimulus Payments to Individuals', authors: 'Sahm (2019)', journal: 'Brookings Institution (Sahm rule)' },
                  { paper: 'The Equity Risk Premium', authors: 'Grinold, Kroner (2002)', journal: 'Investment Insights (building-block returns)' },
                  { paper: 'Time Series Momentum', authors: 'Moskowitz, Ooi, Pedersen (2012)', journal: 'Journal of Financial Economics' },
                  { paper: 'A New Approach to the Economic Analysis of Nonstationary Time Series', authors: 'Hamilton (1989)', journal: 'Econometrica' },
                  { paper: 'Value and Momentum Everywhere', authors: 'Asness, Moskowitz, Pedersen (2013)', journal: 'Journal of Finance' },
                ].map((ref, i) => (
                  <div key={i} className="p-2 bg-surface-2 rounded">
                    <div className="font-medium text-text-primary">{ref.paper}</div>
                    <div className="text-text-secondary">{ref.authors}</div>
                    <div className="text-text-tertiary">{ref.journal}</div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>

          {/* Position Sizing */}
          <Card className="bg-surface-1 border-border">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-mono text-text-secondary">
                Position sizing methodology
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="text-sm text-text-secondary space-y-2">
                <p>
                  <strong className="text-text-primary">Kelly Criterion:</strong> Position sizes derived from
                  edge / variance with half-Kelly adjustment for uncertainty.
                </p>
                <p>
                  <strong className="text-text-primary">Volatility Targeting:</strong> All positions scaled to
                  10% annual volatility target using EWMA realized vol.
                </p>
                <p>
                  <strong className="text-text-primary">Cross-Asset Normalization:</strong> Z-scores computed
                  within asset class before global combination.
                </p>
              </div>
            </CardContent>
          </Card>

          {/* Engine Metadata */}
          {meta && (
            <Card className="bg-surface-1 border-border">
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-mono text-text-secondary">
                  Engine metadata
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 gap-4 text-xs">
                  <div>
                    <span className="text-text-tertiary">Version:</span>
                    <span className="ml-2 text-text-primary">{meta.engine_version}</span>
                  </div>
                  <div>
                    <span className="text-text-tertiary">Computed:</span>
                    <span className="ml-2 text-text-primary">
                      {new Date(meta.computed_at).toLocaleString()}
                    </span>
                  </div>
                  <div className="col-span-2">
                    <span className="text-text-tertiary">Sources:</span>
                    <span className="ml-2 text-text-primary">{meta.sources?.join(', ')}</span>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {/* v3.0: Signal Health Panel */}
      {activeTab === 'health' && (
        <div className="space-y-4">
          {/* Rolling IC Table */}
          {signalHealth && (
            <Card className="bg-surface-1 border-border">
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-mono text-text-secondary">
                  SIGNAL IC HEALTH (Rolling 3-Month)
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-2">
                  <div className="grid grid-cols-6 gap-2 text-xs font-mono text-text-tertiary pb-2 border-b border-border">
                    <div>Layer</div>
                    <div>Rolling IC</div>
                    <div>ICIR</div>
                    <div>Stability</div>
                    <div>Status</div>
                    <div className="text-right">Weight</div>
                  </div>
                  {Object.entries(signalHealth.layer_ic).map(([layer, data]) => (
                    <div key={layer} className="grid grid-cols-6 gap-2 text-xs py-1 border-b border-border-subtle last:border-0">
                      <div className="font-mono capitalize flex items-center gap-2">
                        <div
                          className="w-2 h-2 rounded-full"
                          style={{ backgroundColor: LAYER_COLORS[layer] }}
                        />
                        {layer}
                      </div>
                      <div className={cn(
                        'font-mono',
                        data.rolling_ic >= 0.05 ? 'text-green' : data.rolling_ic >= 0.01 ? 'text-amber' : 'text-red'
                      )}>
                        {fmtSignal(data.rolling_ic)}
                      </div>
                      <div className="font-mono text-text-secondary">{fmtSignal(data.icir)}</div>
                      <div className="font-mono text-text-secondary">{fmtProbability(data.ic_stability)}</div>
                      <div>
                        <Badge
                          variant={data.health === 'HEALTHY' ? 'success' : data.health === 'ACCEPTABLE' ? 'warning' : 'danger'}
                          className="text-2xs"
                        >
                          {data.health}
                        </Badge>
                      </div>
                      <div className="font-mono text-right text-text-secondary">{fmtProbability(data.weight_mult)}</div>
                    </div>
                  ))}
                </div>              </CardContent>
            </Card>
          )}

          {/* Factor Crowding Table */}
          {crowding && (
            <Card className="bg-surface-1 border-border">
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-mono text-text-secondary">
                  FACTOR CROWDING (MSCI Model)
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-2">
                  <div className="grid grid-cols-5 gap-2 text-xs font-mono text-text-tertiary pb-2 border-b border-border">
                    <div>Factor</div>
                    <div>Score</div>
                    <div>Level</div>
                    <div>Correlation</div>
                    <div className="text-right">Positions</div>
                  </div>
                  {Object.entries(crowding.factor_crowding).map(([factor, data]) => (
                    <div key={factor} className="grid grid-cols-5 gap-2 text-xs py-1 border-b border-border-subtle last:border-0">
                      <div className="font-mono capitalize flex items-center gap-2">
                        <div
                          className="w-2 h-2 rounded-full"
                          style={{ backgroundColor: LAYER_COLORS[factor] }}
                        />
                        {factor}
                      </div>
                      <div className={cn(
                        'font-mono',
                        data.score >= 0.65 ? 'text-red' : data.score >= 0.50 ? 'text-amber' : 'text-green'
                      )}>
                        {fmtSignal(data.score)}
                      </div>
                      <div>
                        <Badge
                          variant={
                            data.level === 'low' ? 'success' :
                            data.level === 'medium' ? 'warning' :
                            data.level === 'high' ? 'danger' : 'danger'
                          }
                          className="text-2xs"
                        >
                          {data.level.toUpperCase()}
                        </Badge>
                      </div>
                      <div className="font-mono text-text-secondary">{data.direction}</div>
                      <div className="font-mono text-right text-text-secondary">{data.n_positions}</div>
                    </div>
                  ))}
                </div>                <div className="mt-4 pt-4 border-t border-border">
                  <div className="flex items-center justify-between">
                    <div className="text-xs text-text-secondary">
                      Portfolio Crowding Score: <span className={cn(
                        'font-mono font-medium',
                        crowding.portfolio_crowding_score >= 0.65 ? 'text-red' :
                        crowding.portfolio_crowding_score >= 0.50 ? 'text-amber' : 'text-green'
                      )}>{fmtSignal(crowding.portfolio_crowding_score)}</span>
                    </div>
                    <div className="text-xs text-text-secondary">
                      Size Multiplier: <span className="font-mono font-medium text-bloomberg">{fmtProbability(crowding.size_multiplier)}</span>
                    </div>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Meta-Labeling Summary */}
          {metaStats && (
            <Card className="bg-surface-1 border-border">
              <CardHeader className="pb-2">
                <CardTitle className="text-xs font-mono text-text-secondary">
                  META-LABELING FILTER (Lopez de Prado)
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <div className="text-xs text-text-secondary">Filter Weights</div>
                    {[
                      { name: 'Regime Consistency', weight: '30%', desc: 'Trade agrees with current regime' },
                      { name: 'Signal Strength', weight: '25%', desc: 'Z-score magnitude' },
                      { name: 'Crowding Safety', weight: '20%', desc: 'Factor not crowded' },
                      { name: 'Vol Environment', weight: '15%', desc: 'Signal-vol compatibility' },
                      { name: 'Signal Health', weight: '10%', desc: 'IC health of top driver' },
                    ].map((f) => (
                      <div key={f.name} className="flex items-center justify-between text-xs">
                        <span className="text-text-secondary">{f.name}</span>
                        <span className="font-mono text-text-primary">{f.weight}</span>
                      </div>
                    ))}
                  </div>                  <div className="space-y-2">
                    <div className="text-xs text-text-secondary">Meta Statistics</div>
                    <div className="grid grid-cols-2 gap-2 text-xs">
                      <div className="text-text-secondary">Total Candidates</div>
                      <div className="font-mono text-right">{metaStats.total_candidates}</div>                      <div className="text-text-secondary">Passed Filter</div>
                      <div className="font-mono text-right text-green">{metaStats.passed_meta}</div>                      <div className="text-text-secondary">Filtered Out</div>
                      <div className="font-mono text-right text-amber">{metaStats.filtered_out}</div>                      <div className="text-text-secondary">Avg Meta Score</div>
                      <div className="font-mono text-right text-bloomberg">{fmtProbability(metaStats.avg_meta_score)}</div>
                    </div>                  </div>
                </div>              </CardContent>
            </Card>
          )}
        </div>
      )}

      {/* Footer */}
      <div className="mt-4 flex justify-between items-center text-xs text-text-tertiary">
        <span>
          Generated {generated_at ? new Date(generated_at).toLocaleString() : '—'}
          {recommendations.duration_seconds && ` · ${fmtMagnitude(recommendations.duration_seconds, 1)}s`}
        </span>
        <span>{summary?.total_scored != null ? `${summary.total_scored.toLocaleString()} assets scored` : ''}</span>
      </div>
    </div>
  );
}
