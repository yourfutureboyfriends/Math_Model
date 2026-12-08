// Dashboard information architecture: panel groups in trading-day order. Shared by the
// sidebar, the workspace tabs and the command palette.

export interface NavItem {
  id: string;
  label: string;
  icon: string;
  permission: string;
  highlight?: boolean;
}

export interface NavSection {
  title: string;
  items: NavItem[];
}

// UPGRADE-9: Reorganized navigation for hedge fund workflow
// FIXED (PART 3): Sidebar reorganized per user spec
// Phase 3 IA redesign — grouped by the trading-day workflow (Brief → Signals → Risk →
// Forecasts → Decide → Positions → System), not by data category. Key fix: DECIDE (execution)
// is split out from POSITIONS (holdings/review). All panel ids preserved; see IA_CURRENT.md.
export const navigation: NavSection[] = [
  {
    title: 'OVERVIEW',
    items: [
      { id: 'macro-glance', label: 'At a Glance', icon: '◆', permission: 'master_signal', highlight: true },
      { id: 'macro-institutional-pulse', label: 'Institutional Macro Pulse', icon: '◆', permission: 'master_signal', highlight: true },
      { id: 'quant-glance', label: 'Research at a Glance', icon: '◆', permission: 'master_signal', highlight: true },
      { id: 'macro-model', label: 'Macro Model', icon: '◆', permission: 'master_signal', highlight: true },
      { id: 'morning-brief', label: 'Morning Brief', icon: '☀', permission: 'master_signal', highlight: true },
      { id: 'economic-calendar', label: 'Economic Calendar', icon: '◆', permission: 'economic_calendar', highlight: true },
      { id: 'master-signal', label: 'Master Ensemble', icon: '◆', permission: 'master_signal', highlight: true },
      { id: 'key-metrics', label: 'Key Metrics', icon: '◆', permission: 'key_metrics' },
      { id: 'event-dataset', label: 'Macro Event Dataset', icon: '◆', permission: 'master_signal', highlight: true },
      { id: 'anomalies', label: 'Anomalies', icon: '◆', permission: 'master_signal' },
      { id: 'regime', label: 'Regime Engine', icon: '◇', permission: 'regime_engine', highlight: true },
      { id: 'regime-playbook', label: 'Regime Playbook', icon: '◇', permission: 'regime_engine', highlight: true },
      { id: 'market-clock', label: 'Market Clock', icon: '◆', permission: 'master_signal' },
      { id: 'global-markets', label: 'Global Markets', icon: '◆', permission: 'master_signal' },
      { id: 'global-correlation', label: 'Global Correlations', icon: '◆', permission: 'master_signal' },
      { id: 'regional-macro', label: 'Global Macro', icon: '◈', permission: 'master_signal', highlight: true },
      { id: 'business-cycle', label: 'Global Business Cycle', icon: '◈', permission: 'master_signal', highlight: true },
      { id: 'activity-trackers', label: 'Weekly Activity Trackers', icon: '◈', permission: 'master_signal' },
      { id: 'global-liquidity', label: 'Central-Bank Balance Sheets', icon: '◈', permission: 'master_signal' },
      { id: 'fiscal', label: 'Government Debt & Deficits', icon: '◈', permission: 'master_signal' },
      { id: 'us-fiscal', label: 'US Federal Finances', icon: '◈', permission: 'master_signal' },
      { id: 'supply-uncertainty', label: 'Supply Chain & Policy Uncertainty', icon: '◈', permission: 'master_signal' },
      { id: 'job-postings', label: 'Job Postings (Indeed)', icon: '◈', permission: 'master_signal' },
      { id: 'house-prices', label: 'House Prices', icon: '◈', permission: 'master_signal' },
      { id: 'fx-valuation', label: 'Currency Valuation (REER)', icon: '◈', permission: 'master_signal' },
      { id: 'commodity-prices', label: 'Commodity Prices (World Bank)', icon: '◈', permission: 'master_signal' },
      { id: 'macro-releases', label: 'Release Ledger', icon: '◈', permission: 'master_signal' },
      { id: 'macro-monitor', label: 'Macro Monitoring', icon: '◈', permission: 'master_signal' },
      { id: 'macro-models', label: 'Models & Uncertainty', icon: '◈', permission: 'master_signal' },
      { id: 'macro-studio', label: 'Macro Studio', icon: '◈', permission: 'master_signal' },
      { id: 'macro-scenarios', label: 'Macro Scenarios', icon: '◈', permission: 'master_signal' },
    ],
  },
  {
    title: 'SIGNALS',
    items: [
      // Actionable consensus first, raw breakdowns below.
      { id: 'ensemble', label: 'Ensemble', icon: '◆', permission: 'ensemble', highlight: true },
      { id: 'signal-stack', label: 'Signal Stack', icon: '◆', permission: 'signal_stack' },
      { id: 'signal-scorecard', label: 'Signal Scorecard', icon: '◆', permission: 'signal_stack', highlight: true },
      { id: 'signal-story', label: 'Signal Storytelling', icon: '◆', permission: 'signal_stack' },
      { id: 'signals', label: 'Signal Interpretation', icon: '◆', permission: 'ml_signals' },
      { id: 'alt-data', label: 'Alt-Data Positioning', icon: '◈', permission: 'signal_stack', highlight: true },
      { id: 'stream-agreement', label: 'Stream Agreement', icon: '◆', permission: 'signal_stack' },
      { id: 'factor-validation', label: 'Factor OOS Validation', icon: '◆', permission: 'factor_decomp' },
      { id: 'model-agreement', label: 'Model Agreement', icon: '◆', permission: 'model_agreement' },
      { id: 'sector-allocation', label: 'Sector Allocation', icon: '◆', permission: 'sector_allocation' },
      { id: 'factor-rotation', label: 'Factor Rotation', icon: '◆', permission: 'factor_rotation' },
      { id: 'cot-positioning', label: 'COT Positioning', icon: '◆', permission: 'signal_stack' },
      { id: 'cta-trend', label: 'CTA Trends', icon: '◆', permission: 'cta_trends' },
      { id: 'news-sentiment', label: 'News Sentiment', icon: '◆', permission: 'news_sentiment' },
    ],
  },
  {
    title: 'RISK',
    items: [
      { id: 'fund-cockpit', label: 'Fund Cockpit', icon: '▣', permission: 'var_drawdown', highlight: true },
      { id: 'pnl-explain', label: "Today's P&L", icon: '±', permission: 'var_drawdown' },
      { id: 'catalysts', label: 'Catalyst Calendar', icon: '◷', permission: 'var_drawdown' },
      { id: 'pricing-exceptions', label: 'Pricing Exceptions', icon: '◷', permission: 'var_drawdown' },
      { id: 'liquidity-stress', label: 'Liquidity Stress Test', icon: '⇣', permission: 'var_drawdown' },
      { id: 'earnings-preview', label: 'Earnings Preview', icon: '◷', permission: 'trade_ideas' },
      { id: 'cycle-risk', label: 'Cycle & Systemic Risk', icon: '◆', permission: 'var_drawdown', highlight: true },
      { id: 'risk-indicators', label: 'Risk Indicators', icon: '◆', permission: 'risk_indicators', highlight: true },
      { id: 'risk-analytics', label: 'Risk Analytics', icon: '◆', permission: 'var_drawdown', highlight: true },
      { id: 'var-stress', label: 'VaR & Stress', icon: '◆', permission: 'var_drawdown', highlight: true },
      { id: 'what-if', label: 'What-if Scenarios', icon: '◆', permission: 'var_drawdown', highlight: true },
      { id: 'factor-exposure', label: 'Factor Exposure', icon: '◆', permission: 'factor_decomp', highlight: true },
      { id: 'factor-risk', label: 'Factor Risk Model', icon: '◇', permission: 'factor_decomp' },
      { id: 'horizon-tension', label: 'Horizon Tensions', icon: '◆', permission: 'horizon_tensions', highlight: true },
      { id: 'correlation', label: 'Correlation Regime', icon: '◆', permission: 'correlation' },
      { id: 'correlation-matrix', label: 'Correlation Matrix', icon: '◆', permission: 'correlation' },
      { id: 'debt-cycle', label: 'Debt Cycle', icon: '◆', permission: 'debt_cycle' },
      { id: 'factor-decomposition', label: 'Factor Decomposition', icon: '◆', permission: 'factor_decomp' },
      { id: 'risk-parity', label: 'Risk Parity', icon: '◆', permission: 'risk_parity' },
      { id: 'risk-parity-compare', label: 'Risk Parity Compare', icon: '◆', permission: 'risk_parity' },
      { id: 'advanced', label: 'Advanced Indicators', icon: '◆', permission: 'advanced_indicators' },
    ],
  },
  {
    title: 'FORECASTS',
    items: [
      { id: 'valuation', label: 'Valuation Filter', icon: '◆', permission: 'valuation' },
      { id: 'nowcast', label: 'GDP Nowcast', icon: '◆', permission: 'gdp_nowcast' },
      { id: 'yield-curve', label: 'Yield Curve', icon: '◆', permission: 'master_signal' },
      { id: 'liquidity', label: 'Liquidity Conditions', icon: '◆', permission: 'liquidity' },
      { id: 'sentiment', label: 'Sentiment', icon: '◆', permission: 'sentiment' },
      { id: 'expected-returns', label: 'Expected Returns', icon: '◆', permission: 'expected_returns', highlight: true },
      { id: 'gmo-forecasts', label: 'Long-Run Return Assumptions', icon: '◆', permission: 'gmo_7year' },
      { id: 'regime-transition', label: 'Transition Matrix', icon: '◆', permission: 'regime_transition' },
      { id: 'regime-outlook', label: 'Regime Outlook', icon: '◆', permission: 'regime_transition' },
      { id: 'quadrants', label: 'Four Quadrants', icon: '◆', permission: 'regime_transition' },
      { id: 'event-vol', label: 'Event Volatility', icon: '◆', permission: 'economic_calendar' },
    ],
  },
  {
    title: 'TRADING',
    items: [
      // The IA fix: execution/decision surfaces, split out of Portfolio.
      { id: 'portfolios', label: 'Portfolios', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'strategy-lab', label: 'Strategy Lab', icon: '⚗', permission: 'trade_ideas', highlight: true },
      { id: 'quant-lab', label: 'Quant Lab (build algos)', icon: '⚗', permission: 'trade_ideas', highlight: true },
      { id: 'stock-ideas', label: 'Stock Ideas', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'stock-timing', label: 'Stock Entry Signals', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'position-manager', label: 'Position Manager', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'stock-backtest', label: 'Entry Model Backtest', icon: '⚗', permission: 'trade_ideas' },
      { id: 'trade-ideas', label: 'Trade Ideas', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'trade-recommendations', label: 'Trade Recommendations', icon: '◆', permission: 'trade_recommendations', highlight: true },
      { id: 'compliance-calendar', label: 'Compliance Calendar', icon: '◷', permission: 'trade_ideas', highlight: true },
      { id: 'compliance-report', label: 'Annual Compliance Report', icon: '▦', permission: 'trade_ideas' },
      { id: 'fund-governance', label: 'Fund Governance (mandate, gates, controls)', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'restricted-list', label: 'Restricted List', icon: '⊘', permission: 'trade_ideas' },
      { id: 'personal-trading', label: 'Personal Trading', icon: '⊘', permission: 'trade_ideas' },
      { id: 'code-of-ethics', label: 'Code of Ethics', icon: '⊘', permission: 'trade_ideas' },
      { id: 'conflicts', label: 'Conflicts & Gifts', icon: '⇄', permission: 'trade_ideas' },
      { id: 'breaches', label: 'Breaches', icon: '⚑', permission: 'trade_ideas' },
      { id: 'complaints', label: 'Complaints', icon: '✉', permission: 'trade_ideas' },
      { id: 'expert-calls', label: 'Expert Calls', icon: '⊘', permission: 'trade_ideas' },
      { id: 'factsheet', label: 'LP Factsheet', icon: '▤', permission: 'trade_ideas' },
      { id: 'capital-accounts', label: 'Investor Capital Accounts', icon: '▤', permission: 'trade_ideas' },
      { id: 'trade-errors', label: 'Trade Errors', icon: '⚠', permission: 'trade_ideas' },
      { id: 'best-execution', label: 'Best Execution', icon: '⚖', permission: 'trade_ideas' },
      { id: 'regulatory-return', label: 'Regulatory Return', icon: '⎘', permission: 'trade_ideas' },
      { id: 'pitch-review', label: 'Pitch Review (PMC)', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'pitch-scorecard', label: 'Pitch Scorecard', icon: '◇', permission: 'trade_ideas' },
      { id: 'post-mortems', label: 'Post-Mortems', icon: '◇', permission: 'trade_ideas' },
      { id: 'trading-workstation', label: 'Trading Workstation (chart · ticket · orders)', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'pretrade-desk', label: 'Pre-Trade Desk', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'trade-lifecycle', label: 'Trade Lifecycle & TCA', icon: '◆', permission: 'trade_ideas', highlight: true },
      { id: 'trade-workflow', label: 'Trade Workflow', icon: '⚗', permission: 'trade_ideas', highlight: true },
      { id: 'scenario-analysis', label: 'Scenario Analysis', icon: '◆', permission: 'master_signal' },
      { id: 'momentum-veto', label: 'Momentum Veto', icon: '◆', permission: 'momentum_veto' },
    ],
  },
  {
    title: 'PORTFOLIO',
    items: [
      { id: 'portfolio-positions', label: 'Positions', icon: '▦', permission: 'portfolio_fit', highlight: true },
      { id: 'portfolio', label: 'Model Portfolio', icon: '◆', permission: 'portfolio_fit', highlight: true },
      { id: 'performance-attribution', label: 'Performance Attribution', icon: '◆', permission: 'performance_tracking', highlight: true },
      { id: 'equity-research', label: 'Equity Research', icon: '◆', permission: 'equity_research', highlight: true },
      { id: 'business-layer', label: 'Business Layer', icon: '◆', permission: 'business_layer' },
      { id: 'fx-monitor', label: 'FX Monitor', icon: '◆', permission: 'master_signal' },
      { id: 'commodities-dashboard', label: 'Commodities', icon: '◆', permission: 'master_signal' },
      { id: 'fixed-income-dashboard', label: 'Fixed Income', icon: '◆', permission: 'master_signal' },
      { id: 'international', label: 'Regional Equity Regimes', icon: '◆', permission: 'international_macro' },
      { id: 'reflexivity', label: 'Reflexivity', icon: '◆', permission: 'reflexivity' },
      { id: 'transmission', label: 'Transmission', icon: '◆', permission: 'transmission' },
    ],
  },
  {
    title: 'SYSTEM',
    items: [
      { id: 'investment-memo', label: 'Investment Memo', icon: '◆', permission: 'investment_memo' },
      { id: 'system-health', label: 'System Health', icon: '◆', permission: 'system_health' },
      { id: 'data-providers', label: 'Data Providers', icon: '◆', permission: 'system_health' },
      { id: 'system-audit', label: 'Audit & Compliance', icon: '◆', permission: 'system_health', highlight: true },
      { id: 'data-explorer', label: 'Data Explorer', icon: '◆', permission: 'system_health' },
    ],
  },
];

