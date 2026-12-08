// Dashboard Page — Main terminal dashboard with all sections
// Uses REAL data from macroStore (fetched from backend API)

import { DataHealthPanel } from '@/components/sections/macro/DataHealthPanel';
import { Suspense, memo, useCallback, useEffect, useRef, useState } from 'react';
import { useAuth } from '@/context/AuthContext.lib';
import { useDesk } from '@/hooks/useDesk';
import { applyFocus, getCollapsed, panelId, saveCollapsed, setDeskPanels, useWorkspace, workspacePanels } from '@/lib/focusMode';
import { WorkspaceHeader } from '@/components/layout/WorkspaceHeader';
import { navigationFor } from '@/lib/navigation';
import { panelLabel } from '@/lib/panels';
import { openPanel } from '@/lib/commands';
import { isDashboardMode } from '@/lib/hubMode';
import { WorkspaceBar } from '@/components/layout/WorkspaceBar';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { SectionSkeleton } from '@/components/ui/SectionSkeleton';
import { WhatIfSection } from '@/components/sections/risk/WhatIfSection';
import { PositionManagerSection } from '@/components/sections/equity/PositionManagerSection';
import { useMacroStore } from '@/store/macroStore';
import { type HelpAnchor, PanelHelpPopover } from '@/components/ui/PanelHelpPopover';
import { ResearchExpander } from '@/components/markets/ResearchExpander';
import { WhenNear } from '@/components/ui/WhenNear';
import { MacroSignalChart } from '@/components/sections/macro/MacroSignalChart';
import { MacroGlanceSection } from '@/components/sections/macro/MacroGlanceSection';
import { MacroInstitutionalPulseSection } from '@/components/sections/macro/MacroInstitutionalPulseSection';
import { QuantGlanceSection } from '@/components/sections/model/QuantGlanceSection';
import { useHubMode } from '@/lib/hubMode';
import { MacroDataBanner } from '@/components/sections/macro/workspace/MacroDataBanner';
import { MacroReleasesSection } from '@/components/sections/macro/workspace/MacroReleasesSection';
import { MacroMonitorSection } from '@/components/sections/macro/workspace/MacroMonitorSection';
import { MacroModelsSection } from '@/components/sections/macro/workspace/MacroModelsSection';
import { MacroScenariosSection } from '@/components/sections/macro/workspace/MacroScenariosSection';
import { AllWeatherPanel, DebtCyclesPanel, EnvironmentsPanel, HolyGrailPanel, WorldOrderPanel } from '@/components/markets/BridgewaterViews';
import {
  ActivityTrackersSection,
  AdvancedIndicatorsSection,
  AltDataSection,
  AnomaliesStripSection,
  BestExecutionSection,
  BreachesSection,
  BusinessCycleSection,
  BusinessLayerSection,
  COTPositioningSection,
  CTATrendSection,
  CapitalAccountsSection,
  CatalystCalendarSection,
  CodeOfEthicsSection,
  CommoditiesDashboardSection,
  ComplaintsSection,
  ComplianceCalendarSection,
  ComplianceReportSection,
  ConflictsSection,
  CorrelationMatrixSection,
  CorrelationRegimeSection,
  CycleRiskSection,
  DataExplorerSection,
  DataProvidersSection,
  DebtCycleSection,
  EarningsPreviewSection,
  EnsembleSection,
  EquityResearchSection,
  EventCalendarSection,
  EventDatasetSection,
  EventVolSection,
  ExpectedReturnsSection,
  ExpertCallsSection,
  FXMonitorSection,
  FactorDecompositionSection,
  FactorExposureSection,
  FactorRiskSection,
  FactorRotationSection,
  FactorValidationSection,
  FactsheetSection,
  FixedIncomeDashboardSection,
  FundCockpitSection,
  GMOForecastsSection,
  GlobalCorrelationSection,
  GlobalDatasetSection,
  GlobalMarketsSection,
  GovernanceSection,
  HorizonTensionSection,
  InternationalMacroSection,
  InvestmentMemoSection,
  KeyMetricsSection,
  LiquiditySection,
  LiquidityStressSection,
  MacroModelSection,
  MacroStudioSection,
  MarketClockSection,
  MasterSignalSection,
  ModelAgreementSection,
  ModelSleeveSection,
  MomentumVetoSection,
  MorningBriefSection,
  MyDeskSection,
  NewsSentimentSection,
  NowcastSection,
  PerformanceAttributionSection,
  PersonalTradingSection,
  PitchReviewSection,
  PitchScorecardSection,
  PnlExplainSection,
  PortfolioAnalyticsSection,
  PortfoliosSection,
  PositionsSection,
  PostMortemSection,
  PreTradeDeskSection,
  PricingExceptionsSection,
  QuadrantsSection,
  QuantLabSection,
  ReflexivitySection,
  RegimeOutlookSection,
  RegimePlaybookSection,
  RegimeSection,
  RegimeTransitionSection,
  RegionalMacroSection,
  RegulatoryReturnSection,
  RestrictedListSection,
  RiskAnalyticsSection,
  RiskIndicatorsSection,
  RiskParityCompareSection,
  RiskParitySection,
  ScenarioAnalysisSection,
  SectorAllocationSection,
  SentimentSection,
  SignalScorecardSection,
  SignalStackSection,
  SignalStorySection,
  SignalsSection,
  StockBacktestSection,
  StockIdeasSection,
  StockTimingSection,
  StrategyLabSection,
  StreamAgreementSection,
  SystemAuditSection,
  SystemHealthSection,
  TradeErrorsSection,
  TradeIdeasSection,
  TradeLifecycleSection,
  TradeRecommendationsSection,
  TradeWorkflowSection,
  TradingWorkstation,
  TransmissionSection,
  VaRStressSection,
  ValuationSection,
  YieldCurveSection,
} from '@/components/sections';
import { foldPanel } from '@/pages/DashboardPage.lib';

