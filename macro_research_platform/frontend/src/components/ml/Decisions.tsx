/** Candidate decision reports, the data revision explorer, and the retraining / campaign / matched-comparison panels.
 *  Every value is read from persisted backend evidence (api/routers/ml_platform.py); the explanation text is the
 *  backend's deterministic summary of the gate's own requirements, never a separate judgement. */
import { useMemo, useState } from 'react';
import { fixedDp, pct } from '@/lib/format';
import { Unavailable } from '@/components/ui/Unavailable';
import { EChart } from './ui/EChart';
import { axisStyle, chartTheme } from './ui/chartHelpers';
import { Panel } from './ui/Controls';
import { setMlTab } from './mlShared';
import {
  send, useCandidateReportQ, useCandidatesQ, useCatalogueQ, useComparisonsQ, usePeriodsQ, usePolicyQ,
  useRetrainingQ, useRevisionsQ,
} from './api';
import type { CandidateRow, JobSubmitResponse, Receipt } from '@/types/mlOps';

const when = (s?: string | null) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—');
const num = (v: unknown, dp = 4) => (typeof v === 'number' && Number.isFinite(v) ? fixedDp(v, dp) : '—');
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const STAGE_LABEL: Record<string, string> = {
  exploratory: 'Exploratory', historically_validated: 'Historically validated', awaiting_prospective_outcomes: 'Awaiting prospective outcomes',
  finally_evaluated: 'Finally evaluated', eligible: 'Eligible', held: 'Held',
};
const STATUS_TONE: Record<string, string> = { passed: 'prod', failed: 'bad', missing: 'shadow', stale: 'shadow', incompatible: 'bad', not_reached: 'shadow' };

function Failed({ what, error }: { what: string; error: unknown }) {
  const m = errText(error);
  return <p role="alert" className="text-xs text-red">{/401|Authentication/.test(m) ? `Sign in to see ${what}.` : /403/.test(m) ? `Your role cannot see ${what}.` : `${what} unavailable: ${m}`}</p>;
}
const Loading = ({ what }: { what: string }) => <p className="text-xs text-text-tertiary" role="status">Loading {what}…</p>;

function download(name: string, text: string, type: string) {
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click(); URL.revokeObjectURL(a.href);
}
const csvCell = (v: unknown) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };

