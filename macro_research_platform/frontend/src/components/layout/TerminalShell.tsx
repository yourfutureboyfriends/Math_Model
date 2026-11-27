import { DeskOpinions } from '../ml/DeskOpinions';
// UPGRADE-6: Terminal Shell with Keyboard Shortcuts — Analyst Workflow
// Comprehensive keyboard navigation for power users

import { useCallback, useEffect, useRef, useState } from 'react';
import { Topbar } from './Topbar';
import { useTabNavigation } from '@/hooks/useTabNavigation';
import { useContentDensity } from '@/lib/contentDensity';
import { WorkspaceTools } from './WorkspaceTools';
import { getHubMode, isDashboardMode, useHubMode } from '@/lib/hubMode';
import { useNarrowViewport } from '@/hooks/useNarrowViewport';
import { Sidebar } from './Sidebar';
import { SidebarIdentity } from './SidebarIdentity';
import { DetailPanel } from './DetailPanel';
import { CommandPalette } from './CommandPalette';
import { AlertsPanel } from './AlertsPanel';
import { KeyboardShortcutsHelp } from './KeyboardShortcutsHelp';
import { ModelInfoPanel } from './ModelInfoPanel';
import { BottomDock } from './StatusBar';
import { useTapeVisible } from './StatusBar.lib';
import { DOCK_HEIGHT } from './StatusBar.lib';
import { LivePopups } from './LivePopups';
import { HoverCards } from './HoverCard';
import { BlackoutBanner } from '../EconomicCalendar';
import { cn } from '@/lib/utils';
import { hasPlaceholderFor, revealNear } from '../ui/WhenNear.lib';
import { revealPanel } from '@/lib/focusMode';
import { scrollToPanel } from '@/lib/scrollToPanel';
import { ErrorBoundary } from '../ErrorBoundary';
import type { DashboardData } from '@/types/dashboard';

interface TerminalShellProps {
  children: React.ReactNode;
  /** Replaces the Research navigation (the Markets mode has its own sidebar). */
  sidebar?: (collapsed: boolean) => React.ReactNode;
  latestDate?: string;
  dataStatus?: 'current' | 'acceptable' | 'stale' | 'unknown';
  mode?: string;
  currentRegime?: string;
  alertCount?: number;
  onRefresh?: () => void;
  loading?: boolean;
  /** The dashboard payload; the detail panel reads its ensemble model breakdown. */
  data?: Pick<DashboardData, 'ensembleSignal'> | null;
  activeSection?: string;
  onNavigate?: (sectionId: string) => void;
}

