/**
 * Signal stack and momentum types
 * Contains: Signals, signal stack, momentum, nowcast, liquidity, sentiment, etc.
 */

// ── Nowcast & Macro Conditions ────────────────────────────────────────────────

export interface NowcastComponent {
  name: string;
  weight: number;
  contribution: number;
  status: string;
}

/** One published nowcast (Atlanta Fed GDPNow, NY Fed staff nowcast). */
export interface NowcastModel { model: string; value: number | null; quarter?: string; asOf: string | null; nextQuarter?: number | null; change?: number | null; change4w?: number | null }

export interface NowcastData {
  available?: boolean;
  gdpNowcast: number;
  nowcastQoQ: number;
  nowcastYoY: number | null;
  quarter?: string;
  /** [low, high] across the Fed nowcasts in the live payload; {lower, upper, rmse} in older ones. */
  confidenceInterval: [number, number] | { lower: number; upper: number; rmse?: number } | null;
  bandType?: string;
  /** ±1 RMSE of GDPNow's final estimates vs BEA GDP (statistical band, ≈68%). */
  errorBand?: { low: number; high: number; level: string; rmse_pp: number; mae_pp: number; bias_pp: number; quarters: number; from: string; to: string; basis: string;
    /** Horizon band only: the nowcast less GDPNow's average error at this distance from the release. */
    centre?: number; target?: string; days_to_release?: number; days_window?: number; estimates?: number;
    rmse_vs_revised_pp?: number; final_estimate_rmse_vs_revised_pp?: number } | null;
  /** Where today sits between quarter start and the approximate BEA advance estimate. */
  releaseCalendar?: { quarter_start: string; quarter_end: string; advance_estimate_approx: string; days_into_quarter: number; days_to_advance_estimate: number; share_of_window_elapsed: number } | null;
  models?: NowcastModel[];
  components: NowcastComponent[];
  revisionHistory: { date: string; value?: number | null; nowcast?: number; actual?: number | null }[];
  methodology?: string;
  lastUpdated: string;
}

/** A liquidity input. Live rows are {name, value, status, contribution (the input's weight)}. */
export interface LiquidityIndicator {
  name: string;
  value: number | null;
  status?: string;
  contribution?: number | null;
  formatted?: string;
  zScore?: number;
  trend?: string;
  interpretation?: string;
}

export interface LiquidityConditionsData {
  /** 0–1 model score in the live payload (`compositeScore` in older ones). */
  liquidityScore?: number | null;
  compositeScore?: number | null;
  regime: string;
  indicators: LiquidityIndicator[];
  fedPolicyStance: string;
  fedTargetUpper?: number | null;
  fedLastMove?: { date: string; from: number; to: number; bp: number } | null;
  creditAvailability: string;
  hyOas?: number | null;
  description: string;
}

export interface SentimentGauge {
  name: string;
  value: number;
  formatted?: string;
  /** How to show the value: a ratio (put/call), points (AAII spread), else a percentage. */
  format?: 'ratio' | 'points';
  signal: string;
  percentile?: number;
  description?: string;
  tenDayAverage?: number;
  total?: number;
  index?: number;
}

export interface SentimentRiskData {
  compositeRiskAppetite: number;
  regime: string;
  gauges: SentimentGauge[];
  vixTermStructure: {
    ratio?: number;
    structure?: string;
    interpretation?: string;
  };
  aaiiSentiment: {
    bullBearSpread?: number;
    signal?: string;
    percentile?: number;
    inferredFrom?: string;
    /** AAII survey shares (%), spread (points) and its percentile since 1987. */
    bullish?: number | null;
    neutral?: number | null;
    bearish?: number | null;
    spread?: number | null;
    spreadPercentile?: number | null;
    date?: string;
    contrarian?: string;
    /** First week held, how many weeks the percentile is over, where the figures came from. */
    since?: string;
    percentileWeeks?: number;
    source?: string;
    downloadBlocked?: boolean;
  };
  crossAssetMomentum: {
    averageMomentum: number;
    assets: { asset: string; momentum3m: number; signal: string }[];
    regime: string;
  };
  contrarianSignal: string;
  description: string;
  available?: boolean;
  riskLevel?: string;
  source?: string;
  lastUpdated?: string;
}

