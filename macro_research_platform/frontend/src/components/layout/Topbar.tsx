// Bloomberg Terminal Topbar — 64px total (40px main + 24px ticker)
// Row 1: Branding | Function keys | Session badges | Data status | Time | Tools
// Row 2: World quote board — one benchmark per region plus the global gauges, flashing on each tick

import { HUB_MODES, isDashboardMode, setHubMode, useHubMode } from '@/lib/hubMode';
import { DAY_END, DAY_START, type ThemeSetting, setThemeSetting, useTheme } from '@/lib/theme';
import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Download, FunctionSquare, LayoutGrid, Maximize, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { selectIsLoading, selectMeta, useMacroStore } from '@/store/macroStore';
import { SystemStatusBadge } from '@/components/SystemStatusBadge';
import { DataHealthIndicator } from '@/components/DataHealthIndicator';
import { DataIntegrityIndicator } from '@/components/DataIntegrityIndicator';
import { FundSwitcher } from './FundSwitcher';
import { GlobalCommand } from './GlobalCommand';
import { useTickFlash } from './TickerTape.lib';
import { sessionState } from '../markets/MarketClock.lib';
import { EXCHANGES } from '../markets/MarketClock.lib';
import { openChart } from '../ui/ChartModal.lib';
import { type PulseRow, SHORT, STRIP_SYMBOLS, fmtPulseChange, fmtPulsePrice, useMarketPulse } from '@/lib/marketPulse';
import {
  fmtChange,
  fmtFx,
  fmtPriceInt,
  fmtRate,
  fmtRegime,
  fmtVol,
} from '@/utils/format';
import { fixedDp } from '@/lib/format';

interface TickerItem {
  sym: string;
  val: string;
  chg?: string;
  colorClass?: string;
  /** Session the 1-day change belongs to (instruments close on different days, e.g. FX). */
  asOf?: string | null;
}

// Ticker label → keyMetrics.changeAsOf key.
const ASOF_KEY: Record<string, string> = {
  SPX: 'SPX', NDX: 'NDX', VIX: 'VIX', DXY: 'DXY', 'EUR/USD': 'EURUSD', GOLD: 'GLD', WTI: 'WTI',
};

interface TopbarProps {
  latestDate?: string;
  dataStatus?: 'current' | 'acceptable' | 'stale' | 'unknown';
  mode?: string;
  alertCount?: number;
  onRefresh?: () => void;
  onCommandPalette?: () => void;
  onAlertsPanel?: () => void;
  onModelInfo?: () => void;
  currentRegime?: string;
}

type SessionLight = 'open' | 'lunch' | 'closed';
// Regional session lights from the real exchange hours (components/markets/MarketClock): a region is open while any
// of its main exchanges is in session — in the order the trading day travels round the world.
const REGIONS: { label: string; title: string; codes: string[] }[] = [
  { label: 'APAC', title: 'Asia-Pacific — Sydney, Tokyo, Hong Kong, Shanghai, Mumbai', codes: ['ASX', 'TSE', 'HKEX', 'SSE', 'NSE'] },
  { label: 'EMEA', title: 'Europe, Middle East & Africa — London, Frankfurt, Paris, Riyadh, Johannesburg', codes: ['LSE', 'XETRA', 'EPA', 'TADAWUL', 'JSE'] },
  { label: 'AMER', title: 'Americas — New York, Toronto, São Paulo', codes: ['NYSE', 'TSX', 'B3'] },
];

function getSessionStatus(now = new Date()): { label: string; title: string; state: SessionLight; detail: string }[] {
  return REGIONS.map((r) => {
    const states = r.codes.map((c) => EXCHANGES.find((e) => e.code === c)).filter(Boolean)
      .map((e) => ({ e: e!, s: sessionState(e!, now) }));
    const open = states.filter((x) => x.s.state === 'open');
    const state: SessionLight = open.length ? 'open' : states.some((x) => x.s.state === 'lunch') ? 'lunch' : 'closed';
    const detail = states.map((x) => `${x.e.name} ${x.s.state === 'open' ? 'open' : x.s.state === 'lunch' ? 'lunch' : 'closed'} (${x.s.next})`).join(' · ');
    return { label: r.label, title: r.title, state, detail };
  });
}

