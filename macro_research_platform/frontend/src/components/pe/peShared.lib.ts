import { fixedDp } from '@/lib/format';
import { urlSticky } from '@/lib/urlState';

export type PeTab = 'companies' | 'funds' | 'real-estate' | 'workbench' | 'pipeline' | 'precedents' | 'waterfall' | 'performance';
export const PE_TABS: { id: PeTab; label: string; desc: string; }[] = [
  { id: 'companies', label: 'Company opportunities', desc: 'Source businesses and screen direct equity investments' },
  { id: 'funds', label: 'Fund finder', desc: 'Compare listed PE vehicles and private fund commitments' },
  { id: 'real-estate', label: 'Real estate', desc: 'Find and screen houses, land, commercial assets and developments' },
  { id: 'workbench', label: 'LBO workbench', desc: 'Model a buyout: financing, cases, returns, credit' },
  { id: 'pipeline', label: 'Deal pipeline', desc: 'Saved deals by stage, with their activity' },
  { id: 'precedents', label: 'Precedents', desc: 'The fund’s book of precedent transactions, each multiple sourced' },
  { id: 'waterfall', label: 'Carry waterfall', desc: 'LP / GP split: hurdle, catch-up, carry' },
  { id: 'performance', label: 'Fund performance', desc: 'IRR, TVPI, DPI and public-market equivalents' },
];
export const TAB_KEY = 'pe_tab';
export const TAB_EVT = 'pe-tab';
const peTab = urlSticky<PeTab>('petab', TAB_KEY, TAB_EVT, (t): t is PeTab => PE_TABS.some((x) => x.id === t), 'companies');
export const getPeTab = peTab.get, setPeTab = peTab.set, usePeTab = peTab.use;
export const OPEN_EVT = 'pe-open-deal';
/** Open a saved deal in the workbench (the pipeline's "Open"). */

let pendingDeal: number | null = null;
export function openDeal(id: number) {
  pendingDeal = id;
  setPeTab('workbench');
  window.dispatchEvent(new CustomEvent(OPEN_EVT, { detail: id }));
}
export const PENDING_KEY = 'pe_pending_symbol';
/** Open a listed company in the LBO workbench from anywhere (Markets' "LBO" button): the workbench loads it on mount. */

export function openLbo(symbol: string) {
  try { sessionStorage.setItem(PENDING_KEY, symbol.toUpperCase()); } catch { /* storage unavailable */ }
  setPeTab('workbench');
}
/** The symbol waiting to be loaded (taken once). */

export function takePendingSymbol(): string | null {
  try { const s = sessionStorage.getItem(PENDING_KEY); sessionStorage.removeItem(PENDING_KEY); return s; } catch { return null; }
}
export const PENDING_PRIVATE_KEY = 'pe_pending_private';
export type FinancialFact = { metric: string; value: number; currency: string; units?: string; period: string; scope?: string; kind?: string; source: string; extraction?: string };
export type PendingPrivate = { name: string; currency: string; identity: { jurisdiction: string; registry: string; number: string; key?: string };
  revenue?: number | null; ebitda?: number | null; source_url?: string;
  /** analyst-entered figures' provenance from the shortlist (basis / source / as_of) */
  value_sources?: Record<string, { basis: string; source?: string; as_of?: string }>;
  /** facts captured from the company's source record (filed statements etc.) */
  financial_evidence?: FinancialFact[] };

/** Company figures for the LBO from a private hand-off. Analyst-entered shortlist figures first (with their stated
 *  basis); otherwise the latest filed figure of the same metric, only when its currency equals the model currency
 *  and its units are plain currency units. Anything else stays blank with the reason. No public-market input, no
 *  template figure, no conversion, no estimate. */
