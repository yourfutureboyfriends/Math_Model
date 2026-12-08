/** A readable message from a FastAPI error body (string detail, or a list of validation errors). */

import { SourceMeta, sourceMeta } from '@/components/markets/dataEvidence';

import { sharedJSON } from '@/lib/sharedJSON';
import { errorMessage, isAbort } from '@/lib/errors';
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { fixedDp } from '@/lib/format';

export function apiError(j: unknown, status: number): string {
  const d = (j as { detail?: unknown } | null | undefined)?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d) && d.length) {
    return d.map((e: { loc?: unknown; msg?: unknown } | null) => {
      const field = Array.isArray(e?.loc) ? String(e.loc[e.loc.length - 1]).replace(/_/g, ' ') : 'input';
      return `${field}: ${String(e?.msg ?? 'invalid').replace(/^Input should be /, 'must be ')}`;
    }).join('; ');
  }
  return `Request failed (HTTP ${status}).`;
}
/** Say what kind of failure a request hit, so a permission problem, a rate limit and an outage don't look alike.
 *  404 ("not published for this instrument") is left as the API worded it: it is shown as a neutral note. */
export function classifyFailure(status: number | undefined, msg: string, network = false): string {
  if (network) return `Source unreachable — ${msg}`;
  if (status === 401) return `Sign-in required — ${msg}`;
  if (status === 403) return `Not permitted for your role — ${msg}`;
  if (status === 429) return `Rate limited by the data source; try again shortly — ${msg}`;
  if (status === 400 || status === 422) return `Unsupported request — ${msg}`;
  if (status != null && status >= 500) return `Source unavailable (HTTP ${status}) — ${msg}`;
  return msg;
}
// ── Where each screen's numbers come from ──────────────────────────────────────────────────────────────────────────
// Every useJSON inside a <SourceScope> reports its response's source, delay, date and stale flag; <SourcesBar> lists
// them for that screen (each launchpad pane has its own scope).
export type RequestMeta = { url: string; loading: boolean; refreshing: boolean; error: string | null; updatedAt: number | null; retry: () => void; };
export type Registry = { request: (id: number, m: RequestMeta | null) => void; requests: () => RequestMeta[]; set: (id: number, m: SourceMeta | null) => void; subscribe: (fn: () => void) => () => void; all: () => SourceMeta[]; };
export const SourceCtx = createContext<Registry | null>(null);
export let _metaId = 0;
// Messages the API returned with 404 — "this doesn't apply / isn't published for this instrument",
// not a failure — so ErrorBox can show them as a neutral note instead of a red error.
export const NOT_APPLICABLE = new Set<string>();
export function useJSON<T = unknown>(url: string | null, refreshMs = 0) {
  const reg = useContext(SourceCtx), metaId = useRef(++_metaId);
  const [revision, reload] = useState(0);
  const retry = useCallback(() => reload(n => n + 1), []);
  useEffect(() => {
    if (!url) return;
    window.addEventListener('workspace-refresh', retry);
    return () => window.removeEventListener('workspace-refresh', retry);
  }, [url, retry]);
  type State = { url: string | null; data: T | null; error: string | null; refreshError: string | null; loading: boolean; refreshing: boolean; updatedAt: number | null; };
  const [state, setState] = useState<State>({ url: null, data: null, error: null, refreshError: null, loading: false, refreshing: false, updatedAt: null });
  const snapshot = useRef(state); snapshot.current = state;
  useEffect(() => {
    if (!url) { setState({ url: null, data: null, error: null, refreshError: null, loading: false, refreshing: false, updatedAt: null }); return; }
    let live = true, inFlight = false, timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const load = async (first: boolean, attempt = 0) => {
      if (!live || inFlight) return; inFlight = true;
      const previous = snapshot.current.url === url ? snapshot.current.data : null;
      // A retry keeps the reason it is retrying on screen instead of going back to an anonymous "Loading…".
      setState(s => s.url === url ? (attempt > 0 && s.error ? s : { ...s, loading: s.data == null, refreshing: s.data != null, error: null, refreshError: null }) : { url, data: null, error: null, refreshError: null, loading: true, refreshing: false, updatedAt: null });
      try {
        const { response, json, invalid } = await sharedJSON(url, controller.signal, revision > 0);
        if (!response.ok) throw Object.assign(new Error(apiError(json, response.status)), { status: response.status, transient: response.status >= 500 || response.status === 429 });
        if (invalid) throw new Error(`Invalid response (HTTP ${response.status}).`);
        if (live) setState({ url, data: json, error: null, refreshError: null, loading: false, refreshing: false, updatedAt: Date.now() });
      } catch (e) {
        if (!live || isAbort(e)) return;
        const http = e as { status?: number; transient?: boolean; }; // set on the Error thrown above for HTTP failures
        const why = classifyFailure(http.status, errorMessage(e), e instanceof TypeError);
        if (first && !previous && (http.transient || e instanceof TypeError) && attempt < 3) {
          // The first failure may be a blip and retries quietly; from the second on, say why while still retrying
          // (the retries span ~15 s, which used to read as an endless "Loading…").
          if (attempt >= 1) setState(s => ({ ...s, url, loading: false, refreshing: false, error: `${why} — retrying automatically (attempt ${attempt + 2} of 4)` }));
          timer = setTimeout(() => load(true, attempt + 1), [1500, 4000, 9000][attempt]); return;
        }
        if (http.status === 404) NOT_APPLICABLE.add(errorMessage(e));
        setState(s => ({ url, data: s.url === url ? s.data : null, error: previous ? null : why, refreshError: previous ? why : null, loading: false, refreshing: false, updatedAt: s.url === url ? s.updatedAt : null }));
      } finally { inFlight = false; }
    };
    load(true);
    const interval = refreshMs > 0 ? setInterval(() => { if (!document.hidden) load(false); }, refreshMs) : undefined;
    return () => { live = false; controller.abort(); clearInterval(interval); clearTimeout(timer); };
  }, [url, refreshMs, revision]);
  const active = state.url === url ? state : { url, data: null, error: null, refreshError: null, loading: !!url, refreshing: false, updatedAt: null };
  useEffect(() => {
    if (!reg) return;
    const id = metaId.current, m = sourceMeta(active.data);
    reg.set(id, m ? { ...m, stale: m.stale || !!active.refreshError, fetchedAt: active.updatedAt ?? undefined } : null);
    reg.request(id, url ? { url, loading: active.loading, refreshing: active.refreshing, error: active.error ?? active.refreshError, updatedAt: active.updatedAt, retry } : null);
    return () => { reg.set(id, null); reg.request(id, null); };
  }, [reg, url, active.data, active.error, active.refreshError, active.loading, active.refreshing, active.updatedAt, retry]);
  return { ...active, current: active.data != null && state.url === url, retry };
}
export function decimalsFor(price: number | null | undefined, type?: string): number {
  if (price == null) return 2;
  const a = Math.abs(price);
  if (type === 'FX') return a >= 20 ? 3 : 5;
  if (a >= 1000) return 2;
  if (a >= 1) return 2;
  if (a >= 0.01) return 4;
  return 8;
}
export const fmtPrice = (v: number | null | undefined, type?: string) => v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { minimumFractionDigits: decimalsFor(v, type), maximumFractionDigits: decimalsFor(v, type) });
export const fmtPct = (v: number | null | undefined, d = 2) => v == null || !Number.isFinite(v) ? '—' : `${v >= 0 ? '+' : ''}${fixedDp((v * 100), d)}%`;
export function fmtBig(v: number | null | undefined, ccy?: string | null): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  const s = a >= 1e12 ? `${fixedDp((v / 1e12), 2)}T` : a >= 1e9 ? `${fixedDp((v / 1e9), 2)}B` : a >= 1e6 ? `${fixedDp((v / 1e6), 1)}M`
    : a >= 1e3 ? `${fixedDp((v / 1e3), 1)}K` : fixedDp(v, 0);
  return ccy ? `${s} ${ccy}` : s;
}
export const TYPE_COLOR: Record<string, string> = {
  Stock: 'text-blue', ETF: 'text-green', Fund: 'text-green', Index: 'text-amber', FX: 'text-purple',
  Crypto: 'text-bloomberg', Future: 'text-purple', Option: 'text-red',
};
/** Click-to-sort for any table: `useSort(rows)` returns the sorted rows and a header factory.
 *  First click sorts descending for numbers (biggest first) and ascending for text; again flips. */

export const symType = (s?: string | null) => (s && s.endsWith('=X') ? 'FX' : undefined);
