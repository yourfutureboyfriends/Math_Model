/**
 * Trade Errors — the fund's log of trading mistakes: what happened, the cost (a loss positive, a gain negative), who
 * bears it and whether the fund has been made whole. Anyone on the team reports; compliance reviews (never the
 * reporter) and closes; an error a manager or broker owes for can't close until the payment to the fund is recorded.
 * Backend: /api/v1/trade-errors* (api/trade_errors.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type TradeError = { id: number; trade_date: string; symbol: string | null; order_id: number | null; kind: string; kind_label: string;
  cause: string; cause_label: string; description: string; correction: string | null; cost: number; confirmed_cost: number | null;
  status: 'reported' | 'reviewed' | 'closed'; reported_by: string; reviewed_by: string | null; bearer: string | null;
  bearer_label: string | null; review_note: string | null; reimbursed: number | null; owed_to_fund: number | null;
  outstanding: number | null; late: boolean; overdue: boolean; open_days: number | null };
type Overview = { errors: TradeError[]; kinds: Record<string, string>; causes: Record<string, string>; bearers: Record<string, string>;
  policy: { report_days: number; open_days: number };
  summary: { open: number; awaiting_review: number; overdue: number; late_reports: number; count_ytd: number; losses_ytd: number;
    gains_ytd: number; owed_to_fund: number } };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const amt = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const today = () => new Date().toISOString().slice(0, 10);
const EMPTY = { trade_date: '', kind: 'wrong_side', cause: 'human', symbol: '', order_id: '', cost: '', description: '', correction: '' };

export function TradeErrorsSection() {
  const { user } = useAuth();
  const compliance = user?.role === 'risk' || user?.role === 'admin';
  const canPay = compliance || user?.role === 'pm';
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState(EMPTY);
  const [rev, setRev] = useState<Record<number, { bearer: string; note: string; cost: string }>>({});
  const [pay, setPay] = useState<Record<number, { amount: string; ref: string }>>({});
  const load = useCallback(() => apiCall<Overview>('/api/v1/trade-errors').then((r) => { setD(r); setErr(null); })
    .catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const report = () => run(async () => {
    const r = await apiCall<TradeError>('/api/v1/trade-errors', 'POST', { trade_date: f.trade_date, kind: f.kind, cause: f.cause,
      description: f.description.trim(), cost: Number(f.cost), symbol: f.symbol.trim() || null,
      order_id: f.order_id.trim() ? Number(f.order_id) : null, correction: f.correction.trim() });
    setF(EMPTY); return `Trade error #${r.id} reported — compliance reviews it.`;
  });
  const review = (e: TradeError) => run(async () => {
    const v = rev[e.id] ?? { bearer: 'manager', note: '', cost: '' };
    await apiCall(`/api/v1/trade-errors/${e.id}/review`, 'POST', { bearer: v.bearer, note: v.note.trim(),
      confirmed_cost: v.cost.trim() ? Number(v.cost) : null });
    return `#${e.id} reviewed.`;
  });
  const reimburse = (e: TradeError) => run(async () => {
    const v = pay[e.id] ?? { amount: '', ref: '' };
    await apiCall(`/api/v1/trade-errors/${e.id}/reimbursement`, 'POST', { amount: Number(v.amount), paid_on: today(), reference: v.ref.trim() });
    return `#${e.id}: payment to the fund recorded.`;
  });
  const close = (e: TradeError) => run(async () => { await apiCall(`/api/v1/trade-errors/${e.id}/close`, 'POST'); return `#${e.id} closed.`; });
  const s = d?.summary;
  return (
    <section id="trade-errors" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Trade Errors</h2>
        <span className="text-2xs text-text-tertiary ml-2">Trading mistakes, their cost and who makes the fund whole</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && s && <>
        <div className="flex flex-wrap gap-4 text-2xs mb-2">
          <span>This year: <b>{s.count_ytd}</b> errors</span>
          <span>losses <b className="font-mono">{amt(s.losses_ytd)}</b></span>
          <span>gains kept by the fund <b className="font-mono">{amt(s.gains_ytd)}</b></span>
          <span className={cn(s.owed_to_fund > 0 && 'text-amber')}>owed to the fund <b className="font-mono">{amt(s.owed_to_fund)}</b></span>
          <span className={cn(s.awaiting_review > 0 && 'text-amber')}>{s.awaiting_review} awaiting review</span>
          <span className={cn(s.overdue > 0 && 'text-red')}>{s.overdue} open over {d.policy.open_days} days</span>
          <span className={cn(s.late_reports > 0 && 'text-amber')}>{s.late_reports} reported late</span>
        </div>
        {!d.errors.length ? <div className="text-xs text-text-tertiary">No trade errors recorded.</div> :
          <div className="space-y-2">{d.errors.map((e) => {
            const r = rev[e.id] ?? { bearer: 'manager', note: '', cost: '' };
            const p = pay[e.id] ?? { amount: e.outstanding ? String(e.outstanding) : '', ref: '' };
            return <div key={e.id} className="border border-border-subtle p-2 text-xs">
              <div className="flex flex-wrap gap-2 items-baseline">
                <span className="font-mono text-text-tertiary">#{e.id}</span><span>{e.trade_date}</span>
                <span>{e.kind_label}</span>{e.symbol && <span className="font-mono">{e.symbol}</span>}
                {e.order_id != null && <span className="text-text-tertiary">order #{e.order_id}</span>}
                <span className="text-text-tertiary">{e.cause_label}</span>
                <span className={cn('font-mono', (e.confirmed_cost ?? e.cost) > 0 ? 'text-red' : 'text-green')}>
                  {(e.confirmed_cost ?? e.cost) > 0 ? 'loss' : (e.confirmed_cost ?? e.cost) < 0 ? 'gain' : 'no cost'} {amt(Math.abs(e.confirmed_cost ?? e.cost))}</span>
                <span className="uppercase text-2xs border border-border px-1">{e.status}</span>
                {e.late && <span className="text-2xs text-amber">reported late</span>}
                {e.overdue && <span className="text-2xs text-red">open {e.open_days} days</span>}
              </div>
              <div className="text-text-secondary mt-0.5">{e.description}{e.correction ? ` — corrected: ${e.correction}` : ''}</div>
              <div className="text-2xs text-text-tertiary">reported by {e.reported_by}
                {e.reviewed_by ? ` · reviewed by ${e.reviewed_by}: ${e.bearer_label} — ${e.review_note}` : ''}
                {e.owed_to_fund ? ` · owed ${amt(e.owed_to_fund)}, paid ${amt(e.reimbursed ?? 0)}` : ''}</div>
              {e.status === 'reported' && compliance && e.reported_by !== user?.username && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <select aria-label={`Who bears error ${e.id}`} className={input} value={r.bearer} onChange={(x) => setRev({ ...rev, [e.id]: { ...r, bearer: x.target.value } })}>
                  {Object.entries(d.bearers).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
                <input aria-label={`Confirmed cost of error ${e.id}`} inputMode="decimal" className={cn(input, 'w-28')} placeholder={`Cost (${amt(e.cost)})`}
                  value={r.cost} onChange={(x) => setRev({ ...rev, [e.id]: { ...r, cost: x.target.value } })} />
                <input aria-label={`Review note for error ${e.id}`} className={cn(input, 'w-64')} placeholder="Reason for the decision"
                  value={r.note} onChange={(x) => setRev({ ...rev, [e.id]: { ...r, note: x.target.value } })} />
                <button type="button" className={button} disabled={busy || !r.note.trim()} onClick={() => void review(e)}>Review</button>
              </div>}
              {e.status === 'reported' && !compliance && <div className="text-2xs text-amber mt-1">Waiting for compliance to review.</div>}
              {e.status === 'reviewed' && !!e.outstanding && canPay && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <input aria-label={`Payment for error ${e.id}`} inputMode="decimal" className={cn(input, 'w-28')} value={p.amount}
                  onChange={(x) => setPay({ ...pay, [e.id]: { ...p, amount: x.target.value } })} />
                <input aria-label={`Payment reference for error ${e.id}`} className={cn(input, 'w-40')} placeholder="Payment reference"
                  value={p.ref} onChange={(x) => setPay({ ...pay, [e.id]: { ...p, ref: x.target.value } })} />
                <button type="button" className={button} disabled={busy || !(Number(p.amount) > 0) || !p.ref.trim()} onClick={() => void reimburse(e)}>Record payment to the fund</button>
              </div>}
              {e.status === 'reviewed' && compliance && !e.outstanding &&
                <button type="button" className={cn(button, 'mt-1')} disabled={busy} onClick={() => void close(e)}>Close</button>}
            </div>;
          })}</div>}
        <div className="mt-3 flex flex-wrap gap-1 items-center">
          <input aria-label="Trade date" type="date" className={input} value={f.trade_date} max={today()} onChange={(e) => setF({ ...f, trade_date: e.target.value })} />
          <select aria-label="Error kind" className={input} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
            {Object.entries(d.kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <select aria-label="Root cause" className={input} value={f.cause} onChange={(e) => setF({ ...f, cause: e.target.value })}>
            {Object.entries(d.causes).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <input aria-label="Error symbol" className={cn(input, 'w-24')} placeholder="Symbol" value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value })} />
          <input aria-label="Order number" inputMode="numeric" className={cn(input, 'w-20')} placeholder="Order #" value={f.order_id} onChange={(e) => setF({ ...f, order_id: e.target.value })} />
          <input aria-label="Error cost" inputMode="decimal" className={cn(input, 'w-36')} placeholder="Cost (loss +, gain −)" value={f.cost} onChange={(e) => setF({ ...f, cost: e.target.value })} />
          <input aria-label="What happened" className={cn(input, 'w-64')} placeholder="What happened" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <input aria-label="How it was corrected" className={cn(input, 'w-48')} placeholder="How it was corrected" value={f.correction} onChange={(e) => setF({ ...f, correction: e.target.value })} />
          <button type="button" className={button} disabled={busy || !f.trade_date || !f.description.trim() || f.cost.trim() === '' || Number.isNaN(Number(f.cost))}
            onClick={() => void report()}>Report error</button>
        </div>
        <p className="text-2xs text-text-tertiary mt-2">Report an error within {d.policy.report_days} business day of the trade. Compliance reviews it — never
          the person who reported it — and decides who bears the cost. A loss caused by the manager is reimbursed to the fund before the error
          closes; a gain stays with the fund and is never set against another error&apos;s loss.</p>
      </>}
    </section>
  );
}