// ── Candidate decisions ─────────────────────────────────────────────────────────
export function CandidateDecisions() {
  const list = useCandidatesQ(), policy = usePolicyQ();
  const [stage, setStage] = useState('all'), [task, setTask] = useState('all'), [text, setText] = useState('');
  const [open, setOpen] = useState<string | null>(null), [compare, setCompare] = useState<string[]>([]);
  const rows = useMemo(() => (list.data?.candidates ?? []).filter((r) => (stage === 'all' || r.stage === stage) && (task === 'all' || r.task === task)
    && (!text || `${r.factor} ${r.id}`.toLowerCase().includes(text.toLowerCase()))), [list.data, stage, task, text]);
  const tasks = [...new Set((list.data?.candidates ?? []).map((r) => r.task))];
  const toggle = (id: string) => setCompare((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id].slice(-3)));
  const exportCsv = () => {
    const cols = ['id', 'kind', 'factor', 'task', 'stage', 'status', 'discovery_gain', 'recent_48m_gain', 'p_value', 'adjusted_p', 'trials', 'evaluation_months', 'run_id', 'recorded_at'];
    download('ml_candidates.csv', [cols.join(','), ...rows.map((r) => cols.map((c) => csvCell(r[c as keyof CandidateRow])).join(','))].join('\n'), 'text/csv');
  };
  return (
    <div className="space-y-2.5">
      <Panel title="Candidate decisions" sub="Every screened recipe and frozen shadow candidate, its stage, and why it is or is not eligible. Select one for its full decision report."
        actions={<button className="ml-btn" onClick={exportCsv} disabled={!rows.length}>Export CSV</button>}>
        {policy.data && <p className="text-xs text-text-secondary mb-2">Promotion policy {policy.data.version} (frozen {policy.data.frozen_at}): at least {policy.data.statistics.minimum_paired_origins} paired prospective months,
          relative Brier gain ≥ {pct(policy.data.statistics.minimum_relative_brier_gain)}, positive dependence-aware lower bound at family alpha {policy.data.statistics.family_alpha} spent across attempts and candidates. {policy.data.note}</p>}
        {list.isError ? <Failed what="candidates" error={list.error} /> : !list.data ? <Loading what="candidates" /> : !list.data.candidates.length
          ? <Unavailable fallback="No candidate recorded yet. Run discovery under Jobs & health." className="text-xs text-text-tertiary" />
          : <>
            <div className="flex flex-wrap gap-2 items-center text-xs" role="group" aria-label="Candidate filters">
              {Object.entries(list.data.counts).map(([k, v]) => <button key={k} className="ml-pill" aria-pressed={stage === k} onClick={() => setStage(stage === k ? 'all' : k)}>{STAGE_LABEL[k] ?? k}: {String(v)}</button>)}
              <select aria-label="Task" className="h-7 bg-surface-2 border border-border rounded" value={task} onChange={(e) => setTask(e.target.value)}>
                <option value="all">All tasks</option>{tasks.map((t) => <option key={t} value={t}>{t}</option>)}</select>
              <input aria-label="Search candidates" className="h-7 px-2 bg-surface-2 border border-border rounded" placeholder="Search factor…" value={text} onChange={(e) => setText(e.target.value)} />
              <span className="text-text-tertiary">{rows.length} shown · tick up to 3 to compare</span>
            </div>
            <div className="overflow-x-auto mt-2 max-h-[420px]"><table className="w-full text-xs"><thead className="sticky top-0 bg-surface-1"><tr>
              {['', 'Factor', 'Task', 'Stage', 'Status', 'Earlier gain', 'Recent 48m', 'p', 'Adjusted p', 'Trials', 'Recorded'].map((h) => <th key={h} className="text-left p-2">{h}</th>)}</tr></thead>
              <tbody>{rows.slice(0, 400).map((r) => <tr key={r.id} className={`border-t border-border cursor-pointer ${open === r.id ? 'bg-surface-3' : ''}`} tabIndex={0}
                onClick={() => setOpen(r.id)} onKeyDown={(e) => { if (e.key === 'Enter') setOpen(r.id); }}>
                <td className="p-2"><input type="checkbox" aria-label={`Compare ${r.factor}`} checked={compare.includes(r.id)} onClick={(e) => e.stopPropagation()} onChange={() => toggle(r.id)} /></td>
                <td className="p-2 break-words min-w-[11rem] max-w-xs">{r.factor}{r.kind === 'shadow' ? <span className="ml-pill ml-1">shadow g{r.generation}</span> : null}</td>
                <td className="p-2">{r.task}</td><td className="p-2"><span className="ml-pill">{STAGE_LABEL[r.stage] ?? r.stage}</span></td>
                <td className="p-2">{r.status}</td><td className="p-2">{num(r.discovery_gain, 5)}</td><td className="p-2">{num(r.recent_48m_gain, 5)}</td>
                <td className="p-2">{num(r.p_value, 3)}</td><td className="p-2">{num(r.adjusted_p, 3)}</td><td className="p-2">{r.trials ?? '—'}</td><td className="p-2">{when(r.recorded_at)}</td></tr>)}</tbody></table></div>
            {rows.length > 400 && <p className="text-2xs text-text-tertiary">Showing the first 400; narrow the filters to see the rest.</p>}
          </>}
      </Panel>
      {compare.length > 1 && <CompareCandidates ids={compare} />}
      {open && <CandidateReport id={open} />}
    </div>
  );
}

function CompareCandidates({ ids }: { ids: string[] }) {
  return (
    <Panel title="Side-by-side comparison" sub="The same recorded fields for each selected candidate.">
      <div className="ml-grid-12">{ids.map((id) => <div key={id} className={ids.length === 2 ? 'ml-span-6' : 'ml-span-4'}><MiniReport id={id} /></div>)}</div>
    </Panel>
  );
}

