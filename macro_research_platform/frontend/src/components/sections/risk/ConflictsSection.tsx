/**
 * Conflicts & Gifts — the conflicts-of-interest register (raise one; compliance records how it is managed, who owns it
 * and when it is next reviewed) and the gifts & hospitality log (above the approval level, or past a counterparty's
 * yearly limit, compliance approves). Staff see their own entries; compliance sees everything and never decides its own.
 * Backend: /api/v1/compliance/conflicts, /api/v1/compliance/gifts (api/conflicts.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Conflict = { id: number; title: string; category: string; category_label: string; parties: string; description: string;
  status: 'open' | 'managed' | 'closed'; controls: string | null; owner: string | null; next_review: string | null; raised_by: string;
  reviewed_by: string | null; closed_note: string | null; overdue: boolean };
type Gift = { id: number; on_date: string; direction: string; kind: string; counterparty: string; description: string; value: number;
  status: 'recorded' | 'pending' | 'approved' | 'declined'; reason: string | null; recorded_by: string; decided_by: string | null; decision_note: string | null };
type Overview = { conflicts: Conflict[]; gifts: Gift[]; categories: Record<string, string>; compliance: boolean;
  policy: { review_months: number; approval_level: number; annual_limit: number };
  summary: { open: number; managed: number; overdue: number; gifts_pending: number } };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const amt = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const STATUS: Record<string, string> = { open: 'text-amber', managed: 'text-green', closed: 'text-text-tertiary', pending: 'text-amber',
  recorded: 'text-text-secondary', approved: 'text-green', declined: 'text-red' };
const inYear = () => { const d = new Date(); d.setMonth(d.getMonth() + 12); return d.toISOString().slice(0, 10); };
const NEW_C = { title: '', category: 'other', parties: '', description: '' };
const NEW_G = { on_date: '', direction: 'received', kind: 'hospitality', counterparty: '', description: '', value: '' };

export function ConflictsSection() {
  const { user } = useAuth();
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [nc, setNc] = useState(NEW_C);
  const [ng, setNg] = useState(NEW_G);
  const [as, setAs] = useState<Record<number, { controls: string; owner: string; next_review: string }>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const load = useCallback(() => apiCall<Overview>('/api/v1/compliance/conflicts').then((r) => { setD(r); setErr(null); })
    .catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const raise = () => run(async () => {
    const k = await apiCall<Conflict>('/api/v1/compliance/conflicts', 'POST', { ...nc, title: nc.title.trim() });
    setNc(NEW_C); return `Conflict #${k.id} raised — compliance assesses it.`;
  });
  const assess = (k: Conflict) => run(async () => {
    const v = as[k.id] ?? { controls: k.controls ?? '', owner: k.owner ?? user?.username ?? '', next_review: inYear() };
    await apiCall(`/api/v1/compliance/conflicts/${k.id}/assess`, 'POST', v); return `Conflict #${k.id}: managed, next review ${v.next_review}.`;
  });
  const close = (k: Conflict) => run(async () => {
    await apiCall(`/api/v1/compliance/conflicts/${k.id}/close`, 'POST', { note: (notes[`c${k.id}`] ?? '').trim() }); return `Conflict #${k.id} closed.`;
  });
  const logGift = () => run(async () => {
    const g = await apiCall<Gift>('/api/v1/compliance/gifts', 'POST', { ...ng, value: Number(ng.value) });
    setNg(NEW_G); return g.status === 'pending' ? `Logged — needs compliance approval (${g.reason}).` : 'Logged.';
  });
  const decide = (g: Gift, ok: boolean) => run(async () => {
    await apiCall(`/api/v1/compliance/gifts/${g.id}/${ok ? 'approve' : 'decline'}`, 'POST', { note: (notes[`g${g.id}`] ?? '').trim() });
    return `#${g.id} ${ok ? 'approved' : 'declined'}.`;
  });
  return (
    <section id="conflicts" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Conflicts &amp; Gifts</h2>
        <span className="text-2xs text-text-tertiary ml-2">Conflicts of interest and how each is managed; gifts and hospitality</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        <div className="flex flex-wrap gap-4 text-2xs mb-2">
          <span>{d.compliance ? 'All entries' : 'Your entries'}</span>
          <span className={cn(d.summary.open > 0 && 'text-amber')}>{d.summary.open} conflict(s) awaiting assessment</span>
          <span>{d.summary.managed} managed</span>
          <span className={cn(d.summary.overdue > 0 && 'text-red')}>{d.summary.overdue} review(s) overdue</span>
          <span className={cn(d.summary.gifts_pending > 0 && 'text-amber')}>{d.summary.gifts_pending} gift(s) awaiting approval</span>
        </div>
        <div className="text-2xs uppercase tracking-wider text-text-tertiary">Conflicts register</div>
        {!d.conflicts.length ? <div className="text-xs text-text-tertiary">No conflicts recorded.</div> :
          <div className="space-y-1">{d.conflicts.map((k) => {
            const v = as[k.id] ?? { controls: k.controls ?? '', owner: k.owner ?? user?.username ?? '', next_review: inYear() };
            const mine = k.raised_by === user?.username;
            return <div key={k.id} className="border border-border-subtle p-2 text-xs">
              <div className="flex flex-wrap gap-2 items-baseline"><span className="font-mono text-text-tertiary">#{k.id}</span><b>{k.title}</b>
                <span className="text-text-tertiary">{k.category_label}</span><span className={cn('uppercase text-2xs', STATUS[k.status])}>{k.status}</span>
                {k.overdue && <span className="text-2xs text-red">review overdue ({k.next_review})</span>}</div>
              <div className="text-text-secondary">{k.parties} — {k.description}</div>
              {k.controls && <div className="text-2xs">Managed by: {k.controls} · owner {k.owner}{k.next_review ? ` · next review ${k.next_review}` : ''}</div>}
              {k.closed_note && <div className="text-2xs text-text-tertiary">Closed: {k.closed_note}</div>}
              <div className="text-2xs text-text-tertiary">raised by {k.raised_by}{k.reviewed_by ? ` · assessed by ${k.reviewed_by}` : ''}</div>
              {d.compliance && !mine && k.status !== 'closed' && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <input aria-label={`Controls for conflict ${k.id}`} className={cn(input, 'w-72')} placeholder="How it is managed (controls)"
                  value={v.controls} onChange={(e) => setAs({ ...as, [k.id]: { ...v, controls: e.target.value } })} />
                <input aria-label={`Owner of conflict ${k.id}`} className={cn(input, 'w-24')} placeholder="Owner" value={v.owner}
                  onChange={(e) => setAs({ ...as, [k.id]: { ...v, owner: e.target.value } })} />
                <input aria-label={`Next review of conflict ${k.id}`} type="date" className={input} value={v.next_review}
                  onChange={(e) => setAs({ ...as, [k.id]: { ...v, next_review: e.target.value } })} />
                <button type="button" className={button} disabled={busy || !v.controls.trim() || !v.owner.trim()} onClick={() => void assess(k)}>
                  {k.status === 'open' ? 'Assess' : 'Record review'}</button>
                <input aria-label={`Reason to close conflict ${k.id}`} className={cn(input, 'w-48')} placeholder="Why it no longer exists"
                  value={notes[`c${k.id}`] ?? ''} onChange={(e) => setNotes({ ...notes, [`c${k.id}`]: e.target.value })} />
                <button type="button" className={button} disabled={busy || !(notes[`c${k.id}`] ?? '').trim()} onClick={() => void close(k)}>Close</button>
              </div>}
            </div>;
          })}</div>}
        <div className="mt-1 flex flex-wrap gap-1 items-center">
          <input aria-label="Conflict title" className={cn(input, 'w-56')} placeholder="New conflict: short title" value={nc.title} onChange={(e) => setNc({ ...nc, title: e.target.value })} />
          <select aria-label="Conflict category" className={input} value={nc.category} onChange={(e) => setNc({ ...nc, category: e.target.value })}>
            {Object.entries(d.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <input aria-label="Parties involved" className={cn(input, 'w-40')} placeholder="Who is involved" value={nc.parties} onChange={(e) => setNc({ ...nc, parties: e.target.value })} />
          <input aria-label="Conflict description" className={cn(input, 'w-64')} placeholder="What the conflict is" value={nc.description} onChange={(e) => setNc({ ...nc, description: e.target.value })} />
          <button type="button" className={button} disabled={busy || !nc.title.trim() || !nc.parties.trim() || !nc.description.trim()} onClick={() => void raise()}>Raise</button>
        </div>

        <div className="text-2xs uppercase tracking-wider text-text-tertiary mt-3">Gifts &amp; hospitality</div>
        {!d.gifts.length ? <div className="text-xs text-text-tertiary">Nothing logged.</div> :
          <table className="w-full text-xs"><tbody>{d.gifts.map((g) => <tr key={g.id} className="border-t border-border-subtle align-top">
            <td className="font-mono text-text-tertiary">#{g.id}</td><td>{g.on_date}</td><td>{g.direction} {g.kind}</td><td>{g.counterparty}</td>
            <td className="text-text-secondary">{g.description}{g.reason ? <div className="text-2xs text-amber">{g.reason}</div> : null}
              {g.decision_note ? <div className="text-2xs text-text-tertiary">{g.decided_by}: {g.decision_note}</div> : null}</td>
            <td className="text-right font-mono">{amt(g.value)}</td><td className={cn('uppercase text-2xs', STATUS[g.status])}>{g.status}</td>
            <td>{d.compliance && g.status === 'pending' && g.recorded_by !== user?.username && <span className="flex gap-1">
              <input aria-label={`Decision note for ${g.id}`} className={cn(input, 'w-32')} placeholder="Note" value={notes[`g${g.id}`] ?? ''}
                onChange={(e) => setNotes({ ...notes, [`g${g.id}`]: e.target.value })} />
              <button type="button" className={button} disabled={busy} onClick={() => void decide(g, true)}>Approve</button>
              <button type="button" className={button} disabled={busy || !(notes[`g${g.id}`] ?? '').trim()} onClick={() => void decide(g, false)}>Decline</button></span>}</td>
          </tr>)}</tbody></table>}
        <div className="mt-1 flex flex-wrap gap-1 items-center">
          <input aria-label="Gift date" type="date" className={input} value={ng.on_date} onChange={(e) => setNg({ ...ng, on_date: e.target.value })} />
          <select aria-label="Gift direction" className={input} value={ng.direction} onChange={(e) => setNg({ ...ng, direction: e.target.value })}>
            <option value="received">Received</option><option value="given">Given</option></select>
          <select aria-label="Gift kind" className={input} value={ng.kind} onChange={(e) => setNg({ ...ng, kind: e.target.value })}>
            <option value="hospitality">Hospitality</option><option value="gift">Gift</option></select>
          <input aria-label="Counterparty" className={cn(input, 'w-36')} placeholder="From / to" value={ng.counterparty} onChange={(e) => setNg({ ...ng, counterparty: e.target.value })} />
          <input aria-label="Gift description" className={cn(input, 'w-48')} placeholder="What it was" value={ng.description} onChange={(e) => setNg({ ...ng, description: e.target.value })} />
          <input aria-label="Gift value" inputMode="decimal" className={cn(input, 'w-24')} placeholder="Value" value={ng.value} onChange={(e) => setNg({ ...ng, value: e.target.value })} />
          <button type="button" className={button} disabled={busy || !ng.on_date || !ng.counterparty.trim() || !ng.description.trim() || ng.value.trim() === '' || Number.isNaN(Number(ng.value))}
            onClick={() => void logGift()}>Log</button>
        </div>
        <p className="text-2xs text-text-tertiary mt-2">Raise any situation where the firm&apos;s, a colleague&apos;s or an investor&apos;s interests could conflict.
          Compliance records how each is managed and reviews it at least every {d.policy.review_months} months. Log every gift or hospitality given or
          received; above {d.policy.approval_level} — or past {d.policy.annual_limit} from one counterparty in a year — compliance approves it first or it is returned.</p>
      </>}
    </section>
  );
}
