/**
 * Expert Calls — log each expert-network or channel-check call: who, through which network, the companies discussed,
 * who attended, and whether you may have received material non-public information. "Yes" or "unsure" restricts every
 * company discussed at once and tells compliance. Compliance reviews every call (never their own).
 * Backend: /api/v1/compliance/expert-calls (api/expert_calls.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { splitSymbols } from './RestrictedList.lib';
import type { Call } from './Ethics.lib';

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const label = 'text-2xs uppercase tracking-wider text-text-tertiary';
const EMPTY = { held_on: new Date().toISOString().slice(0, 10), network: '', expert_role: '', expert_employer: '', employer_status: 'former',
  symbols: '', topic: '', attendees: '', chaperone: '', reminder_given: false, mnpi: '', notes: '' };

export function ExpertCallsSection() {
  const [d, setD] = useState<{ calls: Call[]; compliance: boolean; reminder: string } | null>(null);
  const [f, setF] = useState(EMPTY);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => apiCall<{ calls: Call[]; compliance: boolean; reminder: string }>('/api/v1/compliance/expert-calls').then(setD).catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const logCall = () => run(async () => {
    const r = await apiCall<Call & { restricted_count?: number }>('/api/v1/compliance/expert-calls', 'POST', {
      ...f, symbols: splitSymbols(f.symbols), attendees: f.attendees.split(',').map((x) => x.trim()).filter(Boolean), chaperone: f.chaperone || null });
    setF({ ...EMPTY });
    return r.restricted.length ? `Logged. ${r.restricted.join(', ')} ${r.restricted.length > 1 ? 'are' : 'is'} now restricted and compliance has been told.` : 'Logged.';
  });
  return (
    <section id="expert-calls" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Expert Calls</h2>
        <span className="text-2xs text-text-tertiary ml-2">Log every expert-network call — and say if you may have heard inside information</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      <div className="space-y-3">
        <div className="bg-surface-1 border border-border p-2 space-y-2 text-xs">
          <div className={label}>Log a call</div>
          <div className="flex flex-wrap gap-2">
            <input aria-label="Date held" type="date" className={input} value={f.held_on} onChange={(e) => setF({ ...f, held_on: e.target.value })} />
            <input aria-label="Network" className={cn(input, 'w-28')} placeholder="Network (GLG …)" value={f.network} onChange={(e) => setF({ ...f, network: e.target.value })} />
            <input aria-label="Expert role" className={cn(input, 'w-56')} placeholder="Expert's role" value={f.expert_role} onChange={(e) => setF({ ...f, expert_role: e.target.value })} />
            <input aria-label="Employer" className={cn(input, 'w-40')} placeholder="Employer" value={f.expert_employer} onChange={(e) => setF({ ...f, expert_employer: e.target.value })} />
            <select aria-label="Works there" className={input} value={f.employer_status} onChange={(e) => setF({ ...f, employer_status: e.target.value })}>
              <option value="former">used to work there</option><option value="current">works there now</option><option value="none">no employer link</option></select>
          </div>
          <div className="flex flex-wrap gap-2">
            <input aria-label="Companies discussed" className={cn(input, 'w-56')} placeholder="Companies discussed (symbols)" value={f.symbols} onChange={(e) => setF({ ...f, symbols: e.target.value })} />
            <input aria-label="Topic" className={cn(input, 'flex-1 min-w-40')} placeholder="Topic" value={f.topic} onChange={(e) => setF({ ...f, topic: e.target.value })} />
            <input aria-label="Attendees" className={cn(input, 'w-40')} placeholder="Attendees (comma-separated)" value={f.attendees} onChange={(e) => setF({ ...f, attendees: e.target.value })} />
            <input aria-label="Chaperone" className={cn(input, 'w-36')} placeholder="Compliance chaperone" value={f.chaperone} onChange={(e) => setF({ ...f, chaperone: e.target.value })} />
          </div>
          <textarea aria-label="Notes" className={cn(input, 'w-full')} rows={3} placeholder="What was discussed" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
          <label className="flex gap-2 items-start"><input type="checkbox" className="mt-0.5" checked={f.reminder_given} onChange={(e) => setF({ ...f, reminder_given: e.target.checked })} />
            <span className="text-text-secondary">{d?.reminder}</span></label>
          <div className="flex flex-wrap gap-2 items-center">
            <span>Did you receive material non-public information?</span>
            {(['no', 'unsure', 'yes'] as const).map((v) => <label key={v} className="flex gap-1 items-center"><input type="radio" name="mnpi" checked={f.mnpi === v} onChange={() => setF({ ...f, mnpi: v })} />{v}</label>)}
            <button type="button" className={cn(button, 'ml-auto')} disabled={busy || !f.mnpi || !f.reminder_given} onClick={() => void logCall()}>Log the call</button>
          </div>
          {f.mnpi && f.mnpi !== 'no' && <p className="text-2xs text-amber">Every company named above goes on the restricted list now, and compliance is told.</p>}
        </div>

        <div className="bg-surface-1 border border-border p-2">
          <div className={cn(label, 'mb-1')}>{d?.compliance ? 'All calls' : 'Your calls'}</div>
          {d && !d.calls.length && <div className="text-xs text-text-tertiary">None logged.</div>}
          {d?.calls.map((c) => <div key={c.id} className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs border-t border-border-subtle">
            <span className="w-20 text-text-tertiary">{c.held_on}</span>{d.compliance && <span className="w-20">{c.analyst}</span>}
            <span>{c.expert_role}{c.expert_employer ? `, ${c.expert_employer} (${c.employer_status})` : ''}</span>
            <span className="font-mono">{c.symbols.join(' ')}</span>
            <span className={c.mnpi === 'no' ? 'text-text-tertiary' : 'text-red'}>MNPI {c.mnpi}</span>
            {!!c.restricted.length && <span className="text-2xs text-red">restricted {c.restricted.join(', ')}</span>}
            {c.flags?.map((x) => <span key={x} className="text-2xs text-amber">{x}</span>)}
            {c.reviewed_by ? <span className="text-2xs text-green ml-auto">reviewed by {c.reviewed_by}</span>
              : d.compliance ? <span className="ml-auto flex gap-1">
                <input aria-label={`Review note for call ${c.id}`} className={cn(input, 'w-56')} placeholder={c.flags?.length ? 'What was done about the flags' : 'Note (optional)'}
                  value={notes[c.id] ?? ''} onChange={(e) => setNotes({ ...notes, [c.id]: e.target.value })} />
                <button type="button" className={button} disabled={busy || (!!c.flags?.length && !(notes[c.id] ?? '').trim())}
                  onClick={() => void run(async () => { await apiCall(`/api/v1/compliance/expert-calls/${c.id}/review`, 'POST', { note: notes[c.id] ?? '' }); return 'Reviewed.'; })}>Review</button></span>
                : <span className="text-2xs text-text-tertiary ml-auto">awaiting compliance review</span>}
          </div>)}
        </div>
      </div>
    </section>
  );
}