export function privateLboInputs(p: PendingPrivate): { revenue: number | null; ebitda: number | null; sources: Record<string, string> } {
  const out: { revenue: number | null; ebitda: number | null; sources: Record<string, string> } = { revenue: null, ebitda: null, sources: {} };
  for (const metric of ['revenue', 'ebitda'] as const) {
    const entered = p[metric];
    if (entered != null && Number.isFinite(entered)) {
      const vs = p.value_sources?.[metric];
      out[metric] = entered;
      out.sources[metric] = vs ? `analyst-entered on the shortlist — basis: ${vs.basis.replace(/_/g, ' ')}${vs.source ? `; ${vs.source}` : ''}${vs.as_of ? `; as of ${vs.as_of}` : ''}`
        : 'analyst-entered on the shortlist — basis not stated';
      continue;
    }
    const facts = (p.financial_evidence ?? []).filter((f) => f.metric === metric).sort((a, b) => b.period.localeCompare(a.period));
    const ok = facts.find((f) => f.currency === p.currency && (!f.units || f.units === 'currency units') && Number.isFinite(f.value));
    if (ok) {
      out[metric] = ok.value;
      out.sources[metric] = `${ok.period} ${ok.currency}, ${(ok.kind ?? 'source figure').replace(/_/g, ' ')} — ${ok.source}${ok.extraction ? ` (${ok.extraction})` : ''}${ok.scope ? `; scope ${ok.scope}` : ''}. Annual figure, not LTM — confirm before relying on it.`;
    } else if (facts.length) {
      const f = facts[0];
      out.sources[metric] = `not filled: the source figure is ${f.currency}${f.units && f.units !== 'currency units' ? ` in ${f.units}` : ''} (${f.period}) and this model is ${p.currency}; no conversion is applied`;
    } else {
      out.sources[metric] = metric === 'ebitda' && (p.financial_evidence ?? []).length
        ? 'not filled: the source reports no EBITDA (e.g. only revenue and net income) — enter it with its basis'
        : 'not entered — required';
    }
  }
  return out;
}
/** Open a private company in the LBO workbench: no ticker, no market price, no take-private premium. */
export function openPrivateLbo(p: PendingPrivate) {
  try { sessionStorage.setItem(PENDING_PRIVATE_KEY, JSON.stringify(p)); } catch { /* storage unavailable */ }
  setPeTab('workbench');
}
export function takePendingPrivate(): PendingPrivate | null {
  const p = peekPendingPrivate(); clearPending(); return p;
}
/** Read without consuming: a mount effect that runs twice (React StrictMode) must still see it; clear once applied. */
export function peekPendingPrivate(): PendingPrivate | null {
  try { const s = sessionStorage.getItem(PENDING_PRIVATE_KEY); return s ? JSON.parse(s) : null; } catch { return null; }
}
export function peekPendingSymbol(): string | null {
  try { return sessionStorage.getItem(PENDING_KEY); } catch { return null; }
}
export function clearPending() {
  try { sessionStorage.removeItem(PENDING_PRIVATE_KEY); sessionStorage.removeItem(PENDING_KEY); } catch { /* storage unavailable */ }
}
export function onOpenDeal(fn: (id: number) => void) {
  const h = (e: Event) => { pendingDeal = null; fn(Number((e as CustomEvent).detail)); };
  if (pendingDeal !== null) {
    const id = pendingDeal;
    pendingDeal = null;
    fn(id);
  }
  window.addEventListener(OPEN_EVT, h);
  return () => window.removeEventListener(OPEN_EVT, h);
}
/** A failed PE request. `uncertain` = a write whose outcome is unknown (timeout / connection lost after sending):
 *  the server may have applied it, so reconcile before retrying. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number | null, readonly code: string | null = null,
              readonly body: unknown = null, readonly uncertain = false) { super(message); this.name = 'ApiError'; }
}
export const PE_TIMEOUT_MS = 20_000;
const READ_RETRY_DELAYS = [1000, 3000];               // reads only: two bounded retries for transient failures
const sleep = (ms: number, signal?: AbortSignal) => new Promise<void>((res, rej) => {
  const t = setTimeout(res, ms); signal?.addEventListener('abort', () => { clearTimeout(t); rej(new DOMException('Aborted', 'AbortError')); }, { once: true });
});

function failure(status: number, j: unknown): ApiError {
  const body = (j && typeof j === 'object' ? j : {}) as { detail?: unknown; code?: unknown };
  const detail = typeof body.detail === 'string' ? body.detail : null;
  const code = typeof body.code === 'string' ? body.code : null;
  const msg = status === 401 ? 'Your session has expired or you are signed out — sign in again.'
    : status === 403 ? `Your role cannot do this${detail ? `: ${detail}` : '.'}`
    : status === 429 ? `Rate limited by the data source — try again shortly.${detail ? ` (${detail})` : ''}`
    : detail ?? `HTTP ${status}`;
  return new ApiError(msg, status, code, j);
}

/** JSON request with a timeout, cancellation (pass `signal`), explicit malformed-response errors and bounded retries
 *  for reads (GET) on network errors, timeouts, 429 and 5xx. Writes are never retried automatically. */
