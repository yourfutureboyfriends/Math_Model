/**
 * Post-Mortems — when a pitch closes, the analyst writes down what happened against the thesis: the measured result
 * (frozen from the scorecard), a verdict on whether the call was right and whether it worked for the reasons given,
 * each catalyst and kill criterion, the kinds of error and the lessons. A PM who isn't the author signs it off; signed-off
 * lessons go to the fund's library. Backend: /api/v1/post-mortems/* (api/post_mortems.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { num, pct, signedPct } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { CATALYST_LABEL, type CatalystRow, ERROR_LABEL, type KillRow, type Overview, type PitchView, type PostMortem, type Verdict,
  allowedVerdicts, lines } from './PostMortem.lib';

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const box = 'bg-surface-1 border border-border p-2';
const label = 'text-2xs uppercase tracking-wider text-text-tertiary';
const STATUS_TONE: Record<string, string> = { draft: 'text-amber', submitted: 'text-bloomberg', signed_off: 'text-green' };

type Form = { verdict: Verdict | ''; thesis: 'held' | 'partly' | 'failed'; catalysts: CatalystRow[]; kills: KillRow[]; errors: string[];
  went_right: string; went_wrong: string; lessons: string };

function formFrom(v: PitchView): Form {
  const m = v.post_mortem;
  if (m) return { verdict: m.verdict, thesis: m.thesis, catalysts: m.catalysts, kills: m.kills, errors: m.errors, went_right: m.went_right,
    went_wrong: m.went_wrong, lessons: m.lessons.join('\n') };
  return { verdict: '', thesis: 'held', catalysts: v.template.catalysts, kills: v.template.kills, errors: [], went_right: '', went_wrong: '', lessons: '' };
}

export function PostMortemSection() {
  const [o, setO] = useState<Overview | null>(null);
  const [v, setV] = useState<PitchView | null>(null);
  const [f, setF] = useState<Form | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');

  const load = useCallback(() => apiCall<Overview>('/api/v1/post-mortems').then(setO).catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);

  const open = async (pid: number) => {
    setErr(null); setMsg(null); setV(null); setF(null); setNote('');
    try {
      const r = await apiCall<PitchView>(`/api/v1/post-mortems/pitch/${pid}`);
      setV(r); setF(formFrom(r));
    } catch (e) { setErr(errorMessage(e)); }
  };
  const act = async (fn: () => Promise<PostMortem>, done: string) => {
    if (!v) return;
    setBusy(true); setErr(null); setMsg(null);
    try { await fn(); await open(v.pitch.id); setMsg(done); void load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const save = () => act(() => apiCall<PostMortem>(`/api/v1/post-mortems/pitch/${v?.pitch.id}`, 'POST', { ...f, lessons: lines(f?.lessons ?? '') }),
    'Draft saved; the measured result is frozen with it.');
  const submit = (id: number) => act(() => apiCall<PostMortem>(`/api/v1/post-mortems/${id}/submit`, 'POST'), 'Submitted for sign-off.');
  const review = (id: number, approve: boolean) => act(() => apiCall<PostMortem>(`/api/v1/post-mortems/${id}/review`, 'POST', { approve, note }),
    approve ? 'Signed off; the lessons are in the library.' : 'Sent back to the author.');

  const m = v?.post_mortem;
  const editable = !m || m.status === 'draft';
  const facts = v?.facts;
  const set = (patch: Partial<Form>) => f && setF({ ...f, ...patch });
  const ready = !!f?.verdict && lines(f.lessons).length > 0 && (f.verdict === 'right_right' || f.errors.some((e) => e !== 'none'));
  return (
    <section id="post-mortems" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Post-Mortems</h2>
        <span className="text-2xs text-text-tertiary ml-2">What happened against the thesis once a pitch closed — reviewed, signed off, kept as lessons</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {!o && !err && <div className="text-xs text-text-tertiary">Loading…</div>}
      {o && <div className="space-y-3">
        <div className={box}>
          <div className={cn(label, 'mb-1')}>Closed pitches owed a post-mortem ({o.due.length})</div>
          {!o.due.length && <div className="text-xs text-text-tertiary">None — every closed pitch has a signed-off post-mortem.</div>}
          {o.due.map((d) => <button key={d.pitch_id} type="button" onClick={() => void open(d.pitch_id)}
            className="w-full flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs text-left border-t border-border-subtle hover:bg-surface-2">
            <span className="w-16 font-mono text-bloomberg">{d.symbol}</span><span className="w-56 truncate">#{d.pitch_id} {d.title ?? ''}</span>
            <span className="w-24 text-text-tertiary">{d.analyst}</span>
            <span className="w-40 text-text-tertiary">closed {d.closed_at ?? '—'}{d.days_since_close != null ? ` · ${d.days_since_close} d ago` : ''}</span>
            <span className={d.post_mortem ? STATUS_TONE[d.post_mortem.status] : 'text-amber'}>{d.post_mortem ? d.post_mortem.status.replace('_', ' ') : 'not started'}</span>
            {d.overdue && <span className="text-red font-semibold">overdue</span>}
          </button>)}
        </div>

        {v && f && facts && <div className={cn(box, 'space-y-3')}>
          <div className="flex flex-wrap items-baseline gap-3">
            <span className="text-lg font-mono">{v.pitch.symbol}</span><span className="text-xs">#{v.pitch.id} {v.pitch.title ?? ''} · {v.pitch.analyst}</span>
            {m && <span className={cn('text-xs', STATUS_TONE[m.status])}>{m.status.replace('_', ' ')}{m.reviewer ? ` by ${m.reviewer}` : ''}</span>}
          </div>
          {m?.review_note && m.status === 'draft' && <div className="text-xs text-amber">Sent back by {m.reviewer}: {m.review_note}</div>}

          <div>
            <div className={label}>The result{m ? ' (frozen when first saved)' : ' (frozen when you first save)'}</div>
            {facts.measurable === false ? <div className="text-xs text-text-tertiary">Not measurable: {facts.reason}</div> : <div className="text-xs space-y-0.5">
              <div>{facts.direction} from {facts.decided_at} to {facts.closed_at?.slice(0, 10)} ({facts.days} days) · return {signedPct(facts.return)} vs {facts.fund_benchmark} {signedPct(facts.benchmark_return)}
                · <span className={facts.hit ? 'text-green' : 'text-red'}>signed excess {signedPct(facts.signed_excess)} — the call {facts.hit ? 'worked' : 'lost'}</span></div>
              <div className="text-text-secondary">base case {facts.reached_base ? `reached ${facts.reached_base}` : 'never reached'} · best case {facts.reached_best ? `reached ${facts.reached_best}` : 'never reached'}
                · worst case {facts.broke_worst ? `broken ${facts.broke_worst}` : 'never broken'} · closed nearest the {facts.outcome ?? '—'} scenario
                {facts.brier != null ? ` · Brier ${num(facts.brier, 2)} (0 = perfect)` : ''}</div>
              {!!facts.earnings_calls?.length && <div className="text-text-secondary">earnings calls while open: {facts.earnings_calls.map((c) =>
                `${c.report_date} ${c.view}${c.outcome ? ` → ${c.outcome} (${c.call_right ? 'right' : 'wrong'})` : ''}`).join(' · ')}</div>}
            </div>}
          </div>
          <div className="text-2xs text-text-secondary"><span className={label}>The thesis</span> {v.template.thesis_text}</div>

          <fieldset disabled={!editable || busy} className="space-y-2">
            <div className="flex flex-wrap gap-2">
              <select aria-label="Verdict" className={input} value={f.verdict} onChange={(e) => set({ verdict: e.target.value as Verdict })}>
                <option value="">Verdict…</option>
                {allowedVerdicts(facts).map((k) => <option key={k} value={k}>{v.verdicts[k]}</option>)}</select>
              <select aria-label="Did the thesis hold" className={input} value={f.thesis} onChange={(e) => set({ thesis: e.target.value as Form['thesis'] })}>
                <option value="held">The thesis held</option><option value="partly">It partly held</option><option value="failed">It failed</option></select>
            </div>
            {!!f.catalysts.length && <div><div className={label}>Catalysts</div>
              {f.catalysts.map((c, i) => <div key={`${c.event}${i}`} className="flex flex-wrap gap-2 items-center text-xs py-0.5">
                <span className="w-56 truncate">{c.event}{c.expected_date ? ` (${c.expected_date})` : ''}</span>
                <select aria-label={`Catalyst ${c.event}`} className={input} value={c.status}
                  onChange={(e) => set({ catalysts: f.catalysts.map((x, j) => j === i ? { ...x, status: e.target.value as CatalystRow['status'] } : x) })}>
                  {(Object.keys(CATALYST_LABEL) as CatalystRow['status'][]).map((k) => <option key={k} value={k}>{CATALYST_LABEL[k]}</option>)}</select>
                <input aria-label={`Note on ${c.event}`} className={cn(input, 'flex-1 min-w-40')} placeholder="Note" value={c.note}
                  onChange={(e) => set({ catalysts: f.catalysts.map((x, j) => j === i ? { ...x, note: e.target.value } : x) })} /></div>)}</div>}
            {!!f.kills.length && <div><div className={label}>Kill criteria</div>
              {f.kills.map((k, i) => <div key={`${k.description}${i}`} className="flex flex-wrap gap-3 items-center text-xs py-0.5">
                <span className="w-56 truncate">{k.description}</span>
                <label className="flex gap-1 items-center"><input type="checkbox" checked={k.triggered}
                  onChange={(e) => set({ kills: f.kills.map((x, j) => j === i ? { ...x, triggered: e.target.checked } : x) })} />triggered</label>
                <label className="flex gap-1 items-center"><input type="checkbox" checked={k.acted}
                  onChange={(e) => set({ kills: f.kills.map((x, j) => j === i ? { ...x, acted: e.target.checked } : x) })} />we acted on it</label>
                {k.triggered && !k.acted && <span className="text-amber text-2xs">triggered but not acted on — say why</span>}
                <input aria-label={`Note on kill ${k.description}`} className={cn(input, 'flex-1 min-w-40')} placeholder="Note" value={k.note}
                  onChange={(e) => set({ kills: f.kills.map((x, j) => j === i ? { ...x, note: e.target.value } : x) })} /></div>)}</div>}
            <div><div className={label}>Kinds of error</div>
              <div className="flex flex-wrap gap-1">{v.errors.map((e) => <button key={e} type="button" aria-pressed={f.errors.includes(e)}
                onClick={() => set({ errors: f.errors.includes(e) ? f.errors.filter((x) => x !== e) : [...f.errors, e] })}
                className={cn('px-2 py-0.5 text-2xs border', f.errors.includes(e) ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>
                {ERROR_LABEL[e] ?? e}</button>)}</div></div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              <textarea aria-label="What went right" className={input} rows={3} placeholder="What went right" value={f.went_right} onChange={(e) => set({ went_right: e.target.value })} />
              <textarea aria-label="What went wrong" className={input} rows={3} placeholder="What went wrong" value={f.went_wrong} onChange={(e) => set({ went_wrong: e.target.value })} />
            </div>
            <textarea aria-label="Lessons" className={cn(input, 'w-full')} rows={3} placeholder="Lessons, one per line — what you'd do differently next time"
              value={f.lessons} onChange={(e) => set({ lessons: e.target.value })} />
          </fieldset>
          <div className="flex flex-wrap items-center gap-2">
            {editable && <button type="button" className={button} disabled={busy || !ready} onClick={() => void save()}>Save draft</button>}
            {m?.status === 'draft' && <button type="button" className={button} disabled={busy} onClick={() => void submit(m.id)}>Submit for sign-off</button>}
            {m?.status === 'submitted' && <>
              <input aria-label="Review note" className={cn(input, 'flex-1 min-w-48')} placeholder="Review note (needed to send it back)" value={note} onChange={(e) => setNote(e.target.value)} />
              <button type="button" className={button} disabled={busy} onClick={() => void review(m.id, true)}>Sign off</button>
              <button type="button" className={button} disabled={busy || !note.trim()} onClick={() => void review(m.id, false)}>Send back</button></>}
            {editable && !ready && <span className="text-2xs text-text-tertiary">Choose a verdict, write a lesson, and name a kind of error unless it was right for the right reasons.</span>}
            {m?.status === 'submitted' && <span className="text-2xs text-text-tertiary">A PM who isn&apos;t the author signs it off.</span>}
          </div>
        </div>}

        <div className={box}>
          <div className="flex flex-wrap items-baseline gap-3 mb-1"><span className={label}>Lessons library</span>
            <span className="text-2xs text-text-secondary">{o.library.post_mortems} signed off
              {(Object.keys(o.library.verdicts) as Verdict[]).filter((k) => o.library.verdicts[k]).map((k) => ` · ${k.replace('_', '/')} ${o.library.verdicts[k]}`).join('')}
              {o.library.luck_share != null ? ` · luck share ${pct(o.library.luck_share, 0)}` : ''}</span>
            {Object.keys(o.library.errors).length > 0 && <span className="text-2xs text-text-tertiary">errors: {Object.entries(o.library.errors).map(([k, n]) => `${ERROR_LABEL[k] ?? k} ${n}`).join(', ')}</span>}</div>
          {!o.library.lessons.length && <div className="text-xs text-text-tertiary">No signed-off post-mortems yet.</div>}
          {o.library.lessons.map((l, i) => <div key={`${l.pitch_id}-${i}`} className="flex flex-wrap gap-x-3 px-1 py-1 text-xs border-t border-border-subtle">
            <button type="button" className="w-16 font-mono text-bloomberg text-left" onClick={() => void open(l.pitch_id)}>{l.symbol}</button>
            <span className="flex-1">{l.lesson}</span>
            <span className="text-2xs text-text-tertiary">{l.verdict.replace('_', '/')} · {l.errors.map((e) => ERROR_LABEL[e] ?? e).join(', ') || '—'} · {l.author} · {l.signed_off}</span>
          </div>)}
          {o.library.luck_share != null && <p className="text-2xs text-text-tertiary mt-1">{o.library.reading}</p>}
        </div>
      </div>}
    </section>
  );
}
