/** Campaign control centre, forecast maturity calendar and research efficiency.
 *  Every control calls the real API (api/routers/ml_platform.py) and shows the server's outcome. Restricted
 *  results are never shown or summarised here: a campaign's results appear only after an authorized disclosure. */
import { useMemo, useState } from 'react';
import { fixedDp, pct } from '@/lib/format';
import { Unavailable } from '@/components/ui/Unavailable';
import { EChart } from './ui/EChart';
import { axisStyle, chartTheme } from './ui/chartHelpers';
import { Panel } from './ui/Controls';
import type { CampaignOpenResponse, MaturityForecast } from '@/types/mlOps';
import { send, useCampaignQ, useCampaignsQ, useCandidatesQ, useEfficiencyQ, useMaturityQ } from './api';

const when = (s?: string | null) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—');
const num = (v: unknown, dp = 4) => (typeof v === 'number' && Number.isFinite(v) ? fixedDp(v, dp) : '—');
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const STATE_TONE: Record<string, string> = { open: 'eligible', sealed: 'shadow', evaluating: 'eligible', disclosed: 'prod', closed: 'shadow', invalidated: 'bad', legacy: 'bad' };

function Failed({ what, error }: { what: string; error: unknown }) {
  const m = errText(error);
  return <p role="alert" className="text-xs text-red">{/401|Authentication/.test(m) ? `Sign in to see ${what}.` : /403|cannot do this/.test(m) ? `Your role cannot see ${what}.` : `${what} unavailable: ${m}`}</p>;
}
const Loading = ({ what }: { what: string }) => <p className="text-xs text-text-tertiary" role="status">Loading {what}…</p>;
const outcome = (e: unknown) => {
  const m = errText(e);
  return /^Held:/.test(m) ? m : /^Stale:/.test(m) ? `${m} Reload and review again.` : /403|cannot do this/.test(m) ? `Not permitted: ${m}` : `Rejected: ${m}`;
};