/** A valuation metric; live rows carry `value`, older ones `currentValue`. z-score and mean are null without history. */
export interface ValuationMetric {
  name: string;
  value?: number | null;
  currentValue?: number | null;
  historicalMean: number | null;
  zScore: number | null;
  percentile: number | null;
  signal?: string;
  interpretation?: string;
}

/** Valuation: the live payload sends `metrics` (and `available`); the composite fields are the older shape. */
export interface ValuationFilterData {
  available?: boolean;
  compositeScore?: number | null;
  regime?: string;
  metrics: ValuationMetric[];
  expectedReturns?: Record<string, number>;
  description?: string;
}

export interface AssetMomentum {
  asset: string;
  return12m: number;
  return1m: number;
  momentum12_1: number;
  dampenedSignal: number;
  rawSignal: string;
  interpretation: string;
}

export interface MomentumVetoData {
  vetoActive: boolean;
  dampenerApplied: number;
  assets: AssetMomentum[];
  portfolioAdjustment: {
    action: string;
    magnitude: number;
    affectedAssets: string[];
    rationale: string;
  };
  description?: string;
  reasoning?: string;
  /** Older payloads name the asset list `assetMomentum`. */
  assetMomentum?: AssetMomentum[];
}

// ── Correlation & Portfolio Construction ─────────────────────────────────────

export interface CorrelationPair {
  assetPair: string;
  correlation60d: number;
  regime: string;
  interpretation: string;
}

export interface CorrelationRegimeData {
  currentRegime: string;
  equityBondCorrelation: number;
  switchTriggered: boolean;
  fallbackStrategy: string;
  correlations: CorrelationPair[];
  riskParityAdjustment: {
    normalWeights: Record<string, number>;
    adjustedWeights: Record<string, number>;
    rationale: string;
  };
  description: string;
}

export interface RiskParityAsset {
  asset: string;
  volatility: number;
  targetRisk: number;
  currentWeight: number;
  proposedWeight: number;
  contribution: number;
}

export interface RiskParityCorrelation {
  pair: string;
  correlation: number;
  regime: 'diversifying' | 'neutral' | 'concentrated';
}

/** One holding of the inverse-volatility allocation (riskParityAllocation.holdings). */
export interface RiskParityHolding {
  ticker: string;
  sector?: string;
  annualisedVol: number | null;
  baseWeight: number;
  signalScore?: number | null;
  signal?: string;
  conviction?: string;
  adjustedWeight: number;
  targetAllocationPct: number;
}

/** Risk-parity allocation: the live payload lists `holdings`; `assets`/`correlations` are the older shape. */
export interface RiskParityData {
  holdings?: RiskParityHolding[];
  totalHoldings?: number;
  methodology?: string;
  regimeAdjustmentActive?: boolean;
  assets?: RiskParityAsset[];
  correlations?: RiskParityCorrelation[];
  leverage: number | null;
  portfolioVolatility: number | null;
  portfolioVol?: number | null;
  targetVolatility: number | null;
  diversificationRatio?: number | null;
  rebalancingNeeded: boolean | null;
  lastRebalanced: string | null;
  lastUpdated?: string;
  weightDrift20d?: number | null;
}

// ── Expected Returns & Alpha Signals ─────────────────────────────────────────

export interface ExpectedReturnScenario {
  scenario: string;
  probability: number;
  expectedReturn: number;
  confidenceInterval: [number, number];
  /** Months of history in this regime, transitions into it and months in the current regime. */
  months?: number;
  transitionCount?: number;
  fromMonths?: number;
}

export interface ExpectedReturnsData {
  /** A fraction (older payloads); the live one sends weightedPortfolioReturn in percent instead. */
  currentRegimeReturn?: number;
  weightedPortfolioReturn?: number | null;
  currentQuadrant?: string;
  sectors?: unknown[];
  next12Months: ExpectedReturnScenario[];
  byAssetClass: Record<string, number>;
  riskAdjustedReturns: Record<string, number>;
}

