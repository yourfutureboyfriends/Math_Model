/** A readable message from a FastAPI error body (string detail, or a list of validation errors). */

import { SourceMeta, sourceMeta } from '@/components/markets/dataEvidence';

import { fetchJSONWithDeadline } from '@/lib/fetchDeadline';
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
      setState(s => s.url === url ? { ...s, loading: s.data == null, refreshing: s.data != null, error: null, refreshError: null } : { url, data: null, error: null, refreshError: null, loading: true, refreshing: false, updatedAt: null });
      try {
        const { response, json, invalid } = await fetchJSONWithDeadline(url, controller.signal);
        if (!response.ok) throw Object.assign(new Error(apiError(json, response.status)), { status: response.status, transient: response.status >= 500 || response.status === 429 });
        if (invalid) throw new Error(`Invalid response (HTTP ${response.status}).`);
        if (live) setState({ url, data: json, error: null, refreshError: null, loading: false, refreshing: false, updatedAt: Date.now() });
      } catch (e) {
        if (!live || isAbort(e)) return;
        const http = e as { status?: number; transient?: boolean; }; // set on the Error thrown above for HTTP failures
        if (first && !previous && (http.transient || e instanceof TypeError) && attempt < 3) { timer = setTimeout(() => load(true, attempt + 1), [1500, 4000, 9000][attempt]); return; }
        if (http.status === 404) NOT_APPLICABLE.add(errorMessage(e));
        setState(s => ({ url, data: s.url === url ? s.data : null, error: previous ? null : errorMessage(e), refreshError: previous ? errorMessage(e) : null, loading: false, refreshing: false, updatedAt: s.url === url ? s.updatedAt : null }));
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