// ── Campaign control centre ───────────────────────────────────────────────────
export function CampaignCentre() {
  const list = useCampaignsQ();
  const [selected, setSelected] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [form, setForm] = useState({ name: '', tasks: [] as string[], max_candidates: 3, max_final_evaluations: 1, final_months: 24 });
  const TASKS = ['recession_12m', 'spx_drawdown_6m', 'yields_up_3m', 'inflation_up_3m', 'oil_up_3m', 'unemployment_up_6m'];
  const create = async () => {
    try { const r = await send<CampaignOpenResponse>('/api/v1/ml/campaigns', 'POST', form); setSelected(r.campaign_id); setMsg(`Campaign ${r.campaign_id} opened; definitions frozen (${String(r.frozen_digest).slice(0, 12)}).`); }
    catch (e) { setMsg(outcome(e)); }
  };
  const campaigns = list.data?.campaigns ?? [];
  const current = selected ?? campaigns[0]?.campaign_id ?? null;
  return (
    <div className="space-y-2.5">
      <Panel title="Evaluation campaigns" sub="A campaign freezes its policy, pairing rules, targets, implementation, budgets and final cohort when it opens. Outcomes in its restricted months stay inside the evaluation boundary until an authorized final evaluation discloses them.">
        {list.data && <details className="text-xs mb-2"><summary>Access policy and its limits</summary><p className="mt-1 whitespace-pre-line">{list.data.access_policy}</p><p className="mt-1 text-amber">{list.data.boundary}</p></details>}
        {msg && <p role="status" className="text-xs mb-2">{msg}</p>}
        {list.isError ? <Failed what="campaigns" error={list.error} /> : !list.data ? <Loading what="campaigns" /> : !campaigns.length
          ? <Unavailable fallback="No campaign has been opened. Opening one is worthwhile once a frozen shadow candidate exists; today none has passed screening." className="text-xs text-text-tertiary" />
          : <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr>{['Campaign', 'State', 'Owner', 'Tasks', 'Restricted months', 'Members', 'Evaluations left', 'Opened'].map((h) => <th key={h} className="text-left p-2">{h}</th>)}</tr></thead>
            <tbody>{campaigns.map((c) => <tr key={c.campaign_id} tabIndex={0} aria-selected={current === c.campaign_id} className={`border-t border-border cursor-pointer ${current === c.campaign_id ? 'bg-surface-3' : ''}`}
              onClick={() => setSelected(c.campaign_id)} onKeyDown={(e) => { if (e.key === 'Enter') setSelected(c.campaign_id); }}>
              <td className="p-2">{c.name}<p className="text-text-tertiary font-mono">{c.campaign_id}</p></td>
              <td className="p-2"><span className="ml-pill" data-tone={STATE_TONE[c.state]}>{c.state}</span>{c.untouched ? <p className="text-text-tertiary">untouched</p> : null}</td>
              <td className="p-2">{c.owner}</td><td className="p-2">{c.tasks.join(', ')}</td>
              <td className="p-2">{c.final_start ?? '—'} – {c.final_end ?? '—'}</td><td className="p-2">{c.members.length}/{c.budgets?.max_candidates ?? '—'}</td>
              <td className="p-2">{c.remaining.evaluations}</td><td className="p-2">{when(c.created_at)}</td></tr>)}</tbody></table></div>}
        <details className="mt-3 text-xs"><summary>Open a new campaign (pm or risk)</summary>
          <div className="flex flex-wrap gap-2 items-end mt-2">
            <label>Name<input className="block h-7 px-2 bg-surface-2 border border-border rounded" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <fieldset className="flex flex-wrap gap-2"><legend className="sr-only">Tasks</legend>{TASKS.map((t) => <label key={t} className="flex items-center gap-1">
              <input type="checkbox" checked={form.tasks.includes(t)} onChange={() => setForm({ ...form, tasks: form.tasks.includes(t) ? form.tasks.filter((x) => x !== t) : [...form.tasks, t] })} />{t}</label>)}</fieldset>
            <label>Candidate slots<input type="number" min={1} max={10} className="block h-7 w-16 px-1 bg-surface-2 border border-border rounded" value={form.max_candidates} onChange={(e) => setForm({ ...form, max_candidates: +e.target.value })} /></label>
            <label>Final evaluations<input type="number" min={1} max={3} className="block h-7 w-16 px-1 bg-surface-2 border border-border rounded" value={form.max_final_evaluations} onChange={(e) => setForm({ ...form, max_final_evaluations: +e.target.value })} /></label>
            <label>Final cohort months<input type="number" min={6} max={60} className="block h-7 w-16 px-1 bg-surface-2 border border-border rounded" value={form.final_months} onChange={(e) => setForm({ ...form, final_months: +e.target.value })} /></label>
            <button className="ml-btn" disabled={form.name.length < 3 || !form.tasks.length} onClick={() => void create()}>Open campaign</button>
          </div>
          <p className="mt-1 text-text-tertiary">Opening freezes the current policy and code identities. The final cohort starts next month; every earlier month is development evidence.</p></details>
      </Panel>
      {current && <CampaignDetail id={current} onMessage={setMsg} />}
    </div>
  );
}