/** One quote on the world board; flashes green / red when it ticks, click for the chart. */
function StripQuote({ r }: { r: PulseRow }) {
  const flash = useTickFlash(r.price);
  const c = fmtPulseChange(r);
  return (
    <button type="button" className={cn('ticker-item', flash)} onClick={() => openChart(r.symbol, r.name)}
      data-symbol={r.symbol} aria-label={`${r.name} (${r.symbol}) — open the chart`}>
      <span className="ticker-sym">{SHORT[r.symbol] ?? r.symbol}</span>
      <span className="ticker-val">{fmtPulsePrice(r)}</span>
      {c.text && <span className={cn('ticker-chg', c.dir > 0 ? 'text-green' : c.dir < 0 ? 'text-red' : 'text-text-tertiary')}>
        {c.dir > 0 ? '▲' : c.dir < 0 ? '▼' : ''}{c.text}</span>}
    </button>
  );
}

// Build ticker data from store
function buildTicker(
  prices: Record<string, number | null>,
  changes: Record<string, number | null>,
  isLoading: boolean
): TickerItem[] {
  if (isLoading) {
    return [
      { sym: 'SPX', val: '—' },
      { sym: 'NDX', val: '—' },
      { sym: 'VIX', val: '—' },
      { sym: '10Y', val: '—' },
      { sym: '2Y', val: '—' },
      { sym: 'DXY', val: '—' },
      { sym: 'EUR/USD', val: '—' },
      { sym: 'GOLD', val: '—' },
      { sym: 'WTI', val: '—' },
      { sym: 'FED', val: '—' },
    ];
  }

  const getChangeColor = (v: number | null): string | undefined => {
    if (v == null) return undefined;
    return v > 0 ? 'text-green' : v < 0 ? 'text-red' : undefined;
  };

  return [
    {
      sym: 'SPX',
      val: fmtPriceInt(prices.SPX),
      chg: changes.SPX != null ? fmtChange(changes.SPX) : undefined,
      colorClass: getChangeColor(changes.SPX),
    },
    {
      sym: 'NDX',
      val: fmtPriceInt(prices.NDX),
      chg: changes.NDX != null ? fmtChange(changes.NDX) : undefined,
      colorClass: getChangeColor(changes.NDX),
    },
    {
      sym: 'VIX',
      val: fmtVol(prices.VIX),
      chg: changes.VIX != null ? fmtChange(changes.VIX) : undefined,
      colorClass: getChangeColor(changes.VIX),
    },
    {
      sym: '10Y',
      val: fmtRate(prices.TENYR),
      // Yield change in basis points (a % change of a yield is not a meaningful quote).
      chg: changes.TENYR_BP != null ? `${changes.TENYR_BP > 0 ? '+' : ''}${fixedDp(changes.TENYR_BP, 1)}bp` : undefined,
      colorClass: getChangeColor(changes.TENYR_BP),
    },
    {
      sym: '2Y',
      val: fmtRate(prices.TWYR),
      chg: changes.TWYR != null ? fmtChange(changes.TWYR) : undefined,
      colorClass: getChangeColor(changes.TWYR),
    },
    {
      sym: 'DXY',
      val: fmtFx(prices.DXY, 2),
      chg: changes.DXY != null ? fmtChange(changes.DXY) : undefined,
      colorClass: getChangeColor(changes.DXY),
    },
    {
      sym: 'EUR/USD',
      val: fmtFx(prices.EURUSD),
      chg: changes.EURUSD != null ? fmtChange(changes.EURUSD) : undefined,
      colorClass: getChangeColor(changes.EURUSD),
    },
    {
      // COMEX gold futures (GC=F), not the GLD ETF (~1/11 the price).
      sym: 'GOLD',
      val: fmtPriceInt(prices.GLD),
      chg: changes.GLD != null ? fmtChange(changes.GLD) : undefined,
      colorClass: getChangeColor(changes.GLD),
    },
    {
      sym: 'WTI',
      val: fmtFx(prices.WTI, 2),
      chg: changes.WTI != null ? fmtChange(changes.WTI) : undefined,
      colorClass: getChangeColor(changes.WTI),
    },
    {
      sym: 'FED',
      val: fmtRate(prices.FED),
    },
  ];
}