/** Workspace (group title) that contains a panel id, or null. */
export function groupOf(id: string): string | null {
  return navigation.find((s) => s.items.some((i) => i.id === id))?.title ?? null;
}

// ── Areas: the dashboard split into separate workspaces (top-bar switch: Macro · Trading · Quant · Markets · PE) ──
// Every panel above belongs to exactly one area; within an area the panels are grouped again for the sidebar
// and the workspace tabs. Markets and PE are their own pages (not dashboard panels).
export type AreaId = 'macro' | 'trading' | 'quant';

export const AREAS: { id: AreaId; label: string; desc: string; groups: { title: string; ids: string[] }[] }[] = [
  { id: 'macro', label: 'Macro', desc: 'The macro model, regimes, signals, forecasts and the cycle', groups: [
    // Overview → Releases → Economies → Models → Cross-asset implications → Scenarios. Ids are unchanged, so every
    // existing deep link, desk focus list and saved layout still resolves.
    { title: 'OVERVIEW', ids: ['macro-glance', 'macro-institutional-pulse', 'morning-brief', 'key-metrics', 'master-signal', 'anomalies', 'market-clock'] },
    { title: 'RELEASES', ids: ['economic-calendar', 'macro-releases', 'event-dataset', 'macro-monitor'] },
    { title: 'ECONOMIES', ids: ['regional-macro', 'business-cycle', 'global-markets', 'global-correlation', 'liquidity', 'global-liquidity', 'supply-uncertainty', 'job-postings', 'house-prices', 'fiscal', 'us-fiscal', 'debt-cycle'] },
    { title: 'MODELS', ids: ['macro-models', 'macro-model', 'regime', 'regime-playbook', 'regime-transition', 'regime-outlook', 'quadrants', 'nowcast', 'activity-trackers',
      'ensemble', 'signal-stack', 'signal-story', 'signals', 'alt-data', 'stream-agreement', 'valuation', 'expected-returns', 'gmo-forecasts', 'sentiment'] },
    { title: 'CROSS-ASSET', ids: ['yield-curve', 'international', 'fx-monitor', 'fx-valuation', 'commodities-dashboard', 'commodity-prices', 'fixed-income-dashboard', 'cycle-risk', 'risk-indicators',
      'correlation', 'correlation-matrix', 'advanced', 'reflexivity', 'transmission', 'sector-allocation', 'factor-rotation', 'cot-positioning',
      'cta-trend', 'news-sentiment', 'event-vol'] },
    { title: 'SCENARIOS', ids: ['macro-scenarios', 'macro-studio'] },
  ] },
  { id: 'trading', label: 'Trading', desc: 'Ideas, pre-trade checks, positions, risk and governance', groups: [
    { title: 'DECIDE', ids: ['trading-workstation', 'trade-ideas', 'trade-recommendations', 'stock-ideas', 'stock-timing', 'pretrade-desk', 'pitch-review', 'pitch-scorecard', 'post-mortems', 'earnings-preview',
      'trade-workflow', 'trade-lifecycle', 'scenario-analysis', 'momentum-veto'] },
    { title: 'PORTFOLIO', ids: ['portfolio-positions', 'portfolios', 'portfolio', 'position-manager', 'performance-attribution',
      'equity-research', 'business-layer'] },
    { title: 'RISK', ids: ['fund-cockpit', 'pnl-explain', 'catalysts', 'pricing-exceptions', 'liquidity-stress', 'risk-analytics', 'var-stress', 'what-if', 'factor-exposure', 'factor-risk', 'horizon-tension', 'risk-parity',
      'risk-parity-compare'] },
    { title: 'GOVERNANCE', ids: ['compliance-calendar', 'compliance-report', 'fund-governance', 'restricted-list', 'personal-trading', 'code-of-ethics', 'conflicts', 'breaches', 'complaints', 'expert-calls', 'factsheet', 'capital-accounts', 'trade-errors', 'best-execution', 'regulatory-return', 'system-audit', 'investment-memo'] },
  ] },
  { id: 'quant', label: 'Quant', desc: 'Build and backtest strategies, validate models, explore the data', groups: [
    { title: 'LAB', ids: ['quant-glance', 'quant-lab', 'strategy-lab', 'stock-backtest'] },
    { title: 'MODEL VALIDATION', ids: ['signal-scorecard', 'factor-validation', 'model-agreement', 'factor-decomposition'] },
    { title: 'DATA', ids: ['data-explorer', 'data-providers', 'system-health'] },
  ] },
];

const ITEM_BY_ID: Record<string, NavItem> = Object.fromEntries(navigation.flatMap((s) => s.items).map((i) => [i.id, i]));

/** An area's sidebar sections (the same NavItems, regrouped). */
export function navigationFor(area: AreaId): NavSection[] {
  const a = AREAS.find((x) => x.id === area) ?? AREAS[0];
  return a.groups.map((g) => ({ title: g.title, items: g.ids.map((id) => ITEM_BY_ID[id]).filter(Boolean) }));
}

/** The area a panel belongs to ('my-desk' and unknown ids → null: shown in every area / left alone). */
export function areaOf(id: string): AreaId | null {
  return AREAS.find((a) => a.groups.some((g) => g.ids.includes(id)))?.id ?? null;
}

/** Panel ids of an area (plus My Desk, shown at the top of every dashboard area). */
export function areaPanels(area: AreaId): Set<string> {
  const a = AREAS.find((x) => x.id === area) ?? AREAS[0];
  return new Set(['my-desk', ...a.groups.flatMap((g) => g.ids)]);
}