function CampaignDetail({ id, onMessage }: { id: string; onMessage: (m: string) => void }) {
  const q = useCampaignQ(id), cands = useCandidatesQ();
  const [member, setMember] = useState('');
  const c = q.data;
  const act = async (label: string, url: string, body?: unknown) => {
    try { await send(url, 'POST', body); onMessage(`${label}: applied.`); } catch (e) { onMessage(`${label}: ${outcome(e)}`); } finally { void q.refetch(); }
  };
  const shadow = (cands.data?.candidates ?? []).filter((x) => x.kind === 'shadow' && (!c || c.tasks.includes(x.task)));
  if (q.isError) return <Panel title="Campaign"><Failed what="this campaign" error={q.error} /></Panel>;
  if (!c) return <Panel title="Campaign"><Loading what="campaign" /></Panel>;
  const evalKey = `${id}:eval${c.operations.filter((o) => o.state !== 'released').length + 1}`;
  return (
    <Panel title={`${c.name} · ${c.state}`} sub={`Owner ${c.owner} · opened ${when(c.created_at)}${c.sealed_at ? ` · sealed ${when(c.sealed_at)}` : ''}${c.ended_at ? ` · ended ${when(c.ended_at)}` : ''}`}>
      <div className="text-xs space-y-3">
        {c.exposure && <p role="alert" className="text-amber">{c.exposure}</p>}
        {c.end_reason && <p>Ended: {c.end_reason}</p>}
        <section aria-label="Frozen definitions"><b>Frozen definitions</b>
          <p>Policy {c.policy_version ?? 'not recorded'} ({String(c.policy_digest ?? '—').slice(0, 12)}) · protocol {c.protocol ?? '—'} · frozen digest {String(c.frozen_digest ?? 'none (legacy)').slice(0, 12)}</p>
          {c.implementation && <p className="text-text-tertiary">Implementation: {Object.entries(c.implementation).map(([k, v]) => `${k} ${String(v).slice(0, 8)}`).join(' · ')}. Evaluation is held if these files change.</p>}
          <p>Development through {c.development_through ?? '—'} · restricted final cohort {c.final_start ?? '—'} – {c.final_end ?? '—'}</p>
          {c.incumbent_rule && <p className="text-text-tertiary">Incumbent rule: {c.incumbent_rule}</p>}
          {c.stopping_rule && <p className="text-text-tertiary">Stopping rule: {c.stopping_rule}</p>}</section>
        <section aria-label="Budgets"><b>Budgets</b>
          <p>Candidate slots left {c.remaining.candidates} of {c.budgets?.max_candidates ?? '—'} · final evaluations left {c.remaining.evaluations} of {c.budgets?.max_final_evaluations ?? '—'} · unclaimed statistical allocation {num(c.remaining.alpha_unclaimed, 4)} of family α {num(c.budgets?.family_alpha, 3)}</p></section>
        <section aria-label="Members"><b>Registered artifacts</b>
          {c.members.length ? <table className="w-full mt-1"><thead><tr>{['Slot', 'Candidate', 'Task', 'Model digest', 'Registered'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{c.members.map((m) => <tr key={m.slot} className="border-t border-border"><td className="p-1">{m.slot}</td><td className="p-1 font-mono">{m.candidate_id.slice(0, 12)}</td><td className="p-1">{m.task}</td>
              <td className="p-1 font-mono">{String(m.model_digest).slice(0, 12)}</td><td className="p-1">{m.registered_by} · {when(m.registered_at)}</td></tr>)}</tbody></table>
            : <p className="text-text-tertiary">No registered candidate.</p>}
          {c.state === 'open' && <div className="flex flex-wrap gap-2 items-end mt-2">
            <label>Shadow candidate<select className="block h-7 bg-surface-2 border border-border rounded" value={member} onChange={(e) => setMember(e.target.value)}>
              <option value="">{shadow.length ? 'Choose…' : 'No frozen shadow candidate for these tasks'}</option>{shadow.map((x) => <option key={x.id} value={x.id}>{x.factor} · {x.task}</option>)}</select></label>
            <button className="ml-btn" disabled={!member} onClick={() => void act('Register', `/api/v1/ml/campaigns/${id}/candidates`, { candidate_id: member })}>Register</button>
            <button className="ml-btn" disabled={!c.members.length} onClick={() => void act('Seal membership', `/api/v1/ml/campaigns/${id}/seal`, { expected_version: c.version })}>Seal membership</button>
          </div>}
          {c.state !== 'open' && c.state !== 'legacy' && <p className="text-text-tertiary mt-1">Membership is sealed; it cannot change.</p>}</section>
        <section aria-label="Evaluation"><b>Final evaluation</b>
          {c.operations.length ? <table className="w-full mt-1"><thead><tr>{['#', 'Key', 'State', 'Job', 'Requested', 'Cohort read', 'Error'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{c.operations.map((o) => <tr key={o.op_key} className="border-t border-border"><td className="p-1">{o.eval_index}</td><td className="p-1 font-mono">{o.op_key}</td><td className="p-1">{o.state}</td>
              <td className="p-1 font-mono">{String(o.job_id ?? '—').slice(0, 8)}</td><td className="p-1">{o.requested_by} · {when(o.created_at)}</td><td className="p-1">{o.read_at ? when(o.read_at) : 'no'}</td>
              <td className="p-1">{o.error ?? '—'}{o.state === 'read' && <button className="ml-btn ml-2" onClick={() => void act('Resume', `/api/v1/ml/campaigns/${id}/operations/${o.op_key}/resume`)}>Resume</button>}</td></tr>)}</tbody></table>
            : <p className="text-text-tertiary">No evaluation reserved.</p>}
          {c.state === 'sealed' && <button className="ml-btn mt-2" onClick={() => void act('Reserve final evaluation', `/api/v1/ml/campaigns/${id}/evaluate`, { op_key: evalKey })}>Reserve final evaluation</button>}
          <p className="text-text-tertiary mt-1">The reservation checks the stopping rule from forecasts and the calendar only. The budget is spent the moment the job reads the restricted cohort; a failure before that is refunded, after it is not.</p></section>
        <section aria-label="Disclosures"><b>Disclosures and access history</b>
          {c.disclosures.length ? c.disclosures.map((d) => <p key={d.id}>{when(d.at)} · {d.by} · members {d.scope.members.length} · months {d.scope.months.join(' – ')} · evaluation {d.scope.eval_index}</p>) : <p className="text-text-tertiary">Nothing disclosed.</p>}</section>
        {c.results ? <section aria-label="Disclosed results"><b>Disclosed results</b>
          {c.results.map((r) => r.results.map((x) => <p key={r.eval_index + x.candidate_id}>{x.candidate_id.slice(0, 12)} vs {x.incumbent}: {x.final_pairs} paired months · {x.test.status} — {x.test.reason}
            {x.test.interval ? ` · interval ${num(x.test.interval[0], 5)} … ${num(x.test.interval[1], 5)} at α ${num(x.test.alpha, 5)}` : ''}</p>))}</section>
          : <p className="text-text-tertiary">Results are disclosed only by a completed final evaluation. No restricted performance is shown or summarised before that.</p>}
        {['open', 'sealed', 'legacy'].includes(c.state) && <div className="flex gap-2">
          <button className="ml-btn" onClick={() => { const r = window.prompt('Reason to close (releases the cohort, labelled never evaluated)'); if (r) void act('Close', `/api/v1/ml/campaigns/${id}/close`, { reason: r, expected_version: c.version }); }}>Close</button>
          <button className="ml-btn" onClick={() => { const r = window.prompt('Reason the cohort is exposed'); if (r) void act('Invalidate', `/api/v1/ml/campaigns/${id}/invalidate`, { reason: r, expected_version: c.version }); }}>Invalidate</button></div>}
      </div>
    </Panel>
  );
}

// ── Forecast maturity calendar ─────────────────────────────────────────────────
export function MaturityCalendar() {
  const q = useMaturityQ(); const d = q.data;
  const t = chartTheme();
  const rows = d?.forecasts ?? [];
  return (
    <Panel title="Forecast maturity calendar" sub="When each shadow forecast's outcome can be scored. Estimated maturity is calendar arithmetic; 'scored' means an observed label was recorded. Restricted outcomes are collected but never shown.">
      {q.isError ? <Failed what="the maturity calendar" error={q.error} /> : !d ? <Loading what="maturity calendar" /> : <div className="text-xs space-y-2">
        {!rows.length ? <Unavailable fallback={d.empty_reason} className="text-xs text-text-tertiary" /> : <>
          <EChart height={Math.max(160, new Set(rows.map((r) => r.task)).size * 40 + 60)} ariaLabel="Forecast issue, target and maturity by task" option={{ tooltip: { trigger: 'item', formatter: (p: unknown) => { const r = (p as { data: { r: MaturityForecast } }).data.r; return `${r.task} · target ${r.origin}<br/>issued ${when(r.issued_at)} · matures ${r.estimated_maturity}<br/>${r.state}`; } },
            grid: { left: 130, right: 20, top: 20, bottom: 30 }, xAxis: { type: 'time', ...axisStyle(t) }, yAxis: { type: 'category', data: [...new Set(rows.map((r) => r.task))], ...axisStyle(t) },
            series: [{ name: 'Estimated maturity', type: 'scatter', symbol: 'diamond', data: rows.map((r) => ({ value: [`${r.estimated_maturity}-01`, r.task], r, itemStyle: { color: r.state === 'scored' ? t.series[0] : r.restricted ? t.series[3] : t.series[2] } })) }] }} />
          <table className="w-full"><thead><tr>{['Task', 'Target interval', 'Issued', 'Inputs through', 'Estimated maturity', 'State', 'Scored', 'Outstanding'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{rows.map((r) => <tr key={r.id} className="border-t border-border"><td className="p-1">{r.task}</td><td className="p-1">{r.target_interval.join(' – ')}</td><td className="p-1">{when(r.issued_at)}</td>
              <td className="p-1">{r.info_cutoff}</td><td className="p-1">{r.estimated_maturity} (est.)</td><td className="p-1">{r.state}{r.restricted ? ' · restricted' : ''}</td><td className="p-1">{when(r.scored_at)}</td><td className="p-1">{r.next_action ?? '—'}</td></tr>)}</tbody></table></>}
        <details><summary>Publication delays and restrictions by task</summary><ul className="list-disc pl-4">{Object.entries(d.tasks).map(([k, v]) =>
          <li key={k}><b>{k}</b>: horizon {v.horizon_months} months; {v.publication_note}{v.restricted_windows.length ? ` Restricted: ${v.restricted_windows.map((w) => `${w.from}–${w.to} (${w.campaign_id})`).join(', ')}.` : ''}</li>)}</ul></details>
        <details open={!rows.length}><summary>Prospective reference forecasts (benchmarks, not candidates)</summary>
          <p className="mt-1 text-text-tertiary">{d.reference?.note}</p>
          {d.reference?.forecasts?.length ? <table className="w-full mt-1"><thead><tr>{['Task', 'Model / rule', 'Target month', 'Issued', 'Deadline', 'Inputs through', 'Estimated maturity', 'Eligibility'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{d.reference.forecasts.slice(0, 60).map((f) => <tr key={f.task + f.model + f.origin} className="border-t border-border"><td className="p-1">{f.task}</td><td className="p-1">{f.model}</td>
              <td className="p-1">{f.origin}</td><td className="p-1">{when(f.issued_at)}</td><td className="p-1">{when(f.deadline)}</td><td className="p-1">{f.info_cutoff ?? '—'}</td><td className="p-1">{f.estimated_maturity ?? '—'} (est.)</td>
              <td className="p-1">{f.eligible ? 'eligible' : `ineligible: ${(f.ineligible_reasons ?? []).join('; ')}`}</td></tr>)}</tbody></table>
            : <p className="mt-1">No reference forecast with pairing metadata yet: the native engine records it from its next monthly fit (the first fit after this release).</p>}</details>
        <p className="text-text-tertiary">{d.legend}</p>
      </div>}
    </Panel>
  );
}

// ── Research efficiency ───────────────────────────────────────────────────────
export function EfficiencyReport() {
  const q = useEfficiencyQ(); const d = q.data;
  const t = chartTheme();
  const [pick, setPick] = useState(0);
  const comp = d?.comparisons?.[pick];
  const models = useMemo(() => (comp ? Object.entries(comp.models) : []), [comp]);
  return (
    <Panel title="Research efficiency" sub="What the research process has spent and produced, from recorded jobs and experiments. Development evidence only; experiments on different tasks or datasets are never ranked together.">
      {q.isError ? <Failed what="efficiency reporting" error={q.error} /> : !d ? <Loading what="efficiency" /> : <div className="text-xs space-y-3">
        <p>Unique trials {d.trials.unique} · identical trials avoided {d.trials.duplicates_avoided} · passed screening {d.trials.passed_screening}. Outcomes: {Object.entries(d.trials.statuses).map(([k, v]) => `${v} ${k}`).join(', ')}.</p>
        {!!Object.keys(d.trials.failure_reasons).length && <p className="text-text-tertiary">Evaluation failure reasons: {Object.entries(d.trials.failure_reasons).map(([k, v]) => `${k} ×${v}`).join(', ')}</p>}
        <table className="w-full"><thead><tr>{['Job kind', 'Runs', 'Completed', 'Failed', 'Cancelled', 'Interrupted', 'Wall time'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
          <tbody>{Object.entries(d.jobs).map(([k, v]) => <tr key={k} className="border-t border-border"><td className="p-1">{v.label}</td><td className="p-1">{Object.values(v.states).reduce((a, b) => a + b, 0)}</td>
            <td className="p-1">{pct(v.rates.completed)}</td><td className="p-1">{pct(v.rates.failed)}</td><td className="p-1">{pct(v.rates.cancelled)}</td><td className="p-1">{pct(v.rates.interrupted)}</td><td className="p-1">{Math.round(v.seconds / 60)} min</td></tr>)}</tbody></table>
        <p>Storage: {fixedDp(d.storage.used_bytes / 1e6, 1)} MB of {fixedDp(d.storage.quota_bytes / 1e9, 2)} GB; {d.storage.unreferenced_snapshots} unreferenced snapshots.</p>
        {d.comparisons.length ? <section aria-label="Complexity cost"><b>Model complexity versus cost</b>
          <select aria-label="Comparison" className="ml-2 h-7 bg-surface-2 border border-border rounded" value={pick} onChange={(e) => setPick(+e.target.value)}>
            {d.comparisons.map((c, i) => <option key={i} value={i}>{c.task}{c.factor ? ` + ${c.factor}` : ''} · {when(c.at)}</option>)}</select>
          <EChart height={240} ariaLabel="Skill against the base rate versus CPU seconds, one matched comparison" option={{ tooltip: { trigger: 'item', formatter: (p: unknown) => { const q = (p as { data: { name: string; value: number[] } }).data; return `${q.name}<br/>skill vs base rate ${pct(q.value[1])}<br/>${q.value[0]} CPU s`; } },
            grid: { left: 60, right: 20, top: 20, bottom: 40 }, xAxis: { type: 'log', name: 'CPU seconds (log)', nameLocation: 'middle', nameGap: 26, ...axisStyle(t) },
            yAxis: { type: 'value', name: 'Brier skill vs base rate', ...axisStyle(t) },
            series: [{ type: 'scatter', symbolSize: 10, label: { show: true, formatter: (p: unknown) => (p as { data: { name: string } }).data.name, position: 'right', fontSize: 10 },
              data: models.map(([k, v]) => ({ name: k, value: [Math.max(.01, v.cpu_seconds), v.skill_vs_base_rate] })), itemStyle: { color: t.series[0] } }] }} />
          <p className="text-2xs text-text-tertiary">One matched comparison ({comp?.months} months). Skill = 1 − Brier / base-rate Brier. Development data; a lower Brier here is not prospective evidence.</p>
          <table className="w-full"><thead><tr>{['Model', 'Brier', 'Skill vs base rate', 'vs logistic (Brier gain)', 'CPU s'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{models.map(([k, v]) => <tr key={k} className="border-t border-border"><td className="p-1">{k}</td><td className="p-1">{num(v.brier)}</td><td className="p-1">{pct(v.skill_vs_base_rate)}</td><td className="p-1">{num(v.vs_logistic)}</td><td className="p-1">{num(v.cpu_seconds, 2)}</td></tr>)}</tbody></table>
        </section> : <p className="text-text-tertiary">No matched comparison recorded.</p>}
        <section aria-label="Evidence gaps"><b>Evidence gaps preventing progression</b><ul className="list-disc pl-4">{d.evidence_gaps.map((g: string) => <li key={g}>{g}</li>)}</ul></section>
        <p className="text-text-tertiary">{d.separation.development} {d.separation.prospective} {d.note}</p>
      </div>}
    </Panel>
  );
}