export interface PureAlphaSignal {
  name: string;
  category: 'value' | 'momentum' | 'carry' | 'volatility' | 'sentiment';
  signal: number;
  zScore: number;
  percentile: number;
  strength: 'weak' | 'moderate' | 'strong';
  direction: 'long' | 'short' | 'neutral';
  confidence: number;
  description: string;
}

export interface PureAlphaData {
  signals: PureAlphaSignal[];
  compositeScore: number;
  /** 'trending' / 'quiet' = cross-asset momentum intensity (legacy: expansion/contraction/neutral). */
  regime: 'trending' | 'quiet' | 'expansion' | 'contraction' | 'neutral';
  regimeDescription?: string;
  topIdeas: string[];
}

// ── CTA Trend Signals ─────────────────────────────────────────────────────────

export interface TrendSignal {
  return: number | null;
  signal: number | null;
}

/** One asset's trend by horizon. Rows grouped from the flat `signals` list carry only ticker, name, signals and direction. */
export interface TrendAsset {
  ticker: string;
  name: string;
  assetClass?: string;
  signals: {
    fast: TrendSignal;
    medium: TrendSignal;
    slow: TrendSignal;
  };
  trendScore?: number;
  direction: 'UPTREND' | 'DOWNTREND' | 'NO TREND';
  conviction?: 'High' | 'Medium' | 'Low';
  regimeExpected?: string;
  contradiction?: boolean;
  note?: string;
}

/** One asset × horizon signal as the backend sends it (trendSignals.signals). */
export interface TrendSignalRow {
  asset: string;
  direction: string;
  strength: number | null;
  timeframe: string;
  confidence?: number | null;
  tStat?: number | null;
}

export interface TrendContradiction {
  ticker: string;
  expected: string;
  actual: string;
  conviction: string;
  warning: string;
}

export interface TrendSummary {
  uptrends: number;
  downtrends: number;
  noTrend?: number;
  contradictions: number;
  overallTrendRegime: string;
}

/** Trend signals: the current backend sends the flat `signals` list; the grouped fields are the older shape. */
export interface TrendSignalsData {
  available?: boolean;
  signals?: TrendSignalRow[];
  aggregateScore?: number | null;
  regime?: string;
  methodology?: string;
  assets?: TrendAsset[];
  summary?: TrendSummary;
  contradictions?: TrendContradiction[];
  ctaSignal?: 'BULLISH' | 'BEARISH' | 'NEUTRAL';
  lastUpdated: string;
}

// ── Alternative Data: News, GMO, Geopolitical, Options ───────────────────────

export interface NewsSentimentData {
  overall: {
    score: number;
    label: string;
    momentum: number | null;
    momentumLabel: string;
    articleCount: number;
    timeWindow?: string;
  };
  /** Score is null when fewer than 3 headlines mention the theme. */
  byTheme: {
    inflation: { score: number | null; label: string; articleCount: number };
    growth: { score: number | null; label: string; articleCount: number };
    fed: { score: number | null; label: string; articleCount: number };
  };
  regimeConsistent: boolean;
  topBearishHeadlines: Array<{
    headline: string;
    source: string;
    score: number;
    publishedAt: string;
  }>;
  topBullishHeadlines: Array<{
    headline: string;
    source: string;
    score: number;
    publishedAt: string;
  }>;
  divergenceAlert?: string | null;
  lastUpdated: string;
  error?: string;
  source?: string;
  overallSentiment?: string;
  score?: number | null;
  trend?: string;
}

/**
 * A capital-market assumption. Live rows are building-block estimates {assetClass, proxy, expectedReturn, volatility,
 * sharpeRatio, components}; the valuation fields are the older shape.
 */
export interface GMOForecast {
  assetClass: string;
  proxy?: string;
  ticker?: string;
  expectedReturn?: number | null;
  volatility?: number | null;
  sharpeRatio?: number | null;
  confidence?: number | null;
  /** Building block → contribution (% a year). */
  components?: Record<string, number>;
  currentValuation?: { metric: string; value: number; historicalAvg: number };
  overvaluation?: number;
  expectedReturn7Y?: number;
  incomeYield?: number;
  totalExpectedReturn?: number | null;
  signal?: 'STRONG BUY' | 'BUY' | 'NEUTRAL' | 'AVOID' | 'STRONG AVOID';
  gmoNote?: string;
}

