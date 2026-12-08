/**
 * Pricing Exceptions — the prices behind each day's NAV, checked: missing, stale (no close for over 2 business days)
 * and implausible one-day jumps. Compliance accepts a price with a reason, or someone proposes an override with its
 * source and a second person approves it, correcting that day's NAV. The factsheet can't be issued while its month-end
 * NAV has open exceptions. Backend: /api/v1/fund/pricing* (api/pricing_checks.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { money } from './PnlExplain.lib';

type Exc = { id: number; date: string; symbol: string; kind: 'missing' | 'stale' | 'jump'; detail: string; price_used: number | null;
  market_value: number | null; status: 'open' | 'proposed' | 'accepted' | 'overridden'; proposed_price: number | null; source: string | null;
  reason: string | null; proposed_by: string | null; decided_by: string | null; note: string | null; nav_adjustment: number | null };
type Resp = { exceptions: Exc[]; adjustments: { date: string; nav_before: number; nav_after: number; by: string }[] };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const TONE = { open: 'text-red', proposed: 'text-amber', accepted: 'text-green', overridden: 'text-green' } as const;

export function PricingExceptionsSection() {
  const [d, setD] = useState<Resp | null>(null);
  const [all, setAll] = useState(false);
  const [f, setF] = useState<Record<number, { note: string; price: string; source: string; reason: string }>>({});
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => apiCall<Resp>(`/api/v1/fund/pricing${all ? '' : '?open_only=true'}`).then(setD).catch((e) => setErr(errorMessage(e))), [all]);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const val = (id: number) => f[id] ?? { note: '', price: '', source: '', reason: '' };
  const set = (id: number, k: 'note' | 'price' | 'source' | 'reason', v: string) => setF({ ...f, [id]: { ...val(id), [k]: v } });
  return (
    <section id="pricing-exceptions" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Pricing Exceptions</h2>
        <span className="text-2xs text-text-tertiary ml-2">Missing, stale or implausible prices behind the daily NAV</span>
        <div className="ml-auto flex gap-1">
          <button type="button" className={button} aria-pressed={all} onClick={() => setAll((v) => !v)}>{all ? 'Open only' : 'Show all'}</button>
          <button type="button" className={button} disabled={busy}
            onClick={() => void run(async () => { const r = await apiCall<{ open: Exc[] }>('/api/v1/fund/pricing/run', 'POST'); return `${r.open.length} open after checking today's prices.`; })}>Check now</button>
        </div></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && !d.exceptions.length && <div className="text-xs text-text-tertiary">{all ? 'No exceptions recorded.' : 'Nothing open — every price behind the NAV is confirmed.'}</div>}
      {d?.exceptions.map((e) => <div key={e.id} className="border-t border-border-subtle py-1.5 text-xs space-y-1">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <span className="w-20 text-text-tertiary">{e.date}</span><span className="font-mono w-20">{e.symbol}</span>
          <span className="w-16">{e.kind}</span><span className="text-text-secondary">{e.detail}</span>
          <span className="text-2xs text-text-tertiary">price used {e.price_used ?? '—'} · value {money(e.market_value)}</span>
          <span className={cn('ml-auto', TONE[e.status])}>{e.status}{e.decided_by ? ` by ${e.decided_by}` : ''}</span>
        </div>
        {e.status === 'proposed' && <div className="text-2xs text-amber">Proposed {e.proposed_price} by {e.proposed_by} — {e.source}: {e.reason}</div>}
        {e.status === 'overridden' && <div className="text-2xs text-text-secondary">Overridden at {e.proposed_price} ({e.source}); NAV corrected by {money(e.nav_adjustment)}</div>}
        {e.status === 'accepted' && e.note && <div className="text-2xs text-text-secondary">Accepted: {e.note}</div>}
        {(e.status === 'open' || e.status === 'proposed') && <div className="flex flex-wrap gap-1 items-center">
          <input aria-label={`Why ${e.symbol}'s price is right`} className={cn(input, 'w-56')} placeholder="Why the price is right" value={val(e.id).note} onChange={(x) => set(e.id, 'note', x.target.value)} />
          <button type="button" className={button} disabled={busy || val(e.id).note.trim().length < 5}
            onClick={() => void run(async () => { await apiCall(`/api/v1/fund/pricing/${e.id}/accept`, 'POST', { note: val(e.id).note }); return `${e.symbol}: price accepted.`; })}>Accept</button>
          {e.status === 'open' ? <>
            <input aria-label={`Override price for ${e.symbol}`} inputMode="decimal" className={cn(input, 'w-20')} placeholder="Price" value={val(e.id).price} onChange={(x) => set(e.id, 'price', x.target.value)} />
            <input aria-label={`Source for ${e.symbol}`} className={cn(input, 'w-40')} placeholder="Source (exchange close …)" value={val(e.id).source} onChange={(x) => set(e.id, 'source', x.target.value)} />
            <input aria-label={`Reason for ${e.symbol}`} className={cn(input, 'w-48')} placeholder="Reason" value={val(e.id).reason} onChange={(x) => set(e.id, 'reason', x.target.value)} />
            <button type="button" className={button} disabled={busy || !(Number(val(e.id).price) > 0)}
              onClick={() => void run(async () => { await apiCall(`/api/v1/fund/pricing/${e.id}/propose`, 'POST', { price: Number(val(e.id).price), source: val(e.id).source, reason: val(e.id).reason }); return `${e.symbol}: override proposed — a second person approves it.`; })}>Propose override</button>
          </> : <button type="button" className={button} disabled={busy}
            onClick={() => void run(async () => { const r = await apiCall<Exc>(`/api/v1/fund/pricing/${e.id}/approve`, 'POST'); return `${e.symbol}: override approved; NAV corrected by ${money(r.nav_adjustment)}.`; })}>Approve override</button>}
        </div>}
      </div>)}
      <p className="text-2xs text-text-tertiary mt-2">Checked at every NAV snapshot: no usable price; no close for over 2 business days; a one-day move larger
        than both 10% and four times the name&apos;s usual daily move. Accepting and approving are compliance&apos;s; an override is never approved by
        the person who proposed it. An open exception holds the month&apos;s factsheet.</p>
    </section>
  );
}