export function DashboardPage() {
  // Workspaces: show one navigation group (or the role's focus set) at a time, re-applied
  // as lazy panels mount. Panels fold to their header on a header click (remembered).
  const rootRef = useRef<HTMLDivElement>(null);
  const ws = useWorkspace();
  const hub = useHubMode();                          // Macro / Trading / Quant: which area's panels show
  const { user } = useAuth();
  const desk = useDesk(user?.username);
  const [collapsed, setCollapsed] = useState<Set<string>>(getCollapsed);
  const [visibleCount, setVisibleCount] = useState(0);
  // P3: subscribe to ONLY the fields this component reads, so the whole 50-section tree
  // doesn't re-render on every WebSocket price tick (was `useMacroStore((s) => s)`).
  const dataStatus = useMacroStore((s) => s.meta.dataStatus);
  const macroSignals = useMacroStore(s => hub === 'macro' ? s.fullDashboard?.signals : undefined);
  const wsError = useMacroStore((s) => s.wsError);
  const fetchDashboard = useMacroStore((s) => s.fetchDashboard);
  // Skeleton / error screens only before the first payload. A background refresh used to
  // swap all 50 panels for skeletons every minute, unmounting them (lost tab/input state,
  // scroll reset, every panel refetching).
  const hasData = useMacroStore((s) => s.fullDashboard !== null);
  const isLoading = dataStatus === 'loading' && !hasData;
  const isError = dataStatus === 'error' && !hasData;
  const refreshFailed = dataStatus === 'error' && hasData;


  useEffect(() => { setDeskPanels(desk?.focus.panels ?? []); }, [desk]);
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const allowed = workspacePanels(ws, desk?.focus.panels ?? []);
    const run = () => {
      applyFocus(root, allowed, hub === 'macro' && ws === 'all');
      let n = 0;
      root.querySelectorAll<HTMLElement>(':scope > .terminal-section').forEach((sec) => {
        if (!sec.hidden) n++;
        foldPanel(sec, collapsed.has(panelId(sec) ?? ''));
      });
      setVisibleCount(n);
    };
    run();
    let t: ReturnType<typeof setTimeout> | undefined;
    const obs = new MutationObserver(() => {
      if (t === undefined) t = setTimeout(() => { t = undefined; run(); }, 150);
    });
    obs.observe(root, { childList: true, subtree: true });
    return () => { obs.disconnect(); clearTimeout(t); };
  }, [ws, hub, desk, collapsed, hasData]);

  const [help, setHelp] = useState<HelpAnchor | null>(null);
  const closeHelp = useCallback(() => setHelp(null), []);

  const toggleFold = useCallback((e: { target: EventTarget }) => {
    const el = e.target as HTMLElement;
    const helpBtn = el.closest<HTMLElement>('[data-help-btn]');
    if (helpBtn) {
      const id = helpBtn.dataset.helpBtn!;
      const head = helpBtn.closest<HTMLElement>('[data-panel-head]');
      const title = head?.querySelector('.section-title, h2, h3')?.textContent?.trim() || id;
      const r = helpBtn.getBoundingClientRect();
      setHelp((cur) => (cur?.id === id ? null : { id, title: String(title), rect: { left: r.left, right: r.right, top: r.top, bottom: r.bottom } }));
      return;
    }
    const head = el.closest<HTMLElement>('[data-panel-head]');
    if(!head||!el.closest('[data-fold-toggle]')&&el.closest('button, a, input, select, textarea, label, [role="button"], [role="tab"]'))return;
    let sec: HTMLElement | null = head;
    while (sec && sec.parentElement !== rootRef.current) sec = sec.parentElement;
    const id = sec ? panelId(sec) : null;
    if (!id) return;
    setCollapsed((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      saveCollapsed(next);
      return next;
    });
  }, []);

  const collapseAll = useCallback((fold: boolean) => {
    const root = rootRef.current;
    if (!root) return;
    setCollapsed((prev) => {
      const next = new Set(prev);
      root.querySelectorAll<HTMLElement>(':scope > .terminal-section').forEach((sec) => {
        const id = panelId(sec);
        if (!id || sec.hidden || id === 'my-desk') return;
        fold ? next.add(id) : next.delete(id);
      });
      saveCollapsed(next);
      return next;
    });
  }, []);

  if (hub === 'macro' && isLoading) {
    return (
      <div className="space-y-4 p-4">
        <SectionSkeleton />
        <SectionSkeleton />
        <SectionSkeleton />
      </div>
    );
  }

  if (hub === 'macro' && isError) {
    return (
      <div className="flex items-center justify-center p-12">
        <div className="text-center space-y-2">
          <p className="text-text-primary font-mono text-sm">Data unavailable — service did not respond in time</p>
          <p className="text-text-tertiary font-mono text-xs">{wsError || 'Backend unreachable'}</p>
          <button
            onClick={() => fetchDashboard()}
            className="mt-4 px-4 py-2 text-xs font-mono border border-border text-text-secondary hover:text-text-primary hover:border-text-primary transition-colors"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="dashboard-workspace workspace-page" data-dashboard-area={hub}>
    <WorkspaceHeader area={isDashboardMode(hub)?hub:'macro'} context={ws==='all'?'All panels':ws==='focus'?'My focus':ws} visibleCount={visibleCount} items={navigationFor(isDashboardMode(hub)?hub:'macro').flatMap(g=>g.items.map(p=>({id:p.id,label:panelLabel(p.id,p.label),group:g.title})))} onPick={openPanel}/>
    {hub === 'macro' && <div className="mx-4 mb-3 overflow-hidden rounded-lg border border-border bg-surface-1">
      <MacroSignalChart signals={macroSignals}/>
    </div>}
    <WorkspaceBar onCollapseAll={collapseAll} visibleCount={visibleCount} />
    {help && <PanelHelpPopover anchor={help} onClose={closeHelp} />}
    <div ref={rootRef} onClick={toggleFold} className="dashboard-panels px-4 pb-4">
      {/* Connection, request and data freshness, shown separately; retained / server-stale data is called out. */}
      {hub === 'macro' ? <MacroDataBanner /> : refreshFailed && (
        <div className="mb-3 px-3 py-1.5 text-2xs font-mono border border-amber/40 text-amber bg-amber/5 flex items-center gap-2">
          Refresh failed — showing the last successful data. {wsError}
          <button onClick={() => fetchDashboard()} className="ml-auto underline hover:text-text-primary">Retry</button>
        </div>
      )}
      <DashboardPanels />
    </div>
    </div>
  );
}

