/**
 * Personal Trading — pre-clearance for staff's own trades. Ask before trading: a restricted or sanctioned name is
 * denied at once; otherwise compliance sees the request with its flags (the fund holds or recently traded the name,
 * a working order, the minimum holding period — and the watch list, which only compliance sees) and approves or denies.
 * An approval lasts to the end of the next business day; report the trade afterwards.
 * Backend: /api/v1/compliance/personal/* (api/personal_trading.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Req = { id: number; username: string; symbol: string; side: 'BUY' | 'SELL'; quantity: number; account: string | null; reason: string | null;
  requested_at: string; status: 'pending' | 'approved' | 'denied'; flags: string[]; compliance_flags?: string[]; decided_by: string | null;
  decision_note: string | null; valid_until: string | null; executed_qty: number | null; executed_price: number | null; executed_on: string | null;
  late: boolean | null };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const label = 'text-2xs uppercase tracking-wider text-text-tertiary';
const TONE = { pending: 'text-amber', approved: 'text-green', denied: 'text-red' } as const;
const today = () => new Date().toISOString().slice(0, 10);

export function PersonalTradingSection() {
  const [mine, setMine] = useState<Req[] | null>(null);
  const [queue, setQueue] = useState<Req[] | null>(null);
  const [form, setForm] = useState({ symbol: '', side: 'BUY', quantity: '', account: '', reason: '' });
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [fills, setFills] = useState<Record<number, { qty: string; price: string; on: string }>>({});
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const { user } = useAuth();
  const isCompliance = user?.role === 'risk' || user?.role === 'admin';
  const load = useCallback(async () => {
    try { setMine((await apiCall<{ requests: Req[] }>('/api/v1/compliance/personal/mine')).requests); } catch (e) { setErr(errorMessage(e)); }
    // compliance only (risk or admin): other roles are refused with 403, which every visit logged in the browser console
    if (!isCompliance) { setQueue(null); return; }
    try { setQueue((await apiCall<{ requests: Req[] }>('/api/v1/compliance/personal/queue')).requests); } catch { setQueue(null); }
  }, [isCompliance]);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const ask = () => run(async () => {
    const r = await apiCall<Req>('/api/v1/compliance/personal', 'POST', { ...form, symbol: form.symbol.trim(), quantity: Number(form.quantity) });
    setForm({ ...form, symbol: '', quantity: '', reason: '' });
    return r.status === 'denied' ? `Denied: ${r.decision_note}` : `Request #${r.id} sent to compliance.`;
  });
  const decide = (id: number, approve: boolean) => run(async () => {
    await apiCall(`/api/v1/compliance/personal/${id}/decide`, 'POST', { approve, note: notes[id] ?? '' });
    return approve ? 'Approved — valid to the end of the next business day.' : 'Denied.';
  });
  const report = (id: number) => run(async () => {
    const f = fills[id];
    const r = await apiCall<Req>(`/api/v1/compliance/personal/${id}/report`, 'POST', { quantity: Number(f.qty), price: Number(f.price), executed_on: f.on || today() });
    return r.late ? 'Reported — after the approval lapsed, so it is marked late.' : 'Trade reported.';
  });

  return (
    <section id="personal-trading" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Personal Trading</h2>
        <span className="text-2xs text-text-tertiary ml-2">Ask compliance before trading for yourself; report the trade afterwards</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      <div className="space-y-3">
        <div className="bg-surface-1 border border-border p-2 space-y-2">
          <div className={label}>Ask for pre-clearance</div>
          <div className="flex flex-wrap gap-2">
            <input aria-label="Symbol" className={cn(input, 'w-28')} placeholder="Symbol" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} />
            <select aria-label="Side" className={input} value={form.side} onChange={(e) => setForm({ ...form, side: e.target.value })}><option>BUY</option><option>SELL</option></select>
            <input aria-label="Quantity" inputMode="decimal" className={cn(input, 'w-24')} placeholder="Quantity" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} />
            <input aria-label="Account" className={cn(input, 'w-40')} placeholder="Account (broker)" value={form.account} onChange={(e) => setForm({ ...form, account: e.target.value })} />
            <input aria-label="Reason" className={cn(input, 'flex-1 min-w-40')} placeholder="Reason (optional)" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
            <button type="button" className={button} disabled={busy || !form.symbol.trim() || !(Number(form.quantity) > 0)} onClick={() => void ask()}>Ask</button>
          </div>
          <p className="text-2xs text-text-tertiary">Restricted or sanctioned names are denied at once. Compliance sees whether the fund holds, recently traded or is
            trading the name. An approval lasts to the end of the next business day; sales within 30 days of your own buy are flagged.</p>
        </div>

        <div className="bg-surface-1 border border-border p-2">
          <div className={cn(label, 'mb-1')}>My requests</div>
          {mine && !mine.length && <div className="text-xs text-text-tertiary">None yet.</div>}
          {mine?.map((r) => <div key={r.id} className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs border-t border-border-subtle">
            <span className="text-text-tertiary w-20">{r.requested_at.slice(0, 10)}</span><span className="font-mono w-16">{r.symbol}</span>
            <span>{r.side} {r.quantity}</span><span className={TONE[r.status]}>{r.status}{r.valid_until ? ` · until ${r.valid_until}` : ''}</span>
            {r.decision_note && <span className="text-2xs text-text-secondary">{r.decision_note}</span>}
            {!!r.flags.length && <span className="text-2xs text-amber">{r.flags.join(' · ')}</span>}
            {r.status === 'approved' && !r.executed_on && <span className="ml-auto flex gap-1">
              <input aria-label={`Quantity traded for #${r.id}`} className={cn(input, 'w-20')} placeholder="Qty" value={fills[r.id]?.qty ?? ''}
                onChange={(e) => setFills({ ...fills, [r.id]: { ...(fills[r.id] ?? { qty: '', price: '', on: '' }), qty: e.target.value } })} />
              <input aria-label={`Price for #${r.id}`} className={cn(input, 'w-20')} placeholder="Price" value={fills[r.id]?.price ?? ''}
                onChange={(e) => setFills({ ...fills, [r.id]: { ...(fills[r.id] ?? { qty: '', price: '', on: '' }), price: e.target.value } })} />
              <input aria-label={`Date for #${r.id}`} type="date" className={input} value={fills[r.id]?.on ?? ''}
                onChange={(e) => setFills({ ...fills, [r.id]: { ...(fills[r.id] ?? { qty: '', price: '', on: '' }), on: e.target.value } })} />
              <button type="button" className={button} disabled={busy || !(Number(fills[r.id]?.qty) > 0 && Number(fills[r.id]?.price) > 0)} onClick={() => void report(r.id)}>Report trade</button></span>}
            {r.executed_on && <span className={cn('text-2xs', r.late ? 'text-red' : 'text-text-tertiary')}>traded {r.executed_qty} @ {r.executed_price} on {r.executed_on}{r.late ? ' (late)' : ''}</span>}
          </div>)}
        </div>

        {queue && <div className="bg-surface-1 border border-border p-2">
          <div className={cn(label, 'mb-1')}>Compliance queue ({queue.filter((r) => r.status === 'pending').length} pending)</div>
          {!queue.length && <div className="text-xs text-text-tertiary">No requests.</div>}
          {queue.map((r) => <div key={r.id} className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs border-t border-border-subtle">
            <span className="text-text-tertiary w-20">{r.requested_at.slice(0, 10)}</span><span className="w-20">{r.username}</span>
            <span className="font-mono w-16">{r.symbol}</span><span>{r.side} {r.quantity}</span><span className={TONE[r.status]}>{r.status}</span>
            {[...r.flags, ...(r.compliance_flags ?? [])].map((f) => <span key={f} className="text-2xs text-amber">{f}</span>)}
            {r.executed_on && <span className={cn('text-2xs', r.late ? 'text-red' : 'text-text-tertiary')}>traded {r.executed_on}{r.late ? ' (late)' : ''}</span>}
            {r.status === 'pending' && <span className="ml-auto flex gap-1">
              <input aria-label={`Note on #${r.id}`} className={cn(input, 'w-56')} placeholder="Note (needed to deny)" value={notes[r.id] ?? ''}
                onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} />
              <button type="button" className={button} disabled={busy} onClick={() => void decide(r.id, true)}>Approve</button>
              <button type="button" className={button} disabled={busy || !(notes[r.id] ?? '').trim()} onClick={() => void decide(r.id, false)}>Deny</button></span>}
          </div>)}
        </div>}
      </div>
    </section>
  );
}
