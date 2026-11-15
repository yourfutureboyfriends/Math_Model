import { fixedDp } from '@/lib/format';

/** JSON request for the Quant workspace. Errors are explicit: the server's `detail`, the HTTP status, or "could not
 *  reach the server" — never a silent empty result. `timeoutMs` bounds the request (aborts and says so). */
export async function api<T = unknown>(url: string, init?: RequestInit & { json?: unknown; timeoutMs?: number; }): Promise<T> {
  const { json, timeoutMs, ...rest } = init ?? {};
  let signal = rest.signal ?? undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  if (timeoutMs) {
    const ac = new AbortController();
    rest.signal?.addEventListener('abort', () => ac.abort(), { once: true });
    timer = setTimeout(() => ac.abort(), timeoutMs);
    signal = ac.signal;
  }
  let r: Response;
  try {
    r = await fetch(url, json !== undefined
      ? { ...rest, signal, method: rest.method ?? 'POST', headers: { 'Content-Type': 'application/json', ...(rest.headers ?? {}) }, body: JSON.stringify(json) }
      : { ...rest, signal });
  } catch (e) {
    if (rest.signal?.aborted) throw e;
    if (signal?.aborted) throw new Error(`The server did not answer within ${Math.round((timeoutMs ?? 0) / 1000)} s.`);
    throw new Error('Could not reach the server — check the connection and try again.');
  } finally {
    if (timer) clearTimeout(timer);
  }
  const j: unknown = await r.json().catch(() => ({}));
  if (!r.ok) {
    const detail = (j as { detail?: unknown } | null)?.detail;
    throw new Error(typeof detail === 'string' ? detail : (detail as { message?: string } | null | undefined)?.message || `HTTP ${r.status}${r.status === 503 ? ' — the service is temporarily unavailable' : ''}`);
  }
  return j as T;
}
export const usd = (v: number | null | undefined, d = 0) => v == null ? '—' : `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d })}`;
/** An amount in any currency (ISO code), e.g. money(1.2e6, 'JPY') → ¥1,200,000. */

export const money = (v: number | null | undefined, ccy = 'USD', d = 0) => {
  if (v == null || !Number.isFinite(v)) return '—';
  if (ccy === 'USD') return usd(v, d);
  try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: ccy, maximumFractionDigits: d, minimumFractionDigits: d }).format(v); }
  catch { return `${v.toLocaleString(undefined, { maximumFractionDigits: d })} ${ccy}`; }
};
export const spct = (v: number | null | undefined, d = 1) => (v == null || !Number.isFinite(v) ? '—' : `${v >= 0 ? '+' : ''}${fixedDp((v * 100), d)}%`);
export const num = (v: number | null | undefined, d = 2) => (v == null || !Number.isFinite(v) ? '—' : fixedDp(v, d));
export const tone = (v: number | null | undefined) => (v == null ? null : v > 0 ? 'up' : v < 0 ? 'down' : null) as 'up' | 'down' | null;
export interface Spec {
  name: string; description?: string;
  universe: { preset?: string; symbols?: string[]; };
  signal: string; filter?: string | null;
  selection: { mode: string; n?: number | string; pct?: number; min_score?: number | null; long_only?: boolean; };
  weighting: string;
  risk?: { vol_target?: number | null; max_weight?: number; max_gross?: number; vol_lookback?: number; };
  rebalance: string; execution?: string;
  costs?: { bps?: number; borrow_bps?: number; };
  fallback?: string | null; benchmark?: string; start?: string; end?: string | null;
}
export const BLANK_SPEC: Spec = {
  name: 'My algo', universe: { preset: 'cross_asset' }, signal: 'mom(252, 21)', filter: '',
  selection: { mode: 'top_n', n: 3, pct: 0.2, min_score: null, long_only: true }, weighting: 'equal',
  risk: { vol_target: null, max_weight: 1, max_gross: 1, vol_lookback: 63 }, rebalance: 'monthly', execution: 'next_open',
  costs: { bps: 5, borrow_bps: 50 }, fallback: '', benchmark: 'SPY', start: '2005-01-01',
};
export function withDefaults(s: Partial<Spec>): Spec {
  return {
    ...BLANK_SPEC, ...s,
    universe: s.universe ?? BLANK_SPEC.universe,
    selection: { ...BLANK_SPEC.selection, ...(s.selection ?? {}) },
    risk: { ...BLANK_SPEC.risk, ...(s.risk ?? {}) },
    costs: { ...BLANK_SPEC.costs, ...(s.costs ?? {}) },
    filter: s.filter ?? '', fallback: s.fallback ?? '',
  };
}
export const GRADE: Record<string, { cls: string; label: string; }> = {
  promising: { cls: 'border-green/50 text-green', label: 'Promising' },
  mixed: { cls: 'border-amber/50 text-amber', label: 'Mixed' },
  weak: { cls: 'border-red/50 text-red', label: 'Weak' },
};