export async function api<T = unknown>(url: string, body?: unknown, method = body === undefined ? 'GET' : 'POST',
                                   opts: { signal?: AbortSignal; timeoutMs?: number } = {}): Promise<T> {
  const read = method === 'GET';
  for (let attempt = 0; ; attempt++) {
    const ctl = new AbortController();
    const onAbort = () => ctl.abort();
    opts.signal?.addEventListener('abort', onAbort, { once: true });
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; ctl.abort(); }, opts.timeoutMs ?? PE_TIMEOUT_MS);
    let r: Response;
    try {
      r = await fetch(url, { method, signal: ctl.signal, headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
                             body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) {
      clearTimeout(timer); opts.signal?.removeEventListener('abort', onAbort);
      if (opts.signal?.aborted) throw new DOMException('Aborted', 'AbortError');      // the caller navigated away
      const why = timedOut ? `No answer within ${(opts.timeoutMs ?? PE_TIMEOUT_MS) / 1000}s` : 'Connection to the server failed';
      if (read && attempt < READ_RETRY_DELAYS.length) { await sleep(READ_RETRY_DELAYS[attempt], opts.signal); continue; }
      if (!read) throw new ApiError(`${why}. The server may or may not have saved this — check before trying again.`, null, 'uncertain', null, true);
      throw new ApiError(`${why}.`, null, timedOut ? 'timeout' : 'network');
    }
    clearTimeout(timer); opts.signal?.removeEventListener('abort', onAbort);
    const text = await r.text().catch(() => '');
    let j: unknown = null, parsed = true;
    try { j = text ? JSON.parse(text) : null; } catch { parsed = false; }
    if (!r.ok) {
      if (read && (r.status === 429 || r.status >= 500) && r.status !== 501 && attempt < READ_RETRY_DELAYS.length) {
        await sleep(READ_RETRY_DELAYS[attempt], opts.signal); continue;
      }
      throw failure(r.status, parsed ? j : null);
    }
    if (!parsed || j === null) throw new ApiError(`Invalid response from the server (HTTP ${r.status}, not JSON).`, r.status, 'malformed_response');
    return j as T;
  }
}
export const isAbort = (e: unknown) => e instanceof DOMException && e.name === 'AbortError';
/** A fresh id for one logical create; reuse it when retrying that same save so the server can de-duplicate. */
export const newRequestId = () => `req-${(globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`).replace(/[^A-Za-z0-9-]/g, '').slice(0, 40)}`;
/** POST and save the response as a file (the Excel model). */

export async function download(url: string, body: unknown, filename: string) {
  const ctl = new AbortController(); const timer = setTimeout(() => ctl.abort(), 60_000);
  let r: Response;
  try { r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: ctl.signal }); }
  catch { throw new ApiError('The file was not produced within 60s or the connection failed.', null, 'timeout'); }
  finally { clearTimeout(timer); }
  if (!r.ok) throw failure(r.status, await r.json().catch(() => null));
  const blob = await r.blob();
  if (filename.toLowerCase().endsWith('.xlsx')) {
    const signature = new Uint8Array(await blob.slice(0, 4).arrayBuffer());
    if (signature.join(',') !== '80,75,3,4') throw new Error('The server returned an invalid Excel download. Refresh the terminal and retry.');
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
// ── Formats ──────────────────────────────────────────────────────────────────────────────────────────────────────

export const pct = (v?: number | null, d = 1) => (v == null || !isFinite(v) ? '—' : `${fixedDp((v * 100), d)}%`);
export const spct = (v?: number | null, d = 1) => (v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${fixedDp((v * 100), d)}%`);
export const xx = (v?: number | null, d = 2) => (v == null || !isFinite(v) ? '—' : `${fixedDp(v, d)}×`);
/** Amounts: millions when large (the deal's currency). */

export function amt(v?: number | null, ccy?: string | null, unit = 1e6): string {
  if (v == null || !isFinite(v)) return '—';
  const x = v / unit;
  const s = Math.abs(x) >= 100 ? x.toLocaleString('en-US', { maximumFractionDigits: 0 }) : x.toLocaleString('en-US', { maximumFractionDigits: 1 });
  return `${x < 0 ? '(' : ''}${s.replace('-', '')}${x < 0 ? ')' : ''}${ccy ? '' : ''}`;
}
/** A unit that suits the deal size: millions for real companies, units for small illustrative ones. */

export const unitFor = (ebitda?: number | null) => (ebitda && Math.abs(ebitda) >= 1e5 ? 1e6 : 1);
export const irrTone = (v?: number | null, hurdle = 0.2) => v == null ? 'text-text-tertiary' : v >= hurdle ? 'text-green' : v >= hurdle * 0.6 ? 'text-amber' : 'text-red';
