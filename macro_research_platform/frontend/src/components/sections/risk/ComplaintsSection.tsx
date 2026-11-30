/**
 * Complaints — the investor complaints register: each complaint recorded, acknowledged within 5 business days and
 * answered with a final response within 8 weeks, with its outcome, redress and root cause. PM and compliance only
 * (complaints name investors); compliance acknowledges and closes. Backend: /api/v1/compliance/complaints (api/complaints.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Complaint = { id: number; received_on: string; complainant: string; investor_id: number | null; channel: string; category: string;
  category_label: string; summary: string; status: 'received' | 'acknowledged' | 'closed'; recorded_by: string; acknowledged_on: string | null;
  handler: string | null; final_response_on: string | null; outcome: string | null; redress: number | null; response: string | null;
  root_cause: string | null; ack_due: string; final_due: string; flags: string[] };
type Overview = { complaints: Complaint[]; channels: string[]; categories: Record<string, string>; outcomes: string[]; compliance: boolean;
  policy: { ack_business_days: number; final_days: number };
  summary: { open: number; awaiting_ack: number; flagged: number; count_ytd: number; upheld_ytd: number; redress_ytd: number } };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const today = () => new Date().toISOString().slice(0, 10);
const OUTCOME: Record<string, string> = { upheld: 'Upheld', partly_upheld: 'Partly upheld', rejected: 'Rejected' };
const NEW = { received_on: '', complainant: '', channel: 'email', category: 'service', summary: '' };

export function ComplaintsSection() {
  const { user } = useAuth();
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [denied, setDenied] = useState(false);
  const [nc, setNc] = useState(NEW);
  const [ack, setAck] = useState<Record<number, { on: string; handler: string }>>({});
  const [cl, setCl] = useState<Record<number, { on: string; outcome: string; response: string; root: string; redress: string }>>({});
  const load = useCallback(() => apiCall<Overview>('/api/v1/compliance/complaints').then((r) => { setD(r); setErr(null); }).catch((e) => {
    const m = errorMessage(e);
    if (/cannot do this|read-only|forbidden/i.test(m)) setDenied(true); else setErr(m);
  }), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const record = () => run(async () => {
    const k = await apiCall<Complaint>('/api/v1/compliance/complaints', 'POST', { ...nc, complainant: nc.complainant.trim(), summary: nc.summary.trim() });
    setNc(NEW); return `Complaint #${k.id} recorded — acknowledge it by ${k.ack_due}.`;
  });
  const acknowledge = (k: Complaint) => run(async () => {
    const v = ack[k.id] ?? { on: today(), handler: user?.username ?? '' };
    await apiCall(`/api/v1/compliance/complaints/${k.id}/acknowledge`, 'POST', { acknowledged_on: v.on, handler: v.handler.trim() });
    return `Complaint #${k.id} acknowledged.`;
  });
  const close = (k: Complaint) => run(async () => {
    const v = cl[k.id] ?? { on: today(), outcome: 'upheld', response: '', root: '', redress: '' };
    await apiCall(`/api/v1/compliance/complaints/${k.id}/close`, 'POST', { final_response_on: v.on, outcome: v.outcome, response: v.response.trim(),
      root_cause: v.root.trim(), redress: v.redress.trim() ? Number(v.redress) : null });
    return `Complaint #${k.id} closed.`;
  });
  return (
    <section id="complaints" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Complaints</h2>
        <span className="text-2xs text-text-tertiary ml-2">Investor complaints — acknowledged, answered within eight weeks, outcome recorded</span></div>
      {denied && <div className="text-xs text-text-tertiary">Only the PM and compliance see the complaints register.</div>}
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        <div className="flex flex-wrap gap-4 text-2xs mb-2">
          <span>This year: <b>{d.summary.count_ytd}</b> complaint(s), {d.summary.upheld_ytd} upheld in whole or part, redress {d.summary.redress_ytd.toLocaleString()}</span>
          <span className={cn(d.summary.awaiting_ack > 0 && 'text-amber')}>{d.summary.awaiting_ack} to acknowledge</span>
          <span className={cn(d.summary.flagged > 0 && 'text-red')}>{d.summary.flagged} overdue</span>
          <span>{d.summary.open} open</span>
        </div>
        {!d.complaints.length ? <div className="text-xs text-text-tertiary">No complaints recorded.</div> :
          <div className="space-y-1">{d.complaints.map((k) => {
            const a = ack[k.id] ?? { on: today(), handler: user?.username ?? '' };
            const v = cl[k.id] ?? { on: today(), outcome: 'upheld', response: '', root: '', redress: '' };
            return <div key={k.id} className="border border-border-subtle p-2 text-xs">
              <div className="flex flex-wrap gap-2 items-baseline"><span className="font-mono text-text-tertiary">#{k.id}</span><b>{k.complainant}</b>
                <span className="text-text-tertiary">{k.category_label} · {k.channel}</span><span className="uppercase text-2xs">{k.status}</span>
                {k.outcome && <span className="text-2xs">{OUTCOME[k.outcome]}{k.redress ? `, redress ${k.redress.toLocaleString()}` : ''}</span>}
                {k.flags.map((f) => <span key={f} className="text-2xs text-red">{f}</span>)}</div>
              <div className="text-text-secondary">{k.summary}</div>
              <div className="text-2xs text-text-tertiary">received {k.received_on} · recorded by {k.recorded_by}
                {k.acknowledged_on ? ` · acknowledged ${k.acknowledged_on}, handled by ${k.handler}` : ` · acknowledge by ${k.ack_due}`}
                {k.status !== 'closed' ? ` · final response by ${k.final_due}` : ` · final response ${k.final_response_on}`}</div>
              {k.response && <div className="text-2xs">Response: {k.response} · root cause: {k.root_cause}</div>}
              {d.compliance && k.status === 'received' && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <input aria-label={`Acknowledged on for complaint ${k.id}`} type="date" className={input} value={a.on} max={today()}
                  onChange={(e) => setAck({ ...ack, [k.id]: { ...a, on: e.target.value } })} />
                <input aria-label={`Handler for complaint ${k.id}`} className={cn(input, 'w-28')} placeholder="Handled by" value={a.handler}
                  onChange={(e) => setAck({ ...ack, [k.id]: { ...a, handler: e.target.value } })} />
                <button type="button" className={button} disabled={busy || !a.handler.trim()} onClick={() => void acknowledge(k)}>Acknowledge</button>
              </div>}
              {d.compliance && k.status === 'acknowledged' && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <input aria-label={`Final response date for complaint ${k.id}`} type="date" className={input} value={v.on} max={today()}
                  onChange={(e) => setCl({ ...cl, [k.id]: { ...v, on: e.target.value } })} />
                <select aria-label={`Outcome of complaint ${k.id}`} className={input} value={v.outcome} onChange={(e) => setCl({ ...cl, [k.id]: { ...v, outcome: e.target.value } })}>
                  {d.outcomes.map((o) => <option key={o} value={o}>{OUTCOME[o] ?? o}</option>)}</select>
                <input aria-label={`Redress for complaint ${k.id}`} inputMode="decimal" className={cn(input, 'w-24')} placeholder="Redress" value={v.redress}
                  disabled={v.outcome === 'rejected'} onChange={(e) => setCl({ ...cl, [k.id]: { ...v, redress: e.target.value } })} />
                <input aria-label={`Response for complaint ${k.id}`} className={cn(input, 'w-56')} placeholder="Summary of the final response" value={v.response}
                  onChange={(e) => setCl({ ...cl, [k.id]: { ...v, response: e.target.value } })} />
                <input aria-label={`Root cause for complaint ${k.id}`} className={cn(input, 'w-48')} placeholder="Root cause" value={v.root}
                  onChange={(e) => setCl({ ...cl, [k.id]: { ...v, root: e.target.value } })} />
                <button type="button" className={button} disabled={busy || !v.response.trim() || !v.root.trim()} onClick={() => void close(k)}>Close</button>
              </div>}
            </div>;
          })}</div>}
        <div className="mt-2 flex flex-wrap gap-1 items-center">
          <input aria-label="Complaint received on" type="date" className={input} value={nc.received_on} max={today()} onChange={(e) => setNc({ ...nc, received_on: e.target.value })} />
          <input aria-label="Complainant" className={cn(input, 'w-40')} placeholder="Who complained" value={nc.complainant} onChange={(e) => setNc({ ...nc, complainant: e.target.value })} />
          <select aria-label="Complaint channel" className={input} value={nc.channel} onChange={(e) => setNc({ ...nc, channel: e.target.value })}>
            {d.channels.map((c) => <option key={c} value={c}>{c}</option>)}</select>
          <select aria-label="Complaint category" className={input} value={nc.category} onChange={(e) => setNc({ ...nc, category: e.target.value })}>
            {Object.entries(d.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <input aria-label="Complaint summary" className={cn(input, 'w-72')} placeholder="What the complaint is about" value={nc.summary} onChange={(e) => setNc({ ...nc, summary: e.target.value })} />
          <button type="button" className={button} disabled={busy || !nc.received_on || !nc.complainant.trim() || !nc.summary.trim()} onClick={() => void record()}>Record complaint</button>
        </div>
        <p className="text-2xs text-text-tertiary mt-2">Record every complaint the day it arrives. Compliance acknowledges it within {d.policy.ack_business_days} business days and
          sends the final response within {d.policy.final_days / 7} weeks, recording the outcome, any redress and the root cause.</p>
      </>}
    </section>
  );
}