/** Every dashboard panel, in page order. It takes no props, so a change of area, workspace or fold state (which only
 *  shows, hides or folds panels through the DOM) does not re-render ~90 panel components; each panel updates from
 *  its own data. */
const DashboardPanels = memo(function DashboardPanels() {
  return (
    <>
      {/* ── My Desk: role-tailored queue + key numbers ─────────────────────── */}
      <div id="my-desk" className="terminal-section">
        <ErrorBoundary sectionName="My Desk"><WhenNear label="My Desk">
          <MyDeskSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── At a glance: regime, recession, signal, nowcast, rates, vol — each opens its panel ── */}
      <div id="macro-glance" className="terminal-section">
        <ErrorBoundary sectionName="At a Glance"><MacroGlanceSection /></ErrorBoundary>
      </div>

      {/* ── Institutional Macro Pulse: OFR repo stress, CBOE vol/skew, G7 FX-hedged curves, promoted ML ── */}
      <div id="macro-institutional-pulse" className="terminal-section">
        <ErrorBoundary sectionName="Institutional Macro Pulse"><MacroInstitutionalPulseSection /></ErrorBoundary>
      </div>

      {/* ── Quant: what the research has established (scorecard verdicts, signal decay, forward record) ── */}
      <div id="quant-glance" className="terminal-section">
        <ErrorBoundary sectionName="Research at a Glance"><WhenNear label="Research at a Glance" minHeight={120}><QuantGlanceSection /></WhenNear></ErrorBoundary>
      </div>

      {/* ── Macro Model: the systematic model as one workflow ──────────────── */}
      <div className="terminal-section">
        <ErrorBoundary sectionName="Macro Model"><WhenNear label="Macro Model" ids={["macro-model"]}>
          <MacroModelSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Morning Brief ─────────────────────────────────────────────────── */}
      <div id="morning-brief" className="terminal-section">
        <ErrorBoundary sectionName="Morning Brief"><WhenNear label="Morning Brief">
          <MorningBriefSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Macro workspace: releases & revisions, monitoring, model cards & evidence, scenarios ── */}
      <div id="macro-releases" className="terminal-section">
        <ErrorBoundary sectionName="Release Ledger"><WhenNear label="Release Ledger">
          <MacroReleasesSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="macro-monitor" className="terminal-section">
        <ErrorBoundary sectionName="Macro Monitoring"><WhenNear label="Macro Monitoring">
          <MacroMonitorSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="macro-models" className="terminal-section">
        <ErrorBoundary sectionName="Models & Uncertainty"><WhenNear label="Models & Uncertainty">
          <MacroModelsSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="macro-scenarios" className="terminal-section">
        <ErrorBoundary sectionName="Macro Scenarios"><WhenNear label="Macro Scenarios">
          <MacroScenariosSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Overview ──────────────────────────────────────────────────────── */}
      <div id="master-signal" className="terminal-section">
        <ErrorBoundary sectionName="Master Signal"><WhenNear label="Master Signal">
          <MasterSignalSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="key-metrics" className="terminal-section">
        <ErrorBoundary sectionName="Macro Indicators"><WhenNear label="Macro Indicators">
          <KeyMetricsSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="event-dataset" className="terminal-section">
        <ErrorBoundary sectionName="Macro Event Dataset"><WhenNear label="Macro Event Dataset">
          <Suspense fallback={<SectionSkeleton />}>
            <EventDatasetSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Anomalies strip (pinned top of Overview) ──────────────────────── */}
      <div id="anomalies-wrap" className="terminal-section">
        <ErrorBoundary sectionName="Anomalies"><WhenNear label="Anomalies" ids={["anomalies"]}>
          <AnomaliesStripSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="regime" className="terminal-section">
        <ErrorBoundary sectionName="Regime"><WhenNear label="Regime">
          <RegimeSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="regime-playbook" className="terminal-section">
        <ErrorBoundary sectionName="Regime Allocation"><WhenNear label="Regime Allocation">
          <RegimePlaybookSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="market-clock" className="terminal-section">
        <ErrorBoundary sectionName="Market Hours"><WhenNear label="Market Hours">
          <MarketClockSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Global Equity Markets"><WhenNear label="Global Equity Markets" ids={["global-markets"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalMarketsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Global Correlations"><WhenNear label="Global Correlations" ids={["global-correlation"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalCorrelationSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Regional Macro"><WhenNear label="Regional Macro" ids={["regional-macro"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <RegionalMacroSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
        <ResearchExpander title="World power index: the changing world order" subtitle="Dalio, Principles for Dealing with the Changing World Order">
          <WorldOrderPanel />
        </ResearchExpander>
      </div>

      <div id="business-cycle" className="terminal-section">
        <ErrorBoundary sectionName="Global Business Cycle"><WhenNear label="Global Business Cycle">
          <Suspense fallback={<SectionSkeleton />}>
            <BusinessCycleSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="ensemble" className="terminal-section">
        <ErrorBoundary sectionName="Ensemble"><WhenNear label="Ensemble">
          <Suspense fallback={<SectionSkeleton />}>
            <EnsembleSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="signal-stack" className="terminal-section">
        <ErrorBoundary sectionName="Signal Breakdown"><WhenNear label="Signal Breakdown">
          <Suspense fallback={<SectionSkeleton />}>
            <SignalStackSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Signal Performance"><WhenNear label="Signal Performance" ids={["signal-scorecard"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <SignalScorecardSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="signal-story-wrap" className="terminal-section">
        <ErrorBoundary sectionName="Signal Attribution"><WhenNear label="Signal Attribution" ids={["signal-story"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <SignalStorySection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Signals ───────────────────────────────────────────────────────── */}
      <div id="signals" className="terminal-section">
        <ErrorBoundary sectionName="Signals"><WhenNear label="Signals">
          <Suspense fallback={<SectionSkeleton />}>
            <SignalsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Alternative Data"><WhenNear label="Alternative Data" ids={["alt-data"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <AltDataSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Signal Agreement"><WhenNear label="Signal Agreement" ids={["stream-agreement"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <StreamAgreementSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Factor OOS Validation"><WhenNear label="Factor OOS Validation" ids={["factor-validation"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <FactorValidationSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="model-agreement" className="terminal-section">
        <ErrorBoundary sectionName="Model Agreement"><WhenNear label="Model Agreement">
          <Suspense fallback={<SectionSkeleton />}>
            <ModelAgreementSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="sector-allocation" className="terminal-section">
        <ErrorBoundary sectionName="Sector Allocation"><WhenNear label="Sector Allocation">
          <Suspense fallback={<SectionSkeleton />}>
            <SectorAllocationSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="factor-rotation" className="terminal-section">
        <ErrorBoundary sectionName="Factor Performance"><WhenNear label="Factor Performance">
          <Suspense fallback={<SectionSkeleton />}>
            <FactorRotationSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="COT Positioning"><WhenNear label="COT Positioning" ids={["cot-positioning"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <COTPositioningSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="cta-trend" className="terminal-section">
        <ErrorBoundary sectionName="CTA Trend"><WhenNear label="CTA Trend">
          <Suspense fallback={<SectionSkeleton />}>
            <CTATrendSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="news-sentiment" className="terminal-section">
        <ErrorBoundary sectionName="News Sentiment"><WhenNear label="News Sentiment">
          <Suspense fallback={<SectionSkeleton />}>
            <NewsSentimentSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Risk ──────────────────────────────────────────────────────────── */}
      <div id="risk-indicators" className="terminal-section">
        <ErrorBoundary sectionName="Risk Indicators"><WhenNear label="Risk Indicators">
          <Suspense fallback={<SectionSkeleton />}>
            <RiskIndicatorsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Fund Overview"><WhenNear label="Fund Overview" ids={["fund-cockpit"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <FundCockpitSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Today's P&L Explained"><WhenNear label="Today's P&L Explained" ids={["pnl-explain"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PnlExplainSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Catalyst Calendar"><WhenNear label="Catalyst Calendar" ids={["catalysts"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <CatalystCalendarSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Pricing Exceptions"><WhenNear label="Pricing Exceptions" ids={["pricing-exceptions"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PricingExceptionsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Liquidity Stress Test"><WhenNear label="Liquidity Stress Test" ids={["liquidity-stress"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <LiquidityStressSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Earnings Preview"><WhenNear label="Earnings Preview" ids={["earnings-preview"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <EarningsPreviewSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Cycle & Systemic Risk"><WhenNear label="Cycle & Systemic Risk" ids={["cycle-risk"]}>
          <CycleRiskSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="risk-analytics" className="terminal-section">
        <ErrorBoundary sectionName="Risk Analytics"><WhenNear label="Risk Analytics">
          <Suspense fallback={<SectionSkeleton />}>
            <RiskAnalyticsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="VaR & Stress"><WhenNear label="VaR & Stress" ids={["var-stress"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <VaRStressSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="What-if Scenarios"><WhenNear label="What-if Scenarios" ids={["what-if"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <WhatIfSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Factor Exposure"><WhenNear label="Factor Exposure" ids={["factor-exposure"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <FactorExposureSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Factor Risk Model"><WhenNear label="Factor Risk Model" ids={["factor-risk"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <FactorRiskSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="horizon-tension" className="terminal-section">
        <ErrorBoundary sectionName="Horizon Tension"><WhenNear label="Horizon Tension">
          <Suspense fallback={<SectionSkeleton />}>
            <HorizonTensionSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="correlation" className="terminal-section">
        <ErrorBoundary sectionName="Stock–Bond Correlation"><WhenNear label="Stock–Bond Correlation">
          <Suspense fallback={<SectionSkeleton />}>
            <CorrelationRegimeSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="correlation-matrix-wrap" className="terminal-section">
        <ErrorBoundary sectionName="Correlation Matrix"><WhenNear label="Correlation Matrix" ids={["correlation-matrix"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <CorrelationMatrixSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
        <ResearchExpander title="The Holy Grail: how many independent bets is this really?" subtitle="Dalio, Principles">
          <HolyGrailPanel />
        </ResearchExpander>
      </div>

      <div id="debt-cycle" className="terminal-section">
        <ErrorBoundary sectionName="Debt Cycle"><WhenNear label="Debt Cycle">
          <Suspense fallback={<SectionSkeleton />}>
            <DebtCycleSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
        <ResearchExpander title="Global debt cycles (~40 economies, BIS) and the US MP1/MP2/MP3 stage" subtitle="Dalio, Big Debt Crises">
          <DebtCyclesPanel compact />
        </ResearchExpander>
      </div>

      <div id="factor-decomposition" className="terminal-section">
        <ErrorBoundary sectionName="Factor Decomposition"><WhenNear label="Factor Decomposition">
          <Suspense fallback={<SectionSkeleton />}>
            <FactorDecompositionSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="risk-parity" className="terminal-section">
        <ErrorBoundary sectionName="Risk Parity"><WhenNear label="Risk Parity">
          <Suspense fallback={<SectionSkeleton />}>
            <RiskParitySection />
          </Suspense>
        </WhenNear></ErrorBoundary>
        <ResearchExpander title="All Weather construction: equal risk to each growth/inflation environment, backtested" subtitle="also tradable in Portfolios → Macro Quant Trader">
          <AllWeatherPanel />
        </ResearchExpander>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Risk Parity Comparison"><WhenNear label="Risk Parity Comparison" ids={["risk-parity-compare"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <RiskParityCompareSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="advanced" className="terminal-section">
        <ErrorBoundary sectionName="Leading Indicators"><WhenNear label="Leading Indicators">
          <Suspense fallback={<SectionSkeleton />}>
            <AdvancedIndicatorsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Forecasts ─────────────────────────────────────────────────────── */}
      <div id="valuation" className="terminal-section">
        <ErrorBoundary sectionName="Valuation"><WhenNear label="Valuation">
          <Suspense fallback={<SectionSkeleton />}>
            <ValuationSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="nowcast" className="terminal-section">
        <ErrorBoundary sectionName="Nowcast"><WhenNear label="Nowcast">
          <Suspense fallback={<SectionSkeleton />}>
            <NowcastSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="activity-trackers" className="terminal-section">
        <ErrorBoundary sectionName="Weekly Activity Trackers"><WhenNear label="Weekly Activity Trackers">
          <Suspense fallback={<SectionSkeleton />}>
            <ActivityTrackersSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="global-liquidity" className="terminal-section">
        <ErrorBoundary sectionName="Central-Bank Balance Sheets"><WhenNear label="Central-Bank Balance Sheets">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="global-liquidity" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="supply-uncertainty" className="terminal-section">
        <ErrorBoundary sectionName="Supply Chain & Policy Uncertainty"><WhenNear label="Supply Chain & Policy Uncertainty">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="supply-uncertainty" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="job-postings" className="terminal-section">
        <ErrorBoundary sectionName="Job Postings (Indeed)"><WhenNear label="Job Postings (Indeed)">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="job-postings" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="house-prices" className="terminal-section">
        <ErrorBoundary sectionName="House Prices"><WhenNear label="House Prices">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="house-prices" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="fiscal" className="terminal-section">
        <ErrorBoundary sectionName="Government Debt & Deficits"><WhenNear label="Government Debt & Deficits">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="fiscal" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="us-fiscal" className="terminal-section">
        <ErrorBoundary sectionName="US Federal Finances"><WhenNear label="US Federal Finances">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="us-fiscal" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="fx-valuation" className="terminal-section">
        <ErrorBoundary sectionName="Currency Valuation (REER)"><WhenNear label="Currency Valuation (REER)">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="fx-valuation" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="commodity-prices" className="terminal-section">
        <ErrorBoundary sectionName="Commodity Prices (World Bank)"><WhenNear label="Commodity Prices (World Bank)">
          <Suspense fallback={<SectionSkeleton />}>
            <GlobalDatasetSection datasetId="commodity-prices" />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="yield-curve" className="terminal-section">
        <ErrorBoundary sectionName="Yield Curve"><WhenNear label="Yield Curve">
          <Suspense fallback={<SectionSkeleton />}>
            <YieldCurveSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="liquidity" className="terminal-section">
        <ErrorBoundary sectionName="Liquidity"><WhenNear label="Liquidity">
          <Suspense fallback={<SectionSkeleton />}>
            <LiquiditySection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="sentiment" className="terminal-section">
        <ErrorBoundary sectionName="Market Sentiment"><WhenNear label="Market Sentiment">
          <Suspense fallback={<SectionSkeleton />}>
            <SentimentSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="expected-returns" className="terminal-section">
        <ErrorBoundary sectionName="Expected Returns"><WhenNear label="Expected Returns">
          <Suspense fallback={<SectionSkeleton />}>
            <ExpectedReturnsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="gmo-forecasts" className="terminal-section">
        <ErrorBoundary sectionName="Long-Run Return Assumptions"><WhenNear label="Long-Run Return Assumptions">
          <Suspense fallback={<SectionSkeleton />}>
            <GMOForecastsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="regime-transition" className="terminal-section">
        <ErrorBoundary sectionName="Regime Transition"><WhenNear label="Regime Transition">
          <Suspense fallback={<SectionSkeleton />}>
            <RegimeTransitionSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="regime-outlook-wrap" className="terminal-section">
        <ErrorBoundary sectionName="Regime Outlook"><WhenNear label="Regime Outlook" ids={["regime-outlook"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <RegimeOutlookSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Four Quadrants"><WhenNear label="Four Quadrants" ids={["quadrants"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <QuadrantsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
        <ResearchExpander title="75 years of evidence: what each asset earns in each environment" subtitle="Bridgewater, The All Weather Story">
          <EnvironmentsPanel compact />
        </ResearchExpander>
      </div>

      <div id="event-vol-wrap" className="terminal-section">
        <ErrorBoundary sectionName="Event Volatility"><WhenNear label="Event Volatility" ids={["event-vol"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <EventVolSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      {/* ── Portfolios: my picks, auto (paper) book, optimiser ────────────── */}
      <div id="portfolios" className="terminal-section">
        <ErrorBoundary sectionName="Portfolios"><WhenNear label="Portfolios">
          <PortfoliosSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Strategy Lab: research models, combination, positions ─────────── */}
      <div id="strategy-lab" className="terminal-section">
        <ErrorBoundary sectionName="Strategy Lab"><WhenNear label="Strategy Lab">
          <StrategyLabSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Quant Lab: build / backtest / deploy your own quant algos ─────────── */}
      <div id="quant-lab" className="terminal-section">
        <ErrorBoundary sectionName="Quant Lab"><WhenNear label="Quant Lab">
          <QuantLabSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Stock ideas (system suggestions) ──────────────────────────────── */}
      <div id="stock-ideas" className="terminal-section">
        <ErrorBoundary sectionName="Stock Ideas"><WhenNear label="Stock Ideas">
          <StockIdeasSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Stock entry signals ───────────────────────────────────────────── */}
      <div id="stock-timing" className="terminal-section">
        <ErrorBoundary sectionName="Stock Entry Signals"><WhenNear label="Stock Entry Signals">
          <StockTimingSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Position Manager"><WhenNear label="Position Manager" ids={["position-manager"]}>
          <PositionManagerSection />
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Entry model backtest ──────────────────────────────────────────── */}
      <div id="stock-backtest" className="terminal-section">
        <ErrorBoundary sectionName="Entry Model Backtest"><WhenNear label="Entry Model Backtest">
          <StockBacktestSection />
        </WhenNear></ErrorBoundary>
      </div>


      <div id="trade-ideas" className="terminal-section">
        <ErrorBoundary sectionName="Trade Ideas"><WhenNear label="Trade Ideas">
          <Suspense fallback={<SectionSkeleton />}>
            <TradeIdeasSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="trade-recommendations" className="terminal-section">
        <ErrorBoundary sectionName="Allocation Recommendations"><WhenNear label="Allocation Recommendations">
          <Suspense fallback={<SectionSkeleton />}>
            <TradeRecommendationsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Restricted List"><WhenNear label="Restricted List" ids={["restricted-list"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <RestrictedListSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Personal Trading"><WhenNear label="Personal Trading" ids={["personal-trading"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PersonalTradingSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Code of Ethics"><WhenNear label="Code of Ethics" ids={["code-of-ethics"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <CodeOfEthicsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Conflicts & Gifts"><WhenNear label="Conflicts & Gifts" ids={["conflicts"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <ConflictsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Breaches"><WhenNear label="Breaches" ids={["breaches"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <BreachesSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Complaints"><WhenNear label="Complaints" ids={["complaints"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <ComplaintsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Expert Calls"><WhenNear label="Expert Calls" ids={["expert-calls"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <ExpertCallsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="LP Factsheet"><WhenNear label="LP Factsheet" ids={["factsheet"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <FactsheetSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Investor Capital Accounts"><WhenNear label="Investor Capital Accounts" ids={["capital-accounts"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <CapitalAccountsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Trade Errors"><WhenNear label="Trade Errors" ids={["trade-errors"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <TradeErrorsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Best Execution"><WhenNear label="Best Execution" ids={["best-execution"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <BestExecutionSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Regulatory Return"><WhenNear label="Regulatory Return" ids={["regulatory-return"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <RegulatoryReturnSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Compliance Calendar"><WhenNear label="Compliance Calendar" ids={["compliance-calendar"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <ComplianceCalendarSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div className="terminal-section">
        <ErrorBoundary sectionName="Annual Compliance Report"><WhenNear label="Annual Compliance Report" ids={["compliance-report"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <ComplianceReportSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
      <div id="fund-governance" className="terminal-section">
        <ErrorBoundary sectionName="Fund Governance"><WhenNear label="Fund Governance">
          <Suspense fallback={<SectionSkeleton />}>
            <GovernanceSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Pitch Review"><WhenNear label="Pitch Review" ids={["pitch-review"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PitchReviewSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Pitch Scorecard"><WhenNear label="Pitch Scorecard" ids={["pitch-scorecard"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PitchScorecardSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Post-Mortems"><WhenNear label="Post-Mortems" ids={["post-mortems"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PostMortemSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="trading-workstation" className="terminal-section">
        <ErrorBoundary sectionName="Trading Workstation"><WhenNear label="Trading Workstation">
          <Suspense fallback={<SectionSkeleton />}>
            <TradingWorkstation />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Pre-Trade Desk"><WhenNear label="Pre-Trade Desk" ids={["pretrade-desk"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PreTradeDeskSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="trade-lifecycle" className="terminal-section">
        <ErrorBoundary sectionName="Trade Lifecycle"><WhenNear label="Trade Lifecycle">
          <Suspense fallback={<SectionSkeleton />}>
            <TradeLifecycleSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Trade Workflow"><WhenNear label="Trade Workflow" ids={["trade-workflow"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <TradeWorkflowSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="scenario-analysis" className="terminal-section">
        <ErrorBoundary sectionName="Scenario Analysis"><WhenNear label="Scenario Analysis">
          <Suspense fallback={<SectionSkeleton />}>
            <ScenarioAnalysisSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="momentum-veto" className="terminal-section">
        <ErrorBoundary sectionName="Momentum Filter"><WhenNear label="Momentum Filter">
          <Suspense fallback={<SectionSkeleton />}>
            <MomentumVetoSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Positions"><WhenNear label="Positions" ids={["portfolio-positions"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <PositionsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Portfolio ─────────────────────────────────────────────────────── */}
      <div id="portfolio" className="terminal-section">
        <ErrorBoundary sectionName="Model Portfolio"><WhenNear label="Model Portfolio">
          <ModelSleeveSection />
        </WhenNear></ErrorBoundary>
      </div>

      <div id="performance-attribution" className="terminal-section">
        <ErrorBoundary sectionName="Performance Attribution"><WhenNear label="Performance Attribution">
          <Suspense fallback={<SectionSkeleton />}>
            <PerformanceAttributionSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
        <ErrorBoundary sectionName="Book analytics"><WhenNear label="Book analytics">
          <Suspense fallback={<SectionSkeleton />}>
            <PortfolioAnalyticsSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Equity Research ───────────────────────────────────────────────── */}
      <div id="equity-research" className="terminal-section">
        <ErrorBoundary sectionName="Equity Research"><WhenNear label="Equity Research">
          <Suspense fallback={<SectionSkeleton />}>
            <EquityResearchSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="business-layer" className="terminal-section">
        <ErrorBoundary sectionName="Strategy Summary"><WhenNear label="Strategy Summary">
          <Suspense fallback={<SectionSkeleton />}>
            <BusinessLayerSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Strategy ──────────────────────────────────────────────────────── */}
      <div id="fx-monitor" className="terminal-section">
        <ErrorBoundary sectionName="FX Monitor"><WhenNear label="FX Monitor">
          <Suspense fallback={<SectionSkeleton />}>
            <FXMonitorSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="commodities-dashboard" className="terminal-section">
        <ErrorBoundary sectionName="Commodities Dashboard"><WhenNear label="Commodities Dashboard">
          <Suspense fallback={<SectionSkeleton />}>
            <CommoditiesDashboardSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="fixed-income-dashboard" className="terminal-section">
        <ErrorBoundary sectionName="Fixed Income Dashboard"><WhenNear label="Fixed Income Dashboard">
          <Suspense fallback={<SectionSkeleton />}>
            <FixedIncomeDashboardSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="international" className="terminal-section">
        <ErrorBoundary sectionName="Regional Equity Regimes"><WhenNear label="Regional Equity Regimes">
          <Suspense fallback={<SectionSkeleton />}>
            <InternationalMacroSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="reflexivity" className="terminal-section">
        <ErrorBoundary sectionName="Reflexivity"><WhenNear label="Reflexivity">
          <Suspense fallback={<SectionSkeleton />}>
            <ReflexivitySection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="transmission" className="terminal-section">
        <ErrorBoundary sectionName="Transmission"><WhenNear label="Transmission">
          <Suspense fallback={<SectionSkeleton />}>
            <TransmissionSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="macro-studio" className="terminal-section">
        <ErrorBoundary sectionName="Macro Studio"><WhenNear label="Macro Studio">
          <Suspense fallback={<SectionSkeleton />}>
            <MacroStudioSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="economic-calendar" className="terminal-section">
        <ErrorBoundary sectionName="Event Calendar"><WhenNear label="Event Calendar">
          <Suspense fallback={<SectionSkeleton />}>
            <EventCalendarSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>


      <div id="investment-memo" className="terminal-section">
        <ErrorBoundary sectionName="Investment Memo"><WhenNear label="Investment Memo">
          <Suspense fallback={<SectionSkeleton />}>
            <InvestmentMemoSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── System ────────────────────────────────────────────────────────── */}
      <div id="system-health" className="terminal-section">
        <ErrorBoundary sectionName="System Health"><WhenNear label="System Health">
          <Suspense fallback={<SectionSkeleton />}>
            <SystemHealthSection />
            <div className="mt-3"><DataHealthPanel /></div>
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div id="data-providers-wrap" className="terminal-section">
        <ErrorBoundary sectionName="Data Providers"><WhenNear label="Data Providers" ids={["data-providers"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <DataProvidersSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      <div className="terminal-section">
        <ErrorBoundary sectionName="Audit & Compliance"><WhenNear label="Audit & Compliance" ids={["system-audit"]}>
          <Suspense fallback={<SectionSkeleton />}>
            <SystemAuditSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>

      {/* ── Developer Tools ───────────────────────────────────────────────── */}
      <div id="data-explorer" className="terminal-section">
        <ErrorBoundary sectionName="Data Explorer"><WhenNear label="Data Explorer">
          <Suspense fallback={<SectionSkeleton />}>
            <DataExplorerSection />
          </Suspense>
        </WhenNear></ErrorBoundary>
      </div>
    </>
  );
});
