/**
 * Breaches — the compliance breaches register: every breach of a rule, the fund's documents, a limit or a policy is
 * recorded, assessed by compliance (severity, whether the regulator must be told, the remediation and its due date),
 * notified if reportable and closed once put right. Hard-limit breaches from the limit monitor not yet recorded are
 * offered as suggestions. Backend: /api/v1/compliance/breaches (api/breaches.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';
import { fmtPct } from '@/utils/format';

type Breach = { id: number; kind: string; kind_label: string; title: string; description: string; occurred_on: string; discovered_on: string;
  impact: string | null; cost: number | null; cause: string | null; limit_event_id: number | null; status: 'recorded' | 'assessed' | 'closed';
  recorded_by: string; severity: string | null; reportable: boolean | null; reportable_basis: string | null; remediation: string | null;
  remediation_due: string | null; assessed_by: string | null; notified_on: string | null; notification_ref: string | null;
  closing_note: string | null; flags: string[] };
type Suggestion = { id: number; label: string; at: string; value: number | null; hard: number | null; unit: string | null };
type Overview = { breaches: Breach[]; kinds: Record<string, string>; severities: string[]; suggestions: Suggestion[]; compliance: boolean;
  summary: { open: number; awaiting_assessment: number; flagged: number; reportable_ytd: number; count_ytd: number } };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const today = () => new Date().toISOString().slice(0, 10);
const inMonth = () => { const d = new Date(); d.setDate(d.getDate() + 30); return d.toISOString().slice(0, 10); };
const NEW = { kind: 'internal_policy', title: '', description: '', occurred_on: '', discovered_on: '', impact: '', cause: '', limit_event_id: '' };
const fmt = (v: number | null, unit: string | null) => (v == null ? '—' : unit === 'days' ? `${v} days` : fmtPct(v, 1));

export function BreachesSection() {
  const { user } = useAuth();
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [nb, setNb] = useState(NEW);
  const [as, setAs] = useState<Record<number, { severity: string; reportable: boolean; basis: string; remediation: string; remediation_due: string }>>({});
  const [nt, setNt] = useState<Record<number, { on: string; ref: string; close: string }>>({});
  const [re, setRe] = useState<Record<number, boolean>>({});           // breaches being re-assessed
  const load = useCallback(() => apiCall<Overview>('/api/v1/compliance/breaches').then((r) => { setD(r); setErr(null); })
    .catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const record = () => run(async () => {
    const b = await apiCall<Breach>('/api/v1/compliance/breaches', 'POST', { ...nb, title: nb.title.trim(),
      limit_event_id: nb.limit_event_id ? Number(nb.limit_event_id) : null });
    setNb(NEW); return `Breach #${b.id} recorded — compliance assesses it.`;
  });
  const fromSuggestion = (s: Suggestion) => setNb({ ...NEW, kind: 'investment_limit', title: `${s.label} over its hard limit`,
    description: `${s.label} reached ${fmt(s.value, s.unit)} against a hard limit of ${fmt(s.hard, s.unit)}.`,
    occurred_on: s.at.slice(0, 10), discovered_on: s.at.slice(0, 10), limit_event_id: String(s.id) });
  const assess = (b: Breach) => run(async () => {
    const v = as[b.id] ?? { severity: b.severity ?? 'minor', reportable: !!b.reportable, basis: b.reportable_basis ?? '', remediation: b.remediation ?? '',
      remediation_due: b.remediation_due ?? inMonth() };
    await apiCall(`/api/v1/compliance/breaches/${b.id}/assess`, 'POST', v); setRe({ ...re, [b.id]: false });
    return `Breach #${b.id} ${b.status === 'assessed' ? 're-assessed' : 'assessed'}.`;
  });
  const notify = (b: Breach) => run(async () => {
    const v = nt[b.id] ?? { on: today(), ref: '', close: '' };
    await apiCall(`/api/v1/compliance/breaches/${b.id}/notify`, 'POST', { notified_on: v.on || today(), reference: v.ref.trim() });
    return `Breach #${b.id}: notification recorded.`;
  });
  const close = (b: Breach) => run(async () => {
    await apiCall(`/api/v1/compliance/breaches/${b.id}/close`, 'POST', { note: (nt[b.id]?.close ?? '').trim() }); return `Breach #${b.id} closed.`;
  });
  return (
    <section id="breaches" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Breaches</h2>
        <span className="text-2xs text-text-tertiary ml-2">Breaches of rules, fund documents, limits and policies — assessed, reported if required, put right</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        <div className="flex flex-wrap gap-4 text-2xs mb-2">
          <span>This year: <b>{d.summary.count_ytd}</b> breach(es), {d.summary.reportable_ytd} reportable</span>
          <span className={cn(d.summary.awaiting_assessment > 0 && 'text-amber')}>{d.summary.awaiting_assessment} awaiting assessment</span>
          <span className={cn(d.summary.flagged > 0 && 'text-red')}>{d.summary.flagged} need attention</span>
          <span>{d.summary.open} open</span>
        </div>
        {!!d.suggestions.length && <div className="mb-2 border border-amber/40 p-2 text-xs">
          <div className="text-2xs uppercase tracking-wider text-amber">Hard-limit breaches not yet recorded</div>
          {d.suggestions.map((s) => <div key={s.id} className="flex gap-2 items-center"><span>{s.at.slice(0, 10)}</span><span>{s.label}</span>
            <span className="font-mono">{fmt(s.value, s.unit)} vs {fmt(s.hard, s.unit)}</span>
            <button type="button" className={cn(button, 'ml-auto')} onClick={() => fromSuggestion(s)}>Record it</button></div>)}
        </div>}
        {!d.breaches.length ? <div className="text-xs text-text-tertiary">No breaches recorded.</div> :
          <div className="space-y-1">{d.breaches.map((b) => {
            const v = as[b.id] ?? (b.status === 'assessed'
              ? { severity: b.severity ?? 'minor', reportable: !!b.reportable, basis: b.reportable_basis ?? '', remediation: b.remediation ?? '', remediation_due: b.remediation_due ?? inMonth() }
              : { severity: 'minor', reportable: false, basis: '', remediation: '', remediation_due: inMonth() });
            const n = nt[b.id] ?? { on: today(), ref: '', close: '' };
            const mine = b.recorded_by === user?.username;
            return <div key={b.id} className="border border-border-subtle p-2 text-xs">
              <div className="flex flex-wrap gap-2 items-baseline"><span className="font-mono text-text-tertiary">#{b.id}</span><b>{b.title}</b>
                <span className="text-text-tertiary">{b.kind_label}</span><span className="uppercase text-2xs">{b.status}</span>
                {b.severity && <span className={cn('text-2xs', b.severity === 'significant' ? 'text-red' : b.severity === 'material' ? 'text-amber' : 'text-text-secondary')}>{b.severity}</span>}
                {b.reportable && <span className="text-2xs text-red">reportable</span>}
                {b.flags.map((f) => <span key={f} className="text-2xs text-red">{f}</span>)}</div>
              <div className="text-text-secondary">{b.description}{b.impact ? ` Impact: ${b.impact}` : ''}{b.cost ? ` Cost to the fund: ${b.cost.toLocaleString()}` : ''}</div>
              <div className="text-2xs text-text-tertiary">happened {b.occurred_on}, found {b.discovered_on} · recorded by {b.recorded_by}
                {b.limit_event_id ? ` · limit event #${b.limit_event_id}` : ''}{b.cause ? ` · cause: ${b.cause}` : ''}</div>
              {b.assessed_by && <div className="text-2xs">Assessed by {b.assessed_by}: {b.reportable_basis} · remediation: {b.remediation} (due {b.remediation_due})
                {b.notified_on ? ` · regulator notified ${b.notified_on} (${b.notification_ref})` : ''}</div>}
              {b.closing_note && <div className="text-2xs text-text-tertiary">Closed: {b.closing_note}</div>}
              {d.compliance && !mine && (b.status === 'recorded' || (b.status === 'assessed' && re[b.id])) && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <select aria-label={`Severity of breach ${b.id}`} className={input} value={v.severity} onChange={(e) => setAs({ ...as, [b.id]: { ...v, severity: e.target.value } })}>
                  {d.severities.map((s) => <option key={s} value={s}>{s}</option>)}</select>
                <label className="flex items-center gap-1 text-2xs"><input type="checkbox" aria-label={`Breach ${b.id} reportable`} checked={v.reportable}
                  onChange={(e) => setAs({ ...as, [b.id]: { ...v, reportable: e.target.checked } })} />reportable to the regulator</label>
                <input aria-label={`Reportability basis for breach ${b.id}`} className={cn(input, 'w-56')} placeholder="Why it is (or isn't) reportable" value={v.basis}
                  onChange={(e) => setAs({ ...as, [b.id]: { ...v, basis: e.target.value } })} />
                <input aria-label={`Remediation for breach ${b.id}`} className={cn(input, 'w-56')} placeholder="Remediation" value={v.remediation}
                  onChange={(e) => setAs({ ...as, [b.id]: { ...v, remediation: e.target.value } })} />
                <input aria-label={`Remediation due for breach ${b.id}`} type="date" className={input} value={v.remediation_due}
                  onChange={(e) => setAs({ ...as, [b.id]: { ...v, remediation_due: e.target.value } })} />
                <button type="button" className={button} disabled={busy || !v.basis.trim() || !v.remediation.trim()} onClick={() => void assess(b)}>Assess</button>
              </div>}
              {d.compliance && !mine && b.status === 'assessed' && !re[b.id] && <div className="mt-1 flex flex-wrap gap-1 items-center">
                <button type="button" className={button} onClick={() => setRe({ ...re, [b.id]: true })}>Re-assess</button>
                {b.reportable && !b.notified_on && <>
                  <input aria-label={`Notification date for breach ${b.id}`} type="date" className={input} value={n.on} onChange={(e) => setNt({ ...nt, [b.id]: { ...n, on: e.target.value } })} />
                  <input aria-label={`Notification reference for breach ${b.id}`} className={cn(input, 'w-40')} placeholder="Regulator's reference" value={n.ref}
                    onChange={(e) => setNt({ ...nt, [b.id]: { ...n, ref: e.target.value } })} />
                  <button type="button" className={button} disabled={busy || !n.ref.trim()} onClick={() => void notify(b)}>Record notification</button></>}
                <input aria-label={`Closing note for breach ${b.id}`} className={cn(input, 'w-56')} placeholder="What was done to put it right" value={n.close}
                  onChange={(e) => setNt({ ...nt, [b.id]: { ...n, close: e.target.value } })} />
                <button type="button" className={button} disabled={busy || !n.close.trim() || (!!b.reportable && !b.notified_on)} onClick={() => void close(b)}>Close</button>
              </div>}
            </div>;
          })}</div>}
        <div className="mt-2 flex flex-wrap gap-1 items-center">
          <select aria-label="Breach kind" className={input} value={nb.kind} onChange={(e) => setNb({ ...nb, kind: e.target.value })}>
            {Object.entries(d.kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <input aria-label="Breach title" className={cn(input, 'w-56')} placeholder="New breach: short title" value={nb.title} onChange={(e) => setNb({ ...nb, title: e.target.value })} />
          <input aria-label="Breach description" className={cn(input, 'w-72')} placeholder="What happened" value={nb.description} onChange={(e) => setNb({ ...nb, description: e.target.value })} />
          <label className="text-2xs text-text-tertiary">happened <input aria-label="Breach occurred on" type="date" className={input} value={nb.occurred_on} max={today()}
            onChange={(e) => setNb({ ...nb, occurred_on: e.target.value })} /></label>
          <label className="text-2xs text-text-tertiary">found <input aria-label="Breach discovered on" type="date" className={input} value={nb.discovered_on} max={today()}
            onChange={(e) => setNb({ ...nb, discovered_on: e.target.value })} /></label>
          <input aria-label="Breach impact" className={cn(input, 'w-48')} placeholder="Impact (optional)" value={nb.impact} onChange={(e) => setNb({ ...nb, impact: e.target.value })} />
          <input aria-label="Breach cause" className={cn(input, 'w-48')} placeholder="Cause (optional)" value={nb.cause} onChange={(e) => setNb({ ...nb, cause: e.target.value })} />
          <button type="button" className={button} disabled={busy || !nb.title.trim() || !nb.description.trim() || !nb.occurred_on || !nb.discovered_on}
            onClick={() => void record()}>Record breach</button>
        </div>
        <p className="text-2xs text-text-tertiary mt-2">Record any breach as soon as it is found. Compliance assesses it within 5 business days — never the person who
          recorded it — and decides whether the regulator must be told; a reportable breach can&apos;t close until the notification is recorded.</p>
      </>}
    </section>
  );
}