function MiniReport({ id }: { id: string }) {
  const q = useCandidateReportQ(id); const r = q.data;
  if (q.isError) return <Failed what="this report" error={q.error} />;
  if (!r) return <Loading what="report" />;
  const h = r.historical ?? {};
  return <div className="text-xs space-y-1"><b className="break-all">{r.factor}</b><p>{r.task} · {STAGE_LABEL[r.stage] ?? r.stage} · {r.decision}</p>
    <p>Earlier / recent gain {num(h.discovery_gain, 5)} / {num(h.recent_48m_gain, 5)}</p><p>p {num(h.p_value, 3)} · adjusted {num(h.adjusted_p, 3)} · {h.trials_searched ?? '—'} trials</p>
    <p>Candidate Brier {num(h.metrics?.candidate?.brier)} vs baseline {num(h.metrics?.baseline?.brier)}</p>
    <p className="text-text-tertiary">{r.requirements.filter((q2) => q2.status !== 'passed').length} unmet requirement(s)</p></div>;
}

export function CandidateReport({ id }: { id: string }) {
  const q = useCandidateReportQ(id); const r = q.data;
  const t = chartTheme();
  const exportJson = () => r && download(`candidate_${id}.json`, JSON.stringify(r, null, 2), 'application/json');
  if (q.isError) return <Panel title="Decision report"><Failed what="this decision report" error={q.error} /></Panel>;
  if (!r) return <Panel title="Decision report"><Loading what="decision report" /></Panel>;
  const h = r.historical;
  const comp = r.comparison;
  const exclusions = comp?.exclusions ? Object.entries(comp.exclusions).flatMap(([side, v]) => Object.entries(v).map(([k, n]) => ({ side, k, n }))) : [];
  return (
    <Panel title={`Decision report · ${r.factor}`} sub={`${r.kind === 'shadow' ? 'Frozen shadow candidate' : 'Screened recipe'} for ${r.task} · stage: ${STAGE_LABEL[r.stage] ?? r.stage}`}
      actions={<button className="ml-btn" onClick={exportJson}>Export JSON</button>}>
      <div className="text-xs space-y-3">
        <p role="status" className={r.decision === 'eligible' ? 'text-green' : 'text-amber'}>{r.explanation}</p>
        <section aria-label="Promotion requirements"><b>Promotion requirements</b>
          <table className="w-full mt-1"><tbody>{r.requirements.map((q2) => <tr key={q2.key} className="border-t border-border align-top">
            <td className="p-1 w-48">{q2.label}</td><td className="p-1"><span className="ml-pill" data-tone={STATUS_TONE[q2.status]}>{q2.status.replace('_', ' ')}</span></td><td className="p-1">{q2.reason}</td></tr>)}</tbody></table>
          <p className="mt-1"><b>Next action:</b> {r.next_action}</p>
          {!!r.diagnosis?.length && <div className="mt-2"><b>Why it is held</b><table className="w-full mt-1"><thead><tr>{['Requirement', 'Diagnosis', 'Evidence', 'Next action', 'Time alone resolves it'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{r.diagnosis.map((g) => <tr key={g.requirement} className="border-t border-border align-top"><td className="p-1">{g.label}</td><td className="p-1">{g.category}</td><td className="p-1">{g.evidence}</td>
              <td className="p-1">{g.next_action}</td><td className="p-1">{g.time_resolvable ? 'yes' : 'no'}</td></tr>)}</tbody></table></div>}
          {r.policy_version && <p className="text-text-tertiary">Gate {r.policy_version} · evidence {String(r.evidence_digest).slice(0, 12)}</p>}</section>
        <section aria-label="Definition"><b>Hypothesis and factor definition</b>
          <p>Recipe {r.definition.recipe ?? '—'} over {(r.definition.sources ?? []).join(', ') || '—'}; task inputs {(r.definition.task_inputs ?? []).join(', ') || '—'}.</p>
          {r.definition.hypothesis ? <p>{r.definition.hypothesis.hypothesis} <span className="text-text-tertiary">Reject if: {r.definition.hypothesis.rejection_criterion}</span></p> : <p className="text-text-tertiary">No recorded hypothesis (deterministic grammar recipe).</p>}
          {r.definition.agent_recipe && <p className="text-text-tertiary">Provider-designed recipe: {r.definition.agent_recipe.operation} window {r.definition.agent_recipe.window}. {r.definition.agent_recipe.hypothesis}</p>}</section>
        <section aria-label="Lineage"><b>Data and model lineage</b>
          <p>Run {String(r.lineage.run_id ?? '—').slice(0, 12)} · protocol {r.lineage.protocol ?? '—'} · data contract {r.lineage.data_contract ? String(r.lineage.data_contract.digest).slice(0, 12) : 'not recorded (run predates contracts)'}
            {r.lineage.job ? <> · job <button className="underline" onClick={() => setMlTab('jobs')}>{String(r.lineage.job.id).slice(0, 8)} ({r.lineage.job.state})</button></> : null}
            {' '}· <button className="underline" onClick={() => setMlTab('experiments')}>open experiment</button></p>
          {r.lineage.model_digest && <p>Model {String(r.lineage.model_digest).slice(0, 12)} · generation {r.lineage.generation}{r.lineage.retrain_of ? ` (retrain of ${String(r.lineage.retrain_of).slice(0, 10)})` : ''} · input snapshot {String(r.lineage.input_snapshot ?? '—').slice(0, 12)}</p>}</section>
        <section aria-label="Historical evidence"><b>Historical evidence (development)</b> <span className="text-text-tertiary">{r.historical_note}</span>
          {h ? <><p>{h.status}{h.evaluation_months ? ` · ${h.evaluation_months} months ${h.from}–${h.to} · ${h.positives ?? '—'} positives` : ''}</p>
            <p>Earlier gain {num(h.discovery_gain, 5)} · recent 48m {num(h.recent_48m_gain, 5)} · 90% block-bootstrap interval {h.gain_ci90 ? `${num(h.gain_ci90[0], 5)} … ${num(h.gain_ci90[1], 5)}` : '—'} · p {num(h.p_value, 3)} · adjusted {num(h.adjusted_p, 3)} over {h.trials_searched ?? '—'} trials</p>
            {h.metrics && <p>Brier: base rate {num(h.metrics.base_rate?.brier)}, baseline {num(h.metrics.baseline?.brier)}, with factor {num(h.metrics.candidate?.brier)} · calibration ECE {num(h.calibration?.ece, 3)}</p>}</> : <p>No screening record.</p>}
          {r.evaluation_history.length > 1 && <p className="text-text-tertiary">Evaluated {r.evaluation_history.length} times: {r.evaluation_history.map((e) => `${String(e.run_id).slice(0, 8)} ${e.status}`).join('; ')}.</p>}</section>
        <section aria-label="Prospective evidence"><b>Prospective evidence</b>
          {r.prospective ? <p>{r.prospective.forecasts} forecasts issued · {r.prospective.matured_outcomes} matured · {r.prospective.pending} pending · calibration {r.prospective.calibration?.calibration} · coverage {r.prospective.coverage?.coverage_state ?? r.prospective.coverage?.reason}
            {r.earliest_maturity ? ` · earliest pending outcome month ${r.earliest_maturity}` : ''}</p> : <p className="text-text-tertiary">None: never enrolled in shadow, so no prospective forecast exists.</p>}
          {r.maturity_note && <p className="text-text-tertiary">{r.maturity_note}</p>}</section>
        <section aria-label="Matched incumbent comparison"><b>Matched incumbent comparison</b>
          {comp?.counts ? <>
            <p>{comp.available ? `${comp.origins} paired months ${comp.from}–${comp.to}: candidate Brier ${num(comp.candidate_brier)} vs incumbent ${num(comp.incumbent_brier)}` : 'No paired months yet.'} ({comp.counts.candidate_forecasts} candidate and {comp.counts.incumbent_forecasts} incumbent forecasts considered)</p>
            {r.test?.n ? <p>Policy test: n {r.test.n}{r.test.relative_brier_gain != null ? ` · relative gain ${pct(r.test.relative_brier_gain)} · interval ${num(r.test.interval?.[0], 5)} … ${num(r.test.interval?.[1], 5)} at alpha ${num(r.test.alpha, 4)} · attempt ${r.test.attempt}` : ''} · {r.test.status}</p> : null}
            {exclusions.length ? <><EChart height={Math.max(120, exclusions.length * 22 + 40)} ariaLabel="Excluded forecasts by reason" option={{ tooltip: { trigger: 'item' }, grid: { left: 210, right: 20, top: 10, bottom: 24 },
              xAxis: { type: 'value', name: 'forecasts', ...axisStyle(t) }, yAxis: { type: 'category', data: exclusions.map((x) => `${x.side}: ${x.k.replace(/_/g, ' ')}`), ...axisStyle(t) },
              series: [{ type: 'bar', data: exclusions.map((x) => x.n), itemStyle: { color: t.series[2], borderRadius: 3 }, barMaxWidth: 14 }] }} />
              <p className="text-2xs text-text-tertiary">Excluded forecasts by reason under {comp.rule}</p></> : <p className="text-text-tertiary">No exclusions recorded.</p>}
          </> : <p className="text-text-tertiary">Not reached: comparison requires an enrolled shadow candidate.</p>}</section>
      </div>
    </Panel>
  );
}

// ── Data revision explorer ─────────────────────────────────────────────────────
export function RevisionExplorer() {
  const cat = useCatalogueQ();
  const [series, setSeries] = useState<string | null>(null), [period, setPeriod] = useState<string | null>(null), [cutoff, setCutoff] = useState('');
  const periods = usePeriodsQ(series);
  const cutIso = cutoff ? new Date(cutoff).toISOString() : null;
  const rev = useRevisionsQ(series, period, cutIso);
  const t = chartTheme();
  const keys = (cat.data?.series ?? []).map((s) => s.key);
  const per = periods.data?.periods ?? [];
  const d = rev.data;
  return (
    <Panel title="Data revision explorer" sub="Pick a series and an observation month: first receipt, every later revision, and the value known at a chosen cutoff. Only receipts recorded by this archive are vintages; earlier history is revised data.">
      {cat.isError ? <Failed what="the series list" error={cat.error} /> : !cat.data ? <Loading what="series" /> : !keys.length
        ? <Unavailable fallback="No series recorded yet. The next discovery run records receipts for every input." className="text-xs text-text-tertiary" />
        : <div className="text-xs space-y-2">
          <div className="flex flex-wrap gap-2 items-end">
            <label>Series<select className="block h-7 bg-surface-2 border border-border rounded" value={series ?? ''} onChange={(e) => { setSeries(e.target.value || null); setPeriod(null); }}>
              <option value="">Choose…</option>{keys.map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
            <label>Observation month<select className="block h-7 bg-surface-2 border border-border rounded" value={period ?? ''} disabled={!per.length} onChange={(e) => setPeriod(e.target.value || null)}>
              <option value="">{series ? (periods.isLoading ? 'Loading…' : per.length ? 'Choose…' : 'No receipts') : '—'}</option>
              {[...per].reverse().map((p) => <option key={p.period} value={p.period}>{p.period}{p.r ? ` (${p.r} revision${p.r > 1 ? 's' : ''})` : ''}</option>)}</select></label>
            <label>As known at (your local time)<input type="datetime-local" className="block h-7 bg-surface-2 border border-border rounded" value={cutoff} onChange={(e) => setCutoff(e.target.value)} /></label>
            {series && per.length > 0 && <span className="text-text-tertiary">{per.length} months recorded · {per.filter((p) => p.r).length} revised · receipts since {when(per.reduce((a: string, p) => (a && a < p.first ? a : p.first), ''))}</span>}
          </div>
          {!series ? <p className="text-text-tertiary">Choose a series to begin.</p> : !period ? <p className="text-text-tertiary">Choose an observation month.</p>
            : rev.isError ? <Failed what="revision history" error={rev.error} /> : !d ? <Loading what="revision history" /> : !d.history.length
              ? <Unavailable fallback={d.note} className="text-xs text-text-tertiary" />
              : <>
                <div className="grid gap-2 md:grid-cols-3">
                  {([['First observed', d.first], [cutoff ? `Known at ${when(cutIso)} UTC` : 'Known at cutoff', d.as_known_at], ['Latest', d.latest]] as [string, Receipt | null | undefined][]).map(([label, e]) =>
                    <div key={label} className="ml-inspection-card"><b>{label}</b><p className="text-base font-mono">{e ? num(e.value, 4) : cutoff ? 'not yet received' : 'pick a cutoff'}</p>
                      {e && <p className="text-text-tertiary">received {when(e.received_at)} UTC · released {e.released_at ? when(e.released_at) + ' UTC' : 'unknown'}</p>}</div>)}
                </div>
                <EChart height={200} ariaLabel="Recorded values for this observation month by receipt time" option={{ tooltip: { trigger: 'axis' }, grid: { left: 60, right: 20, top: 20, bottom: 30 },
                  xAxis: { type: 'time', ...axisStyle(t) }, yAxis: { type: 'value', scale: true, ...axisStyle(t) },
                  series: [{ type: 'line', step: 'end', data: d.history.map((h) => [h.received_at, h.value]), itemStyle: { color: t.series[0] }, symbolSize: 7,
                    markLine: cutIso ? { symbol: 'none', label: { formatter: 'cutoff' }, data: [{ xAxis: cutIso }] } : undefined }] }} />
                <p className="text-2xs text-text-tertiary">Value of {d.series} for {d.period} as recorded at each receipt (step line). Class: {d.availability ?? 'unknown'} — {d.availability_note ?? ''}</p>
                <table className="w-full"><thead><tr>{['#', 'Received (UTC)', 'Released (UTC)', 'Value', 'Replaced', 'Kind', 'Flags', 'Provenance'].map((x) => <th key={x} className="text-left p-1">{x}</th>)}</tr></thead>
                  <tbody>{d.history.map((h) => <tr key={h.seq} className="border-t border-border"><td className="p-1">{h.seq}</td><td className="p-1">{when(h.received_at)}</td>
                    <td className="p-1">{h.released_at ? `${when(h.released_at)} (provider)` : 'unknown'}</td><td className="p-1 font-mono">{num(h.value, 4)}</td>
                    <td className="p-1 font-mono">{num(h.previous_value, 4)}</td><td className="p-1">{h.kind}</td>
                    <td className="p-1">{[h.out_of_order && 'out of order', h.tie && 'timestamp tie'].filter(Boolean).join(', ') || '—'}</td>
                    <td className="p-1">{h.provenance === 'migrated_v1_revision_incomplete' ? 'migrated v1 (incomplete history)' : h.provenance.replace(/_/g, ' ')}</td></tr>)}</tbody></table>
                <p className="text-text-tertiary">Used by: {Object.entries(d.usage ?? {}).map(([v, u]) => `version ${v.slice(0, 10)} → ${u.runs.length} run(s)${u.shadow_candidates.length ? `, ${u.shadow_candidates.length} candidate(s)` : ''}`).join('; ') || 'no recorded run'}.</p>
                {d.migration?.migration && <p className="text-text-tertiary">{d.migration.migration.note}</p>}
                <p className="text-text-tertiary">{d.note}</p>
              </>}
        </div>}
    </Panel>
  );
}

// ── Retraining, campaigns and matched comparisons ──────────────────────────────
export function RetrainingPanel() {
  const q = useRetrainingQ(); const d = q.data;
  const [msg, setMsg] = useState<string | null>(null);
  const control = async (action: 'pause' | 'resume') => {
    try { await send(`/api/v1/ml/retraining/${action}`, 'POST', { reason: action === 'pause' ? 'Paused from the ML workspace' : 'Resumed from the ML workspace' }); setMsg(action === 'pause' ? 'Retraining paused.' : 'Retraining resumed.'); }
    catch (e) { setMsg(`Not applied: ${errText(e)}`); }
  };
  const runCheck = async () => {
    try { const r = await send<JobSubmitResponse>('/api/v1/ml/jobs', 'POST', { kind: 'retrain_check', config: {} }); setMsg(r.created ? 'Retraining check queued under Jobs & health.' : `Not queued again: ${r.reason}`); }
    catch (e) { setMsg(`Rejected: ${errText(e)}`); }
  };
  return (
    <Panel title="Retraining" sub="Daily evidence check per active shadow candidate: matured labels, sustained drift, sustained deterioration. Data-quality incidents are investigated, not retrained. A retrain is a new shadow generation; production is unchanged."
      actions={d && <div className="flex gap-1"><button className="ml-btn" onClick={() => void runCheck()}>Run check</button>
        <button className="ml-btn" onClick={() => void control(d.paused ? 'resume' : 'pause')}>{d.paused ? 'Resume' : 'Pause'}</button></div>}>
      {msg && <p role="status" className="text-xs mb-2">{msg}</p>}
      {q.isError ? <Failed what="retraining status" error={q.error} /> : !d ? <Loading what="retraining status" /> : <div className="text-xs space-y-2">
        <p>{d.paused ? <span className="text-amber">Paused by {d.paused.by} at {when(d.paused.at)}: {d.paused.reason}</span> : 'Active.'} Thresholds ({d.config.policy_version}): {d.config.new_matured_labels} new labels; drift |z| ≥ {d.config.drift_z_high} for {d.config.sustained_checks} checks (resets below {d.config.drift_z_low}); cooldown {d.config.cooldown_days} days; at most {d.config.max_retrains_per_day} retrains a day.</p>
        {d.candidates.length ? <table className="w-full"><thead><tr>{['Candidate', 'Last check', 'Decision', 'New labels', 'Max drift |z|', 'Streaks (drift / perf)', 'Reasons or incidents'].map((x) => <th key={x} className="text-left p-1">{x}</th>)}</tr></thead>
          <tbody>{d.candidates.map((c) => <tr key={c.candidate} className="border-t border-border"><td className="p-1 font-mono">{c.candidate.slice(0, 10)}</td><td className="p-1">{when(c.last_check_at)}</td>
            <td className="p-1">{c.last?.decision}</td><td className="p-1">{c.last?.new_labels}</td><td className="p-1">{num(c.last?.max_drift_z, 2)}</td><td className="p-1">{c.drift_streak} / {c.perf_streak}</td>
            <td className="p-1">{(c.last?.reasons?.length ? c.last.reasons : c.last?.incidents ?? []).join('; ') || '—'}</td></tr>)}</tbody></table>
          : <p className="text-text-tertiary">No active shadow candidate to monitor: no recipe has passed screening, so nothing can be retrained.</p>}
      </div>}
    </Panel>
  );
}

export function ComparisonsPanel() {
  const q = useComparisonsQ();
  const [task, setTask] = useState('recession_12m'), [factor, setFactor] = useState(''), [msg, setMsg] = useState<string | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const t = chartTheme();
  const submit = async (kind: string, config: Record<string, unknown>) => {
    try { const r = await send<JobSubmitResponse>('/api/v1/ml/jobs', 'POST', { kind, config }); setMsg(r.created ? `${r.job.label} queued under Jobs & health.` : `Not queued again: ${r.reason}`); }
    catch (e) { setMsg(`Rejected: ${errText(e)}`); }
  };
  const list = q.data?.comparisons ?? [];
  const c = list.find((x) => x.comparison_id === pick) ?? list[0];
  const models = c?.result?.models ? Object.entries(c.result.models) : [];
  return (
    <Panel title="Matched model comparison" sub="Base rate, regularized logistic, shallow boosting and the engine's bagged neural network on identical rows, origins, information, scaling and label purge — each with and without the factor. Cost is CPU time.">
      <div className="flex flex-wrap gap-2 items-end text-xs">
        <label>Task<select className="block h-7 bg-surface-2 border border-border rounded" value={task} onChange={(e) => setTask(e.target.value)}>
          {['recession_12m', 'spx_drawdown_6m', 'yields_up_3m', 'inflation_up_3m', 'oil_up_3m', 'unemployment_up_6m'].map((x) => <option key={x}>{x}</option>)}</select></label>
        <label>Factor recipe (optional)<input className="block h-7 px-2 bg-surface-2 border border-border rounded" value={factor} placeholder="e.g. ff:surprise24" onChange={(e) => setFactor(e.target.value)} /></label>
        <button className="ml-btn" onClick={() => void submit('model_comparison', factor ? { task, factor } : { task })}>Run comparison</button>
        {c && <button className="ml-btn" onClick={() => void submit('comparison_replay', { comparison_id: c.comparison_id })}>Replay selected</button>}
      </div>
      {msg && <p role="status" className="text-xs mt-2">{msg}</p>}
      {q.isError ? <Failed what="comparisons" error={q.error} /> : !q.data ? <Loading what="comparisons" /> : !list.length
        ? <p className="text-xs text-text-tertiary mt-2">No matched comparison recorded yet.</p>
        : <div className="text-xs mt-2 space-y-2">
          <select aria-label="Recorded comparison" className="h-7 bg-surface-2 border border-border rounded" value={c?.comparison_id} onChange={(e) => setPick(e.target.value)}>
            {list.map((x) => <option key={x.comparison_id} value={x.comparison_id}>{x.task}{x.factor ? ` + ${x.factor}` : ''} · {when(x.at)}</option>)}</select>
          {!c.result.available ? <p className="text-amber">{c.result.reason}</p> : <>
            <EChart height={260} ariaLabel="Brier score by model, matched comparison" option={{ tooltip: { trigger: 'axis' }, legend: { top: 0 }, grid: { left: 150, right: 20, top: 30, bottom: 30 },
              xAxis: { type: 'value', name: 'Brier (lower is better)', nameLocation: 'middle', nameGap: 22, scale: true, ...axisStyle(t) }, yAxis: { type: 'category', data: models.map(([k]) => k), ...axisStyle(t) },
              series: [{ name: 'Brier', type: 'bar', data: models.map(([, m]) => m.brier), itemStyle: { color: t.series[0], borderRadius: 3 }, barMaxWidth: 12 }] }} />
            <p className="text-2xs text-text-tertiary">{c.result.months} matched months {c.result.from}–{c.result.to}, {c.result.positives} positive outcomes. Development data (revised history). {c.result.rules}</p>
            <table className="w-full"><thead><tr>{['Model', 'Brier', 'Log loss', 'AUC', 'Fit CPU s', 'Predict CPU s', 'Refits'].map((x) => <th key={x} className="text-left p-1">{x}</th>)}</tr></thead>
              <tbody>{models.map(([k, m]) => <tr key={k} className="border-t border-border"><td className="p-1">{k}</td><td className="p-1">{num(m.brier)}</td><td className="p-1">{num(m.log_loss)}</td>
                <td className="p-1">{num(m.auc, 3)}</td><td className="p-1">{num(m.cost.fit_seconds, 2)}</td><td className="p-1">{num(m.cost.predict_seconds, 3)}</td><td className="p-1">{m.cost.fits}</td></tr>)}</tbody></table>
            <p>Snapshot {String(c.snapshot).slice(0, 12)} · wall {c.wall_seconds}s · {c.replays?.[0] ? `last replay ${c.replays[0].matches ? 'reproduced every metric' : 'found differences'}` : 'not replayed yet'}</p>
          </>}
          <details><summary>Models that cannot join this matched comparison</summary>
            <ul className="list-disc pl-4">{Object.entries(q.data.excluded_models).map(([k, v]) => <li key={k}><b>{k}</b>: {String(v)}</li>)}</ul></details>
        </div>}
    </Panel>
  );
}