export function TerminalShell({
  children,
  sidebar,
  latestDate,
  dataStatus,
  mode,
  currentRegime,
  alertCount = 0,
  onRefresh,
  loading: _loading,
  data,
  activeSection: externalActiveSection,
  onNavigate: externalOnNavigate,
}: TerminalShellProps) {
  useTabNavigation();
  const workspace=useHubMode();
  const {density}=useContentDensity();
  const [internalActiveSection, setInternalActiveSection] = useState('master-signal');
  const [detailPanelOpen, setDetailPanelOpen] = useState(false);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [alertsPanelOpen, setAlertsPanelOpen] = useState(false);
  // FIXED (BUG 2): Ensure sidebar is never undefined/null - always boolean
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => { try { return localStorage.getItem('terminal.sidebarCollapsed') === '1'; } catch { return false; } });
  const [shortcutsHelpOpen, setShortcutsHelpOpen] = useState(false);
  const [modelInfoOpen, setModelInfoOpen] = useState(false);
  const keyTimeoutRef = useRef<NodeJS.Timeout>();
  // The bottom dock (ticker tape + status bar): page content and the sidebar stop above it.
  const [tapeOn] = useTapeVisible();
  const dockH = tapeOn ? DOCK_HEIGHT.withTape : DOCK_HEIGHT.withoutTape;
  useEffect(() => { document.documentElement.style.setProperty('--dock-h', `${dockH}px`); }, [dockH]);

  useEffect(() => { try { localStorage.setItem('terminal.sidebarCollapsed', sidebarCollapsed ? '1' : '0'); } catch { /* optional storage */ } }, [sidebarCollapsed]);
  // Phones: the sidebar is a drawer over the page (closed by default, a backdrop tap closes it) instead of a docked
  // column that squeezed every page into ~130 px. The remembered desktop setting is left untouched.
  const [drawerOpen, setDrawerOpen] = useState(false);
  const narrow = useNarrowViewport(useCallback(() => setDrawerOpen(false), []));   // media query AND resize
  const asideRef = useRef<HTMLElement>(null);
  const drawerOpener = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const close = () => setDrawerOpen(false);            // a Markets function picked in the drawer
    const navigationEvents = ['hashchange', 'popstate', 'hub-mode', 'pe-tab', 'ml-tab', 'ml-task'];
    navigationEvents.forEach(event => window.addEventListener(event, close));
    return () => navigationEvents.forEach(event => window.removeEventListener(event, close));
  }, []);
  // Drawer focus: opening moves focus into the navigation; closing (Escape, backdrop, navigation) returns it to the
  // control that opened it. Escape is handled here so it works even while focus is inside the drawer.
  useEffect(() => {
    if (!narrow || !drawerOpen) return;
    drawerOpener.current = document.activeElement as HTMLElement | null;
    const first = asideRef.current?.querySelector<HTMLElement>('a[href], button, input, select, [tabindex]:not([tabindex="-1"])');
    first?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); setDrawerOpen(false); } };
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('keydown', onKey, true);
      const back = drawerOpener.current;
      if (back && document.contains(back)) back.focus();
    };
  }, [narrow, drawerOpen]);
  const collapsed = narrow ? !drawerOpen : sidebarCollapsed;
  const toggleSidebar = useCallback(() => (narrow ? setDrawerOpen((v) => !v) : setSidebarCollapsed((v) => !v)), [narrow]);

  // Use external state if provided, otherwise internal
  const activeSection = externalActiveSection ?? internalActiveSection;
  // Stable setter (listeners registered once must not hold a stale one); a no-op while the
  // parent controls the active section.
  const controlled = externalActiveSection != null;
  const setActiveSection = useCallback((id: string) => {
    if (!controlled) setInternalActiveSection(id);
  }, [controlled]);

  // UPGRADE-6: Enhanced Keyboard Shortcuts — Analyst Workflow
  const handleKeyDown = useCallback(
    (e: KeyboardEvent) => {
      // Skip if user is typing in an input
      if (e.target instanceof HTMLElement && (e.target.matches('input, textarea, select') || e.target.isContentEditable)) {
        return;
      }

      const key = e.key.toLowerCase();

      // Cmd/Ctrl modifiers
      if (e.metaKey || e.ctrlKey) {
        switch (key) {
          case 'k':
            e.preventDefault();
            setCommandPaletteOpen((prev) => !prev);
            return;
          case 'r':
            e.preventDefault();
            onRefresh?.();
            return;
          case 'b':
            e.preventDefault();
            toggleSidebar();
            return;
          case 'd':
            e.preventDefault();
            setDetailPanelOpen((prev) => !prev);
            return;
          case 'e':
            e.preventDefault();
            // Export data
            window.dispatchEvent(new CustomEvent('export-data'));
            return;
          case 's':
            e.preventDefault();
            // Save snapshot
            window.dispatchEvent(new CustomEvent('save-snapshot'));
            return;
        }
      }

      // Escape to close panels
      if (e.key === 'Escape') {
        setCommandPaletteOpen(false);
        setAlertsPanelOpen(false);
        setShortcutsHelpOpen(false);
        setModelInfoOpen(false);
        return;
      }

      // ? for help
      if (key === '?') {
        e.preventDefault();
        setShortcutsHelpOpen(true);
        return;
      }

      if (!isDashboardMode(getHubMode())) return;

      // Single key navigation
      const sectionMap: Record<string, string> = {
        'm': 'morning-brief',      // M = Daily Brief
        'g': 'master-signal',      // G = Master Signal (existing)
        'k': 'key-metrics',        // K = Key Metrics
        'r': 'regime',             // R = Regime (existing)
        'p': 'regime-playbook',    // P = Playbook
        's': 'signals',            // S = ML Signals
        'e': 'ensemble',           // E = Ensemble
        't': 'trade-ideas',         // T = Trade Ideas
        'f': 'factor-rotation',    // F = Factor Rotation (existing)
        'c': 'cot-positioning',    // C = COT Positioning
        'v': 'risk-indicators',    // V = Risk (V for Volatility)
        'a': 'risk-analytics',     // A = Risk Analytics
        'd': 'debt-cycle',         // D = Debt Cycle
        'n': 'nowcast',            // N = Nowcast
        'l': 'liquidity',          // L = Liquidity
        'i': 'sentiment',          // I = Sentiment
        'y': 'gmo-forecasts',     // Y = long-run return assumptions
        'u': 'valuation',           // U = Valuation
        'x': 'expected-returns',  // X = Expected Returns
        'o': 'portfolio',          // O = Model Portfolio
        'z': 'system-health',      // Z = System Health (instead of H)
        'h': 'horizon-tension',    // H = Horizon Tension
        'w': 'news-sentiment',    // W = News
        'q': 'model-agreement',   // Q = Model Agreement
        'j': 'economic-calendar', // J = Calendar
      };

      if (sectionMap[key] && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        const sectionId = sectionMap[key];
        setActiveSection(sectionId);
        if (revealPanel(sectionId)) setTimeout(() => scrollToPanel(sectionId), 250);
        else scrollToPanel(sectionId);
        return;
      }

      // Number keys for quick access (1-9)
      if (/^[1-9]$/.test(e.key)) {
        e.preventDefault();
        const numSections = [
          'morning-brief',
          'master-signal',
          'regime',
          'signals',
          'risk-analytics',
          'trade-ideas',
          'nowcast',
          'expected-returns',
          'system-health',
        ];
        const index = parseInt(e.key) - 1;
        if (numSections[index]) {
          const sectionId = numSections[index];
          setActiveSection(sectionId);
          if (revealPanel(sectionId)) setTimeout(() => scrollToPanel(sectionId), 250);
          else scrollToPanel(sectionId);
        }
        return;
      }

      // Arrow keys for section navigation
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const sections = document.querySelectorAll('section[id]');
        const currentIndex = Array.from(sections).findIndex(
          (s) => s.id === activeSection
        );

        if (e.key === 'ArrowDown' && currentIndex < sections.length - 1) {
          e.preventDefault();
          const nextSection = sections[currentIndex + 1];
          setActiveSection(nextSection.id);
          nextSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
        } else if (e.key === 'ArrowUp' && currentIndex > 0) {
          e.preventDefault();
          const prevSection = sections[currentIndex - 1];
          setActiveSection(prevSection.id);
          prevSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
        return;
      }

      if (keyTimeoutRef.current) {
        clearTimeout(keyTimeoutRef.current);
      }
    },
    [activeSection, onRefresh, setActiveSection, toggleSidebar]   // toggleSidebar changes with `narrow`: drawer vs collapse
  );

  useEffect(() => {
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleKeyDown]);

  // Track scroll position to update active section
  // FIXED: Order matches App.tsx and Sidebar exactly
  useEffect(() => {
    const handleScroll = () => {
      const sections = [
        'master-signal',
        'key-metrics',
        'regime',
        'signals',
        'ensemble',
        'signal-stack',
        'sector-allocation',
        'factor-rotation',
        'cot-positioning',
        'risk-indicators',
        'risk-analytics',
        'debt-cycle',
        'advanced',
        'nowcast',
        'liquidity',
        'sentiment',
        'gmo-forecasts',
        'valuation',
        'expected-returns',
        'international',
        'reflexivity',
        'transmission',
        'regime-transition',
        'correlation',
        'factor-decomposition',
        'risk-parity',
        'momentum-veto',
        'horizon-tension',
        'model-agreement',
        'cta-trend',
        'news-sentiment',
        'lstm',
        'performance',
        'anomaly-detection',
        'portfolio',
        'equity-research',
        'trade-ideas',
        'portfolio-fit',
        'economic-calendar',
        'investment-memo',
        'business-layer',
        'system-health',
      ];

      const scrollPosition = window.scrollY + 200;

      for (const sectionId of sections) {
        const element = document.getElementById(sectionId);
        if (element) {
          const { offsetTop, offsetHeight } = element;
          if (scrollPosition >= offsetTop && scrollPosition < offsetTop + offsetHeight) {
            setActiveSection(sectionId);
            break;
          }
        }
      }
    };

    // When the parent controls the active section (App, with an IntersectionObserver) this handler would only
    // measure ~40 sections on every scroll event for nothing — a forced layout per frame.
    if (controlled) return;
    window.addEventListener('scroll', handleScroll, { passive: true });
    return () => window.removeEventListener('scroll', handleScroll);
  }, [setActiveSection, controlled]);

  const handleNavigate = (sectionId: string) => {
    setActiveSection(sectionId);
    setDrawerOpen(false);
    // A panel outside the current workspace is hidden: switch to its group first, then
    // scroll once the workspace has re-rendered.
    const switched = revealPanel(sectionId);
    const go = () => scrollToPanel(sectionId);
    if (!document.getElementById(sectionId)) {         // its panel hasn't mounted yet (panels mount as they come near)
      // Wake that panel only. The wider fallback is for an anchor that lives inside another panel's component (no
      // placeholder names it), and even then wakes only visible placeholders. It used to fire whenever the panel's code
      // took over 120 ms to arrive, mounting every panel on the page (240 requests from one click, measured).
      const named = hasPlaceholderFor(sectionId);
      revealNear(sectionId);
      if (!named) setTimeout(() => { if (!document.getElementById(sectionId)) revealNear('*'); }, 400);
      setTimeout(go, 350);
    } else if (switched) setTimeout(go, 250); else go();
    // Call external handler if provided
    externalOnNavigate?.(sectionId);
  };

  return (
    <div className="terminal-workspace min-h-screen bg-bg" data-workspace={workspace} data-content-density={density}>
      {/* Economic Calendar Blackout Banner */}
      <BlackoutBanner />

      {/* Topbar */}
      <Topbar
        latestDate={latestDate}
        dataStatus={dataStatus}
        mode={mode}
        alertCount={alertCount}
        onRefresh={onRefresh}
        onCommandPalette={() => setCommandPaletteOpen(true)}
        onAlertsPanel={() => setAlertsPanelOpen(true)}
        onModelInfo={() => setModelInfoOpen(true)}
        currentRegime={currentRegime}
      />

      {/* Sidebar */}
      <aside
        ref={asideRef}
        aria-label="Navigation"
        {...(narrow && drawerOpen ? { role: 'dialog', 'aria-modal': true } : {})}
        className={cn(
          'app-sidebar fixed left-0 top-16 z-40 flex flex-col transition-all duration-200 bg-surface-1 border-r border-border overflow-hidden',
          collapsed ? 'w-[48px] min-w-[48px]' : 'w-[224px] min-w-[224px]', narrow && !collapsed && 'shadow-2xl'
        )}
        style={{ bottom: dockH }}
      >
        <ErrorBoundary sectionName="Sidebar">
          {sidebar ? <div className="h-full flex flex-col"><SidebarIdentity collapsed={collapsed} currentRegime={currentRegime}/><div className="flex-1 min-h-0 overflow-hidden">{sidebar(collapsed)}</div></div> : (
            <Sidebar
              activeSection={activeSection}
              onNavigate={handleNavigate}
              currentRegime={currentRegime}
              collapsed={collapsed}
              onCollapse={toggleSidebar}
            />
          )}
        </ErrorBoundary>
      </aside>

      {narrow && drawerOpen && <button type="button" aria-label="Close the navigation" className="fixed inset-0 z-30 bg-black/45"
        style={{ top: 64, bottom: dockH }} onClick={() => setDrawerOpen(false)} />}

      {/* Main Content */}
      <main
        className={cn(
          'app-main pt-16 transition-all duration-200 min-h-screen',
          collapsed || narrow ? 'pl-[48px]' : 'pl-[224px]',
          detailPanelOpen ? 'lg:pr-72' : 'pr-0'
        )}
        style={{ paddingBottom: `calc(${dockH}px + var(--popup-stack-h, 0px))` }}
      >
        <a href="#terminal-content" onClick={e=>{e.preventDefault();document.getElementById('terminal-content')?.focus();document.getElementById('terminal-content')?.scrollIntoView();}} className="sr-only focus:not-sr-only focus:block focus:p-3">Skip to workspace content</a>
        <WorkspaceTools onCommand={() => setCommandPaletteOpen(true)} onHelp={() => setShortcutsHelpOpen(true)}
          onSidebar={toggleSidebar} refreshing={_loading} />
        <DeskOpinions />
        <div id="terminal-content" tabIndex={-1} className="min-h-[calc(100vh-64px)]">
          {children}
        </div>
      </main>

      {/* World ticker tape + status bar */}
      <BottomDock />

      {/* Live pop-ups: headlines, big moves, economic releases, regime changes */}
      <LivePopups />

      {/* Security hover cards: quote, sparkline, position and actions for any ticker under the pointer */}
      <HoverCards />

      {/* Detail Panel */}
      <DetailPanel
        isOpen={detailPanelOpen}
        onClose={() => setDetailPanelOpen(false)}
        activeSection={activeSection}
        data={data}
      />

      {/* Command Palette */}
      <CommandPalette
        isOpen={commandPaletteOpen}
        onClose={() => setCommandPaletteOpen(false)}
        onNavigate={handleNavigate}
        onExport={() => {}}
        onRefresh={onRefresh}
        onToggleFullscreen={() => {
          if (!document.fullscreenElement) {
            document.documentElement.requestFullscreen();
          } else {
            document.exitFullscreen();
          }
        }}
        onViewHealth={() => handleNavigate('system-health')}
        currentRegime={currentRegime}
      />

      {/* Alerts Panel */}
      <AlertsPanel
        isOpen={alertsPanelOpen}
        onClose={() => setAlertsPanelOpen(false)}
        onViewSection={handleNavigate}
      />

      {/* Model Info & Methodology */}
      <ModelInfoPanel
        isOpen={modelInfoOpen}
        onClose={() => setModelInfoOpen(false)}
      />

      {/* UPGRADE-6: Keyboard Shortcuts Help */}
      <KeyboardShortcutsHelp
        isOpen={shortcutsHelpOpen}
        onClose={() => setShortcutsHelpOpen(false)}
      />
    </div>
  );
}