export interface GMOForecastsData {
  available?: boolean;
  forecasts: GMOForecast[];
  riskFreeRate?: number | null;
  breakeven?: number | null;
  methodology?: string;
  asOfDate?: string;
  disclaimer?: string;
  tensions?: Array<{
    assetClass: string;
    shortTermSignal: string;
    longTermSignal: string;
    divergence: boolean;
  }>;
  summary?: {
    strongBuy: number;
    buy: number;
    neutral: number;
    avoid: number;
    strongAvoid: number;
    avgExpectedReturn: number | null;
  };
  lastUpdated: string;
  error?: string;
}

export interface GeopoliticalRiskComponent {
  value: number;
  zscore: number;
  trend: string;
  series: string;
  asOf?: string;
}

export interface GeopoliticalRiskData {
  tailRiskScore: number;
  tailRiskLevel: 'Extreme' | 'Elevated' | 'Moderate' | 'Low';
  components: {
    geopoliticalRisk: GeopoliticalRiskComponent;
    policyUncertainty: GeopoliticalRiskComponent;
    financialStress: GeopoliticalRiskComponent;
  };
  confidenceAdjustment: number;
  interpretation: string;
  note: string;
  lastUpdated: string;
}

export interface OptionsComponent {
  value: number;
  normalised: number;
  level: string;
}

export interface OptionsTermStructure {
  slope: number;
  normalised: number;
  structure: string;
}

export interface OptionsContrarianSignal {
  signal: 'BULLISH' | 'BEARISH' | 'NEUTRAL';
  strength: 'Strong' | 'Moderate' | 'None';
  note: string;
}

export interface OptionsIntelligenceData {
  optionsFearComposite: number;
  sentiment: 'Extreme Fear' | 'Fear' | 'Neutral' | 'Greed' | 'Extreme Greed';
  contrarian: OptionsContrarianSignal;
  components: {
    vix?: OptionsComponent;
    vvix?: OptionsComponent;
    skew?: OptionsComponent;
    putCallRatio?: OptionsComponent;
    termStructure?: OptionsTermStructure;
  };
  interpretation: string;
  lastUpdated: string;
}

// ── Reflexivity & Factor Decomposition ───────────────────────────────────────

export interface ReflexivityLoop {
  loop: string;
  id: string;
  active: boolean;
  strength: number;
  severity: string;
  correlation: number;
  variables: {
    cause: { name: string; trend: string; change3m: number };
    effect: { name: string; trend: string; change3m: number };
  };
  interpretation: string;
  implication?: string;
  breakCondition: string;
}

export interface ReflexivityData {
  activeLoops: ReflexivityLoop[];
  inactiveLoops: ReflexivityLoop[];
  loopCount: {
    active: number;
    inactive: number;
  };
  reflexivityAlert: boolean;
  alertMessage: string;
  regimeImplication: string;
  lastUpdated: string;
  error?: string;
}

export interface FactorExposure {
  beta: number;
  optimal: number;
  alignment: number;
  signal: string;
}

export interface AssetBeta {
  ticker: string;
  weight?: number;
  equity?: number;
  rates?: number;
  inflation?: number;
  credit?: number;
  r2: number;
}

/** One factor's loading in the regression (exposure = beta; contribution = % of return variance). */
export interface FactorLoading { factor: string; exposure: number | null; contribution: number | null; tStat: number | null; significance: string }

/**
 * Factor decomposition. The current backend regresses one asset on ETF factor returns (asset, rSquared, factors);
 * the portfolio-alignment fields are the older shape.
 */
export interface FactorDecompositionData {
  available?: boolean;
  asset?: string;
  rSquared?: number | null;
  residual?: number | null;
  observations?: number;
  factors?: FactorLoading[];
  portfolioType?: string;
  factorExposures?: {
    equity: FactorExposure;
    rates: FactorExposure;
    inflation: FactorExposure;
    credit: FactorExposure;
  };
  overallAlignment?: number;
  alignmentLabel?: string;
  dominantFactor?: string;
  dominantFactorBeta?: number;
  interpretation: string;
  rebalanceSuggestions?: string[];
  assetBetas?: AssetBeta[];
  lastUpdated: string;
  error?: string;
}

