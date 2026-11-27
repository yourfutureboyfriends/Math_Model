/**
 * Sanctions screening (OFAC, the UK list, and the EU / UN / other lists through CompliAPI) inside the Restricted List panel: which list is loaded, a symbol
 * check, and for compliance the refresh, clearing a NAME match as a different company (90 days), and the clearances.
 * Backend: /api/v1/compliance/sanctions/* (api/sanctions.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';

type Match = { kind: 'ticker' | 'name'; entity: string; name: string; program: string; list: string; decision: string; cleared?: boolean; ticker?: string; source?: string; score?: number };
type Extra = { configured: boolean; month: string; used: number; budget: number; exhausted: boolean; lists: string[]; cached_names?: number };
type Screen = { symbol: string; decision: 'PASS' | 'WARN' | 'BLOCK'; reasons: string[]; matches: Match[]; loaded: boolean; name_checked: string | null; published?: string;
  extra?: { checked: boolean; note: string; cached?: boolean } };
type Status = { loaded: boolean; published?: string; entities?: number; fetched_at?: string; stale?: boolean;
  sources?: Record<string, { published?: string; entities?: number; error?: string }>; extra?: Extra;
  clearances?: { id: number; symbol: string; entity: string; note: string; cleared_by: string; expires_on: string }[] };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const TONE = { PASS: 'text-green', WARN: 'text-amber', BLOCK: 'text-red' } as const;

export function SanctionsBox({ compliance }: { compliance: boolean }) {
  const [st, setSt] = useState<Status | null>(null);
  const [q, setQ] = useState('');
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY');
  const [res, setRes] = useState<Screen | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => apiCall<Status>('/api/v1/compliance/sanctions').then(setSt).catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true); setErr(null); setMsg(null);
    try { await fn(); if (done) setMsg(done); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const check = () => run(async () => setRes(await apiCall<Screen>(`/api/v1/compliance/sanctions/check?symbol=${encodeURIComponent(q.trim())}&side=${side}`)));
  const clear = (m: Match) => run(async () => {
    await apiCall('/api/v1/compliance/sanctions/clear', 'POST', { symbol: res?.symbol, entity: m.entity, note });
    setNote(''); setRes(await apiCall<Screen>(`/api/v1/compliance/sanctions/check?symbol=${encodeURIComponent(res?.symbol ?? '')}&side=${side}`));
  }, 'Cleared as a different company for 90 days; recorded.');
  return (
    <div className="bg-surface-1 border border-border p-2 space-y-2 text-xs">
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="text-2xs uppercase tracking-wider text-text-tertiary">Sanctions screening</span>
        {st && (st.loaded ? <span className={cn('text-2xs', st.stale ? 'text-amber' : 'text-text-secondary')}>
          {st.sources ? Object.entries(st.sources).map(([k, v]) => `${k} ${v.published ?? '—'}${v.error ? ' (not refreshed)' : ''}`).join(' · ') : `list published ${st.published ?? '—'}`}
          {' · '}{st.entities?.toLocaleString('en-US')} companies and other entities{st.stale ? ' · over a week old' : ''}</span>
          : <span className="text-2xs text-amber">lists not loaded yet — orders aren&apos;t screened</span>)}
        {compliance && <button type="button" className={cn(button, 'ml-auto')} disabled={busy}
          onClick={() => void run(() => apiCall('/api/v1/compliance/sanctions/refresh', 'POST'), 'Lists refreshed from OFAC.')}>Refresh from OFAC</button>}
      </div>
      <p className="text-2xs text-text-tertiary">Every order is screened against OFAC&apos;s lists and the UK Sanctions List at the pre-trade check{st?.extra?.configured ? ', and the company name against the EU, UN and other lists through CompliAPI' : ''}: a ticker on the SDN list blocks any trade; on the
        Chinese Military-Industrial Complex list it blocks a buy (selling is permitted); a company whose name matches a listed entity is blocked
        until compliance clears it.</p>
      <div className="flex flex-wrap gap-2 items-center">
        <input aria-label="Symbol to screen" className={input} placeholder="Screen a symbol" value={q} onChange={(e) => { setQ(e.target.value); setRes(null); }}
          onKeyDown={(e) => { if (e.key === 'Enter' && q.trim()) void check(); }} />
        <select aria-label="Side" className={input} value={side} onChange={(e) => setSide(e.target.value as 'BUY' | 'SELL')}><option>BUY</option><option>SELL</option></select>
        <button type="button" className={button} disabled={busy || !q.trim()} onClick={() => void check()}>Screen</button>
      </div>
      {st?.extra?.configured && <p className={cn('text-2xs', st.extra.exhausted || st.extra.used >= st.extra.budget ? 'text-amber' : 'text-text-tertiary')}>
        Extra lists (CompliAPI): {st.extra.used} of {st.extra.budget} lookups used in {st.extra.month}; each name is kept for 30 days
        {st.extra.cached_names ? ` (${st.extra.cached_names} held)` : ''}. Only company names are sent.{st.extra.exhausted || st.extra.used >= st.extra.budget ? ' Budget used — orders show a warning until next month.' : ''}</p>}
      {res && <div className="space-y-1">
        <div className={TONE[res.decision]}>{res.symbol}: {res.decision === 'PASS' ? 'no match' : res.decision === 'WARN' ? 'warning' : 'blocked'}
          <span className="text-text-tertiary"> · checked the ticker{res.name_checked ? ` and the name "${res.name_checked}"` : ' (no company name found)'}</span></div>
        {res.extra && <div className={cn('text-2xs', res.extra.checked ? 'text-text-tertiary' : 'text-amber')}>{res.extra.note}</div>}
        {res.reasons.map((r) => <div key={r} className="text-2xs text-text-secondary">{r}</div>)}
        {compliance && res.matches.filter((m) => m.kind === 'name' && m.decision === 'BLOCK').map((m) =>
          <div key={m.entity} className="flex flex-wrap gap-2 items-center text-2xs">
            <span>Is {res.symbol} a different company from {m.name}?</span>
            <input aria-label={`Why ${res.symbol} is not ${m.name}`} className={cn(input, 'flex-1 min-w-48')} placeholder="Why it's a different company (LEI, country, business)"
              value={note} onChange={(e) => setNote(e.target.value)} />
            <button type="button" className={button} disabled={busy || note.trim().length < 10} onClick={() => void clear(m)}>Clear for 90 days</button>
          </div>)}
      </div>}
      {compliance && !!st?.clearances?.length && <div className="text-2xs">
        <div className="text-text-tertiary">Cleared name matches</div>
        {st.clearances.map((c) => <div key={c.id}>{c.symbol} ≠ {c.entity} · {c.note} · {c.cleared_by} · until {c.expires_on}</div>)}
      </div>}
      {err && <div className="text-2xs text-red">{err}</div>}
      {msg && <div className="text-2xs text-green">{msg}</div>}
    </div>
  );
}
