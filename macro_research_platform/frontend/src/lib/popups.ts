// Live pop-up notifications (your own alerts, breaking headlines, big market moves, economic releases, regime
// changes): a tiny store
// shared by the toast stack (components/layout/LivePopups) and the status-bar button that opens the history and
// the settings. Settings are remembered per browser; "seen" keys per session, so a reload doesn't replay them.
import { useSyncExternalStore } from 'react';

export type PopupKind = 'alert' | 'news' | 'move' | 'eco' | 'regime';
export type Popup = {
  id: string; kind: PopupKind; title: string; body?: string; tone?: 'up' | 'down' | 'neutral';
  at: number; href?: string; action?: { label: string; run: () => void };
  /** Stays on screen until dismissed (your own alerts). */
  sticky?: boolean;
  /** Called when the user dismisses or opens it (e.g. mark the alert seen on the server). */
  onAck?: () => void;
};
export const KIND_LABEL: Record<PopupKind, string> = { alert: 'Your alerts', news: 'Headlines', move: 'Market moves', eco: 'Economic releases', regime: 'Regime changes' };

type State = { toasts: Popup[]; history: Popup[]; unread: number; enabled: boolean; kinds: Record<PopupKind, boolean>; panel: boolean };
const SETTINGS = 'ui_popups_v1';
const MAX_TOASTS = 3;          // on screen at once: more than this covered the page being read
const MAX_PASSING = 2;         // of which headlines, moves and releases (they stay in the Alerts history)

/** Newest first: the user's own (sticky) alerts are never pushed out by passing news; at most two of the rest. */
function capToasts(list: Popup[]): Popup[] {
  const sticky = list.filter((t) => t.sticky);
  const passing = list.filter((t) => !t.sticky).slice(0, Math.max(0, Math.min(MAX_PASSING, MAX_TOASTS - sticky.length)));
  const keep = new Set([...sticky.slice(0, MAX_TOASTS), ...passing]);
  return list.filter((t) => keep.has(t));
}
const MAX_HISTORY = 40;

function loadSettings(): Pick<State, 'enabled' | 'kinds'> {
  const def = { enabled: true, kinds: { alert: true, news: true, move: true, eco: true, regime: true } };
  try {
    const s = JSON.parse(localStorage.getItem(SETTINGS) ?? 'null');
    return s ? { enabled: s.enabled !== false, kinds: { ...def.kinds, ...(s.kinds || {}) } } : def;
  } catch { return def; }
}

let state: State = { toasts: [], history: [], unread: 0, panel: false, ...loadSettings() };
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
const set = (patch: Partial<State>) => { state = { ...state, ...patch }; emit(); };
const save = () => { try { localStorage.setItem(SETTINGS, JSON.stringify({ enabled: state.enabled, kinds: state.kinds })); } catch { /* storage unavailable */ } };

/** The current state, outside React (tests, non-component code). */
export const popupState = (): State => state;

export function usePopups(): State {
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => state, () => state);
}

/** Show a pop-up (kept in the history even when pop-ups are muted or the kind is switched off). */
export function pushPopup(p: Omit<Popup, 'at'>): void {
  if (state.history.some((h) => h.id === p.id)) return;
  const item: Popup = { ...p, at: Date.now() };
  const show = state.enabled && state.kinds[p.kind];
  set({
    history: [item, ...state.history].slice(0, MAX_HISTORY),
    unread: state.panel ? state.unread : state.unread + 1,
    toasts: show ? capToasts([item, ...state.toasts]) : state.toasts,
  });
}

export const dismissPopup = (id: string) => set({ toasts: state.toasts.filter((t) => t.id !== id) });
/** Take every on-screen pop-up whose id starts with `prefix` off the screen (they stay in the history). */
export const dismissPopupsWithPrefix = (prefix: string) => set({ toasts: state.toasts.filter((t) => !t.id.startsWith(prefix)) });
export const setPopupsEnabled = (on: boolean) => { set({ enabled: on, toasts: on ? state.toasts : [] }); save(); };
export const setKindEnabled = (k: PopupKind, on: boolean) => { set({ kinds: { ...state.kinds, [k]: on } }); save(); };
export const togglePanel = (open?: boolean) => set({ panel: open ?? !state.panel, unread: 0 });

/** Session-scoped "already notified" keys, so a reload or a re-poll doesn't repeat a pop-up. */
const SEEN = 'popup_seen_v1';
let seen: Set<string> = (() => { try { return new Set(JSON.parse(sessionStorage.getItem(SEEN) ?? '[]')); } catch { return new Set(); } })();
export function seenBefore(key: string): boolean {
  if (seen.has(key)) return true;
  seen.add(key);
  if (seen.size > 600) seen = new Set([...seen].slice(-400));
  try { sessionStorage.setItem(SEEN, JSON.stringify([...seen])); } catch { /* storage unavailable */ }
  return false;
}
