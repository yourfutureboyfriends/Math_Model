/**
 * Hub mode: the app is five separate areas, switched from the top bar —
 *   'macro'   : the macro model, regimes, signals, forecasts and the cycle   (dashboard panels)
 *   'trading' : ideas, pre-trade checks, positions, risk and governance       (dashboard panels)
 *   'quant'   : Quant Lab, Strategy Lab, backtests, model validation, data    (dashboard panels)
 *   'markets' : any instrument's workstation, movers, screener                (MarketsPage)
 *   'pe'      : private equity — LBO deal evaluation                          (PrivateEquityPage)
 *   'ml'      : machine learning — every forecast task, the networks, their visualizer (MlPage)
 * The address carries it (`?mode=…`; a `#mkt/...` link selects Markets); the last one is remembered per browser. The old single 'research' mode (macro +
 * trading + quant together) is read as 'macro'.
 */
import { useEffect, useState } from 'react';

export type HubMode = 'macro' | 'trading' | 'quant' | 'markets' | 'pe' | 'ml';
export type DashboardMode = 'macro' | 'trading' | 'quant';
const MODES: HubMode[] = ['macro', 'trading', 'quant', 'markets', 'pe', 'ml'];
const KEY = 'hub_mode';
const EVT = 'hub-mode';

export const HUB_MODES: { id: HubMode; label: string; title: string }[] = [
  { id: 'macro', label: 'Macro', title: 'The macro model, regimes, signals, forecasts and the cycle' },
  { id: 'trading', label: 'Trading', title: 'Ideas, pre-trade checks, positions, risk and governance' },
  { id: 'quant', label: 'Quant', title: 'Quant Lab, Strategy Lab, backtests, model validation and the data' },
  { id: 'markets', label: 'Markets', title: 'Any stock, ETF, index, FX, future or crypto — workstation, movers, screener' },
  { id: 'pe', label: 'PE', title: 'Private equity — companies, funds, real estate and buyouts' },
  { id: 'ml', label: 'ML', title: 'Machine learning — every forecast task, the neural networks, their visualizer and records' },
];

/** The three areas built from dashboard panels (they share the Research dashboard page). */
export const isDashboardMode = (m: HubMode): m is DashboardMode => m === 'macro' || m === 'trading' || m === 'quant';

function parse(v: string | null): HubMode | null {
  if (v === 'research') return 'macro';
  return MODES.includes(v as HubMode) ? (v as HubMode) : null;
}

export function getHubMode(): HubMode {
  try {
    const q = parse(new URLSearchParams(window.location.search).get('mode'));
    if (q) return q;
    if (window.location.hash.startsWith('#mkt')) return 'markets';
    return parse(localStorage.getItem(KEY)) ?? 'macro';
  } catch { return 'macro'; }
}

/** View parameters owned by one workspace (see lib/urlState.ts users). */
const VIEW_PARAMS: Record<string, HubMode> = { mltab: 'ml', task: 'ml', petab: 'pe' };

/** The workspace is part of the address (`?mode=`): links carry it, and switching adds a history entry so Back and
 *  Forward move between workspaces. A Markets `#mkt/...` hash is kept only in Markets. */
export function modeUrl(m: HubMode, loc: Pick<Location, 'pathname' | 'search' | 'hash'> = window.location): string {
  const query = new URLSearchParams(loc.search);
  query.set('mode', m);
  // each workspace carries only its own view parameters, so a shared link doesn't drag another workspace's tab along
  for (const [param, owner] of Object.entries(VIEW_PARAMS)) if (owner !== m) query.delete(param);
  const hash = m === 'markets' ? loc.hash : (loc.hash.startsWith('#mkt') ? '' : loc.hash);
  return `${loc.pathname}?${query}${hash}`;
}

export function setHubMode(m: HubMode, opts: { replace?: boolean } = {}) {
  try { localStorage.setItem(KEY, m); } catch { /* storage unavailable */ }
  const current = parse(new URLSearchParams(window.location.search).get('mode'));
  const url = modeUrl(m);
  if (url !== window.location.pathname + window.location.search + window.location.hash) {
    if (opts.replace || current === m || current === null) history.replaceState(history.state, '', url);
    else history.pushState(history.state, '', url);
  }
  window.dispatchEvent(new CustomEvent(EVT, { detail: m }));
  if (current !== m) window.scrollTo({ top: 0 });
}

export function useHubMode(): HubMode {
  const [m, setM] = useState<HubMode>(getHubMode);
  useEffect(() => {
    const h = (e: Event) => setM((e as CustomEvent).detail as HubMode);
    // A #mkt/... link (or Back into one) opens the Markets mode.
    // (the hash change already added a history entry, so the mode is recorded on it rather than pushed again)
    const onHash = () => { if (window.location.hash.startsWith('#mkt')) setHubMode('markets', { replace: true }); };
    // Back / Forward between workspaces: the address is the source of truth.
    const onPop = () => {
      const next = getHubMode();
      try { localStorage.setItem(KEY, next); } catch { /* storage unavailable */ }
      setM(next);
    };
    // Record the workspace in the address once, so the current page can be linked and reloaded as it is.
    if (!new URLSearchParams(window.location.search).get('mode')) history.replaceState(history.state, '', modeUrl(getHubMode()));
    window.addEventListener(EVT, h);
    window.addEventListener('hashchange', onHash);
    window.addEventListener('popstate', onPop);
    return () => { window.removeEventListener(EVT, h); window.removeEventListener('hashchange', onHash); window.removeEventListener('popstate', onPop); };
  }, []);
  return m;
}

/** Open an instrument in the Markets workstation from anywhere in the app. */
export function openInMarkets(symbol: string) {
  window.location.hash = `#mkt/ticker/${encodeURIComponent(symbol)}`;
  setHubMode('markets', { replace: true });
}