const FN_KEYS = [
  { n: 'F1', label: 'OVERVIEW',  section: 'master-signal' },
  { n: 'F2', label: 'SIGNALS',   section: 'signals' },
  { n: 'F3', label: 'RISK',      section: 'risk-indicators' },
  { n: 'F4', label: 'FORECASTS', section: 'nowcast' },
  { n: 'F5', label: 'STRATEGY',  section: 'gmo-forecasts' },
  { n: 'F6', label: 'PORTFOLIO', section: 'portfolio' },
  { n: 'F7', label: 'SYSTEM',    section: 'system-health' },
];

function ThemeToggle() {
  const { setting, theme } = useTheme();
  const next: Record<ThemeSetting, ThemeSetting> = { auto: 'light', light: 'dark', dark: 'auto' };
  const label = setting === 'auto' ? `Auto (${theme})` : setting === 'light' ? 'Light' : 'Dark';
  return (
    <button onClick={() => setThemeSetting(next[setting])} aria-label={`Theme: ${label}. Click to change.`}
      title={`Theme: ${label}. Auto = light ${String(DAY_START).padStart(2, '0')}:00–${DAY_END}:00 your time, dark otherwise. Click to cycle Auto → Light → Dark.`}
      className="h-6 px-1.5 inline-flex items-center gap-1 rounded-md border border-border/70 text-[10.5px] text-text-tertiary hover:text-text-primary hover:bg-text-primary/5 shrink-0">
      <span aria-hidden="true">{theme === 'light' ? '☀' : '☾'}</span>
      <span className="hidden min-[1800px]:inline">{setting === 'auto' ? 'Auto' : setting}</span>
    </button>
  );
}