// ── Horizon Analysis ──────────────────────────────────────────────────────────

export interface HorizonSignal {
  horizon: string;
  signal: string;
  source: string;
}

export interface AssetHorizonAnalysis {
  assetClass: string;
  signals: {
    shortTerm: HorizonSignal;
    mediumTerm: HorizonSignal;
    longTerm: HorizonSignal;
  };
  tensionScore: number;
  tensionType: string;
  recommendation: string;
  actionable: boolean;
}

export interface HorizonTensionSummary {
  fullyAligned: string[];
  partialTension: string[];
  fullyContradictory: string[];
  highestTension: string | null;
  tensionAlert: string | null;
}

export interface HorizonActionableSummary {
  fullyAlignedBuys: string[];
  fullyAlignedAvoids: string[];
  mixedSignals: string[];
  recommendation: string;
}

export interface HorizonSignalData {
  signal: 'RISK_ON' | 'RISK_OFF' | 'NEUTRAL';
  score: number;
  sources: string[];
  confidence: number;
}

export interface HorizonTension {
  type: string;
  description: string;
  severity: 'HIGH' | 'PARTIAL';
  implication: string;
}

export interface HorizonAnalysisData {
  short_term?: HorizonSignalData;
  medium_term?: HorizonSignalData;
  long_term?: HorizonSignalData;
  tensions?: HorizonTension[];
  aligned_count?: number;
  recommendation?: string;
  position_size_modifier?: number;
  assetAnalysis?: AssetHorizonAnalysis[];
  tensionSummary?: HorizonTensionSummary;
  actionableSummary?: HorizonActionableSummary;
  lastUpdated?: string;
  generated_at?: string;
  error?: string;
}

// ── ML Layer ──────────────────────────────────────────────────────────────────

export interface AnomalousFeature {
  feature: string;
  currentValue: number;
  historicalMean: number;
  zscore: number;
  percentile: number;
  interpretation: string;
}

export interface AnomalyDetectionData {
  anomalyScore: number;
  isAnomaly: boolean;
  severity: string;
  interpretation: string;
  anomalousFeatures: AnomalousFeature[];
  normalFeatures: string[];
  regimeImplication: string;
  historicalAnalog: string | null;
  lastUpdated: string;
  error?: string;
}

export interface LSTMPrediction {
  predictedNextRegime: string;
  currentRegimeProb: number;
  transitionWarning: boolean;
  rawProbabilities: Record<string, number>;
  blendedProbabilities: Record<string, number>;
  modelNote: string;
  confidence: string;
  trainedSteps?: number;
}

export interface LSTMPredictionData {
  lstmPrediction: LSTMPrediction;
  error?: string;
}

// ── Ensemble Signal ───────────────────────────────────────────────────────────

/** The dashboard's raw `ensemble` block: evidence-weighted inputs and the independence-adjusted direction vote. */
export interface BackendEnsemble {
  score: number | null;
  conviction: string | null;
  agreement: number | null;
  riskBudget: number | null;
  mode: string | null;
  bullishPct?: number | null;
  rawAgreement?: number | null;
  /** Independent data drivers after merging inputs that share one. */
  effectiveVotes?: number | null;
  /** Driver → share of its votes that are bullish. */
  driverShares?: Record<string, number>;
  components?: { name: string; score: number | null; weight: number; contribution: number | null; status?: string; reason?: string }[];
  votes?: { model: string; bullish: boolean; driver?: string }[];
}

export interface ModelContribution {
  model: string;
  signal: string;
  score: number;
  weight: number;
  weightedContribution: number;
}

export interface TopContributor {
  model: string;
  contribution: number;
}

export interface DissentingModel {
  model: string;
  score: number;
  note: string;
}