function ModeSwitch() {
  const mode = useHubMode();
  const list = useRef<HTMLDivElement>(null);
  // On a narrow screen the workspace strip scrolls sideways: keep the current workspace in view.
  useEffect(() => {
    const active = list.current?.querySelector<HTMLElement>('[aria-selected="true"]');
    try { active?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' }); } catch { /* old browsers */ }
  }, [mode]);
  // Option/Alt + Shift + 1–5 jumps between the five areas (Option + digit alone switches the Markets tabs). e.code,
  // because Option + digit types a symbol on a Mac keyboard.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.altKey || !e.shiftKey || e.metaKey || e.ctrlKey) return;
      const i = /^Digit([1-6])$/.exec(e.code);
      if (!i) return;
      e.preventDefault();
      setHubMode(HUB_MODES[Number(i[1]) - 1].id);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  return (
    <div ref={list} role="tablist" aria-label="Mode" className="seg ml-1">
      {HUB_MODES.map(({ id: m, label, title }, i) => (
        <button key={m} role="tab" aria-selected={mode === m} onClick={() => setHubMode(m)}
          title={`${title}  (⌥⇧${i + 1})`}
          className="seg-item">
          {label}
        </button>
      ))}
    </div>
  );
}

export function Topbar({
  latestDate: latestDateProp,
  dataStatus: dataStatusProp,
  mode = 'LIVE',
  alertCount = 0,
  onRefresh,
  onCommandPalette,
  onAlertsPanel,
  onModelInfo,
  currentRegime: currentRegimeProp,
}: TopbarProps) {
  const [downloading, setDownloading] = useState(false);
  const [isCompact, setIsCompact] = useState(false);
  const [currentTime, setCurrentTime] = useState(new Date());
  const [sessions, setSessions] = useState(() => getSessionStatus());
  const hub = useHubMode();
  const pulse = useMarketPulse();
  const board = STRIP_SYMBOLS.map((sym) => pulse.rows[sym]).filter((r): r is PulseRow => !!r && r.price != null);

  // Use macro store
  const prices = useMacroStore((state) => state.prices);
  const changes = useMacroStore((state) => state.changes);
  const changeAsOfRaw = useMacroStore((state) => (state.fullDashboard as any)?.keyMetrics?.changeAsOf as Record<string, string | null> | undefined);
  const changeAsOf = useMemo(() => changeAsOfRaw ?? {}, [changeAsOfRaw]);
  const regime = useMacroStore((state) => state.regime);
  const meta = useMacroStore(selectMeta);

  // Prioritize store values over props (mark as used)
  const _latestDate = meta.latestDate || latestDateProp;
  const _dataStatus = meta.dataStatus === 'live' ? 'current' : meta.dataStatus === 'stale' ? 'stale' : dataStatusProp;
  const _currentRegime = regime.current || currentRegimeProp;
  void _latestDate; void _dataStatus; void _currentRegime; // suppress unused warnings
  const isLoading = useMacroStore(selectIsLoading);

  useEffect(() => {
    const timer = setInterval(() => {
      setCurrentTime(new Date());
      setSessions(getSessionStatus());
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  // Restore density preference
  useEffect(() => {
    const density = new URL(window.location.href).searchParams.get('density');
    if (density === 'compact') {
      setIsCompact(true);
      document.documentElement.setAttribute('data-density', 'compact');
    }
  }, []);

  const toggleCompact = () => {
    const next = !isCompact;
    setIsCompact(next);
    document.documentElement.setAttribute('data-density', next ? 'compact' : 'comfortable');
    const url = new URL(window.location.href);
    next ? url.searchParams.set('density', 'compact') : url.searchParams.delete('density');
    window.history.replaceState({}, '', url);
  };

  const handleExportPDF = async () => {
    try {
      setDownloading(true);
      const res = await fetch('/api/report/generate?type=full');
      if (!res.ok) throw new Error('Failed');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = Object.assign(document.createElement('a'), {
        href: url,
        download: `macro_report_${new Date().toISOString().split('T')[0]}.pdf`,
      });
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } catch {
      alert('Failed to generate PDF report');
    } finally {
      setDownloading(false);
    }
  };

  const navigateTo = (section: string) => {
    document.getElementById(section)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const statusDot =
    meta.dataStatus === 'live'    ? 'bg-green'     :
    meta.dataStatus === 'loading' ? 'bg-amber'     :
    meta.dataStatus === 'stale' || meta.dataStatus === 'error' ? 'bg-red' : 'bg-text-tertiary';

  const statusLabel =
    meta.dataStatus === 'live'    ? 'LIVE'     :
    meta.dataStatus === 'loading' ? 'LOADING'  :
    meta.dataStatus === 'stale'   ? 'STALE'    :
    meta.dataStatus === 'error'   ? 'ERROR'    : 'UNK';

  const timeStr = currentTime.toISOString().split('T')[1].split('.')[0];
  const dateStr = currentTime.toISOString().split('T')[0];

  const ticker = useMemo(
    () => buildTicker(prices as unknown as Record<string, number | null>, changes, isLoading)
      .map((t) => ({ ...t, asOf: ASOF_KEY[t.sym] ? changeAsOf[ASOF_KEY[t.sym]] ?? null : null })),
    [prices, changes, isLoading, changeAsOf]
  );

  return (
    <header className="app-header fixed top-0 left-0 right-0 z-50 bg-surface-2 border-b border-border"
            style={{ height: 'var(--topbar-height)' }}>

      {/* ── ROW 1: Main bar (40px) ─────────────────────────────────────────────── */}
      <div className="topbar-main-row">

        {/* Branding + hub mode switch */}
        <div className="topbar-hubs flex items-center gap-2 mr-2 shrink-0 max-md:shrink max-md:min-w-0">
          <span className="font-mono text-bloomberg font-bold tracking-tight" style={{ fontSize: 13 }}>▸</span>
          <span className="hidden min-[1800px]:inline font-mono text-text-primary font-bold tracking-tight" style={{ fontSize: 12, letterSpacing: '0.06em' }}>
            TERMINAL
          </span>
          <ModeSwitch />
          <ThemeToggle />
        </div>

        {/* <GO> command line (Markets mode has its own on the page) */}
        {isDashboardMode(hub) && <GlobalCommand />}

        <div className="topbar-divider" />

        {/* Bloomberg function keys */}
        <div className="hidden min-[2700px]:flex items-center gap-1">
          {FN_KEYS.map((k) => (
            <button key={k.n} className="fn-key" onClick={() => navigateTo(k.section)}>
              <span className="fn-key-num">{k.n}</span>
              <span>{k.label}</span>
            </button>
          ))}
        </div>

        <div className="hidden min-[2700px]:block topbar-divider" />

        {/* Regional sessions (follow the sun) */}
        <div className="hidden min-[1800px]:flex items-center gap-1.5 shrink-0">
          {sessions.map((r) => (
            <span key={r.label} className={cn('session-badge', r.state)} title={`${r.title}\n${r.detail}`}>
              <span className={cn('w-1.5 h-1.5 rounded-full shrink-0',
                r.state === 'open' ? 'bg-green live-dot' : r.state === 'lunch' ? 'bg-amber' : 'bg-text-tertiary')} />
              {r.label} {r.state === 'open' ? 'OPEN' : r.state === 'lunch' ? 'LUNCH' : 'CLOSED'}
            </span>
          ))}
        </div>

        <div className="hidden min-[1800px]:block topbar-divider" />

        {/* Data status */}
        <div className="hidden sm:flex items-center gap-1.5 shrink-0">
          <span className={cn('w-1.5 h-1.5 rounded-full live-dot', statusDot)} />
          <span className="font-mono text-text-secondary" style={{ fontSize: 10, letterSpacing: '0.06em' }}>
            {statusLabel}
          </span>
          {meta.latestDate && (
            <span className="hidden xl:inline font-mono text-text-tertiary" style={{ fontSize: 10 }}>
              {meta.latestDate}
            </span>
          )}
        </div>

        <div className="hidden min-[2000px]:block topbar-divider" />

        {/* Clock (the status bar keeps world clocks on smaller screens) */}
        <div className="hidden min-[2000px]:flex items-center gap-2 px-2 border border-border bg-surface-1 shrink-0"
             style={{ height: 22 }}>
          <span className="w-1 h-1 rounded-full bg-bloomberg animate-pulse shrink-0" />
          <span className="font-mono text-text-secondary" style={{ fontSize: 10 }}>
            {dateStr}
          </span>
          <span className="font-mono text-text-primary font-semibold" style={{ fontSize: 10 }}>
            {timeStr} UTC
          </span>
        </div>

        {/* Mode badge */}
        <div className="ml-auto flex items-center gap-1.5 shrink-0 pl-2 max-md:shrink max-md:min-w-0">
          <FundSwitcher />
          <span className="hidden md:contents"><DataIntegrityIndicator /><DataHealthIndicator /></span>
          <span className="hidden min-[1800px]:inline font-mono text-bloomberg bg-bloomberg-muted border border-bloomberg-border px-2 py-0.5"
                style={{ fontSize: 10, letterSpacing: '0.08em' }}>
            {mode}
          </span>
        </div>

        {/* Alerts */}
        {alertCount > 0 && (
          <button
            onClick={onAlertsPanel}
            className="flex items-center gap-1 px-2 border border-amber/30 bg-amber-dim text-amber hover:bg-amber/20 transition-colors shrink-0"
            style={{ height: 22, fontSize: 10 }}
          >
            <AlertTriangle className="w-3 h-3" />
            <span className="font-mono">{alertCount}</span>
          </button>
        )}

        {/* Tool buttons */}
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={onRefresh}
            disabled={isLoading}
            className="icon-btn"
            style={{ width: 26, height: 26 }}
            title="Refresh data"
          >
            <RefreshCw className={cn('w-3.5 h-3.5', isLoading && 'animate-spin')} />
          </button>

          <button
            onClick={handleExportPDF}
            disabled={downloading}
            className="icon-btn hidden xl:inline-flex"
            style={{ width: 26, height: 26 }}
            title="Export PDF"
          >
            <Download className={cn('w-3.5 h-3.5', downloading && 'animate-pulse')} />
          </button>

          <button
            onClick={onModelInfo}
            className="icon-btn hidden xl:inline-flex"
            style={{ width: 26, height: 26 }}
            title="Model Info & Methodology"
          >
            <FunctionSquare className="w-3.5 h-3.5" />
          </button>

          <button
            onClick={onCommandPalette}
            className="flex items-center gap-1 border border-border text-text-secondary hover:border-bloomberg-border hover:text-bloomberg transition-colors px-2"
            style={{ height: 26, fontSize: 10 }}
            title="Command palette (⌘K)"
          >
            <span className="font-mono">⌘K</span>
          </button>

          <button
            onClick={toggleCompact}
            className={cn(
              'flex items-center gap-1 px-2 border font-mono transition-colors hidden lg:flex',
              isCompact
                ? 'border-bloomberg-border bg-bloomberg-muted text-bloomberg'
                : 'border-border text-text-secondary hover:border-bloomberg-border hover:text-bloomberg'
            )}
            style={{ height: 26, fontSize: 10 }}
            title={isCompact ? 'Comfortable mode' : 'Compact mode'}
          >
            <LayoutGrid className="w-3 h-3" />
            <span className="hidden min-[1800px]:inline">{isCompact ? 'COMPACT' : 'COZY'}</span>
          </button>

          <button
            className="icon-btn"
            style={{ width: 26, height: 26 }}
            title="Fullscreen"
            onClick={() => {
              if (!document.fullscreenElement) document.documentElement.requestFullscreen();
              else document.exitFullscreen();
            }}
          >
            <Maximize className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* ── ROW 2: Market ticker strip (24px) ─────────────────────────────────── */}
      <div className="ticker-strip">
        {board.length > 0 ? board.map((r) => <StripQuote key={r.symbol} r={r} />) : ticker.map((item) => (
          <div key={item.sym} className="ticker-item"
            title={item.asOf ? `1-day change for the ${item.asOf} session` : undefined}>
            <span className="ticker-sym">{item.sym}</span>
            <span className="ticker-val">{item.val}</span>
            {item.chg && (
              <span className={cn('ticker-chg', item.colorClass)}>{item.chg}</span>
            )}
            {/* Flag a change from an earlier session than the S&P's, so moves aren't compared across days. */}
            {item.chg && item.asOf && changeAsOf.SPX && item.asOf < changeAsOf.SPX && (
              <span className="text-text-tertiary" style={{ fontSize: 9 }}>({item.asOf.slice(5)})</span>
            )}
          </div>
        ))}

        {/* Regime label at far right of ticker */}
        <div className="ml-auto flex items-center px-3 shrink-0 border-l border-border-subtle h-full gap-2">
          <span className="font-mono text-text-tertiary" style={{ fontSize: 10, letterSpacing: '0.06em' }}>REGIME</span>
          <span className="font-mono text-bloomberg font-bold" style={{ fontSize: 10, letterSpacing: '0.06em' }}>
            {regime.current ? fmtRegime(regime.current).toUpperCase() : '—'}
          </span>
        </div>

        {/* Phase 5: System Status Badge */}
        <div className="flex items-center px-2 shrink-0 border-l border-border-subtle h-full">
          <SystemStatusBadge compact />
        </div>
      </div>
    </header>
  );
}