export interface EnsembleSignalData {
  ensembleScore: number;
  ensembleSignal: string;
  conviction: string | null;
  agreementRatio: number | null;
  signalDispersion: number | null;
  adaptiveWeightingActive: boolean;
  modelBreakdown: ModelContribution[];
  topContributors: TopContributor[];
  dissenting: DissentingModel[];
  riskBudgetFinal: number | null;
  interpretation: string;
  lastUpdated: string;
  regimeConflict?: boolean;
  regimeConflictNote?: string;
  error?: string;
}

export interface WeightAdaptation {
  model: string;
  oldWeight: number;
  newWeight: number;
  reason: string;
}

export interface EnsembleCalibration {
  riskOnAccuracy: number | null;
  riskOffAccuracy: number | null;
}

export interface PerformanceTrackingData {
  trackingPeriod: string;
  totalPredictions: number;
  regimeAccuracy: number | null;
  ensembleCalibration: EnsembleCalibration | null;
  modelAccuracies: Record<string, number>;
  weightAdaptations: WeightAdaptation[];
  note: string;
  lastUpdated: string;
  error?: string;
}

// ── System Health ─────────────────────────────────────────────────────────────

export interface HealthStatus {
  component: string;
  status: 'healthy' | 'degraded' | 'down' | 'unknown';
  latency?: number;
  lastCheck?: string;
  message?: string;
}

export interface SystemHealthData {
  overallStatus: 'healthy' | 'degraded' | 'critical' | 'unknown';
  apiStatus: HealthStatus;
  modelStatus: HealthStatus;
  dataPipeline: HealthStatus;
  cacheStatus: HealthStatus;
  uptime: string;
  version: string;
  activeModels: number;
  totalModels: number;
  lastPrediction: string;
  errorRate: number;
  avgLatency: number;
}

// ── Signal panels that fetch their own endpoint ─────────────────────────────

/** GET /api/v1/factor-validation: in- vs out-of-sample fit of each factor. */
export interface FactorValidationResponse {
  available: boolean;
  factors: {
    factor: string; available: boolean; in_sample_r2: number | null; out_of_sample_r2: number | null; r2_gap: number | null;
    beta: number | null; unstable: boolean; factor_max_drawdown_pct: number | null; n_obs: number; verdict: string;
  }[];
  n_tested: number;
  n_unstable: number;
  unstable_factors: string[];
  note: string;
  benchmark: string;
  observations: number;
  method: string;
  citation: string;
  as_of: string;
}

/** GET /api/v1/altdata/positioning: VIX term structure, correlation breakdowns and credit spreads. */
export interface AltPositioningResponse {
  available: boolean;
  vix_term_structure?: { points: Record<string, number | null>; slope_3m_spot: number | null; state: string; interpretation: string } | null;
  /** current_correlation is set whenever `available`. */
  correlation_alerts?: { pair: string; available: boolean; current_correlation: number; mean_correlation: number | null; zscore: number | null; breakdown: boolean; window_days: number }[];
  credit?: {
    available: boolean; hy_oas_bps: number | null; ig_oas_bps: number | null; hy_ig_spread_bps: number | null; hy_percentile: number | null;
    history_from: string; hy_zscore: number | null; hy_zscore_window: string; as_of: string; signal: string;
  } | null;
  computed_at?: string;
}

/** GET /api/v1/stream-agreement: macro, intermarket and flows reduced to one direction each. */
export interface StreamAgreementResponse {
  available: boolean;
  /** Stream → direction (+1 risk-on, −1 risk-off, 0 neutral). */
  streams: Record<string, number>;
  consensus_direction: string;
  agreeing_streams: number;
  opposing_streams: number;
  agreement_score: number;
  conviction: string;
  sizing_multiplier: number;
  note: string;
  inputs?: Record<string, Record<string, number | null>>;
  source: string;
  citation: string;
  as_of: string;
}

/** GET /api/v1/signal-attribution: each signal score broken into ranked input contributions. */
export interface SignalAttributionResponse {
  available: boolean;
  signals: {
    signal: string;
    score: number;
    trend: string;
    explanation_text: string;
    contributions: { input: string; value: number | null; contribution: number; unit: string; direction: string }[];
    driver: string;
  }[];
  source: string;
  as_of: string;
}
