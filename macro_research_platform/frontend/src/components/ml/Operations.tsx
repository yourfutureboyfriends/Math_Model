/** Research operations views: durable jobs and system health, data contracts, experiments and shadow forecasts.
 *  Every number here is read from the persisted job store, research ledger or serving store through
 *  api/routers/ml_platform.py — nothing is simulated, and an absent record is shown as absent. */
import { useMemo, useState } from 'react';
import { fixedDp, pct } from '@/lib/format';
import { GlanceStrip, type GlanceTile } from '@/components/ui/GlanceStrip';
import { Unavailable } from '@/components/ui/Unavailable';
import { EChart } from './ui/EChart';
import { axisStyle, chartTheme } from './ui/chartHelpers';
import { Panel } from './ui/Controls';
import { setMlTab } from './mlShared';
import {
  send, useCatalogueQ, useExperimentQ, useExperimentsQ, useForecastsQ, useHypothesesQ, useJobLogQ, useJobQ, useJobsQ,
  useOpsHealthQ, useStorageQ, useTargetsQ,
} from './api';
import type { EvaluationResult, JobCancelResponse, JobSubmitResponse, ShadowForecast } from '@/types/mlOps';

const short = (s?: string | null, n = 10) => (s ? String(s).slice(0, n) : '—');
const when = (s?: string | null) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—');
const bytes = (n?: number | null) => (n == null ? '—' : n > 1e9 ? `${fixedDp(n / 1e9, 2)} GB` : n > 1e6 ? `${fixedDp(n / 1e6, 1)} MB` : `${fixedDp(n / 1e3, 0)} kB`);
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const STATE_TONE: Record<string, string> = { completed: 'prod', running: 'eligible', queued: 'shadow', failed: 'bad', interrupted: 'bad', cancelled: 'shadow' };

function Loading({ what }: { what: string }) { return <p className="text-xs text-text-tertiary" role="status">Loading {what}…</p>; }
function Failed({ what, error }: { what: string; error: unknown }) {
  const m = errText(error);
  return <p role="alert" className="text-xs text-red">{/401|Authentication/.test(m) ? `Sign in to see ${what}.` : /403/.test(m) ? `Your role cannot see ${what}.` : `${what} unavailable: ${m}`}</p>;
}

// ── Jobs & health ────────────────────────────────────────────────────────────
const SUBMIT: { kind: string; label: string; config?: Record<string, unknown>; hint: string }[] = [
  { kind: 'factor_discovery', label: 'Run discovery', hint: 'Bounded monthly research run (pm or quant). Resumes if a worker is lost.' },
  { kind: 'factor_shadow', label: 'Shadow update', hint: 'Issue due shadow forecasts and score matured outcomes.' },
  { kind: 'native_fit', label: 'Refit task models', hint: 'Refit every native task model in the background worker (pm or quant). The last valid results keep serving until the new ones publish; an active fit is reused.' },
  { kind: 'artifact_verify', label: 'Verify artifacts', hint: 'Recompute every snapshot hash; report corrupt or missing files.' },
  { kind: 'artifact_retention', label: 'Retention dry run', config: { apply: false, older_than_days: 30 }, hint: 'List unreferenced snapshots older than 30 days. Deletes nothing.' },
];

export function JobsHealth() {
  const jobs = useJobsQ(), health = useOpsHealthQ();
  const [selected, setSelected] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const submit = async (kind: string, config?: Record<string, unknown>) => {
    setPending(kind);
    try {
      const r = await send<JobSubmitResponse>('/api/v1/ml/jobs', 'POST', { kind, config: config ?? {} });
      setMessage(r.created ? `Queued ${r.job.label} (${short(r.job.id, 8)}).` : `Not queued again: ${r.reason}. Showing job ${short(r.job.id, 8)}.`);
      setSelected(r.job.id);
    } catch (e) { setMessage(`Rejected: ${errText(e)}`); } finally { setPending(null); }
  };
  const h = health.data;
  const tiles: GlanceTile[] = h ? [
    { key: 'worker', label: 'Job worker', value: h.jobs.worker.alive ? 'Alive' : 'Down', tone: h.jobs.worker.alive ? 'good' : 'bad',
      sub: h.jobs.worker.last_heartbeat ? `heartbeat ${when(h.jobs.worker.last_heartbeat)}` : 'no heartbeat recorded', open: () => setMlTab('jobs') },
    { key: 'queue', label: 'Running / queued', value: `${h.jobs.queue.running} / ${h.jobs.queue.queued}`, tone: h.jobs.queue.queued > 3 ? 'warn' : 'neutral',
      sub: h.jobs.oldest_queued_age_s != null ? `oldest waiting ${Math.round(h.jobs.oldest_queued_age_s / 60)} min` : 'nothing waiting', open: () => setMlTab('jobs') },
    { key: 'fail', label: 'Failed or interrupted', value: String((h.jobs.queue.failed ?? 0) + (h.jobs.queue.interrupted ?? 0)), tone: (h.jobs.queue.failed ?? 0) + (h.jobs.queue.interrupted ?? 0) ? 'warn' : 'good',
      sub: h.jobs.recent_failures?.[0] ? short(h.jobs.recent_failures[0].error, 60) : 'none recorded', open: () => setMlTab('jobs') },
    { key: 'storage', label: 'Research storage', value: pct(h.jobs.storage.share), tone: h.jobs.storage.share > .8 ? 'bad' : h.jobs.storage.share > .6 ? 'warn' : 'good',
      sub: `${bytes(h.jobs.storage.used_bytes)} of ${bytes(h.jobs.storage.quota_bytes)}`, open: () => setMlTab('jobs') },
    { key: 'provider', label: 'AI provider', value: h.provider.recent_failures.length ? `${h.provider.recent_failures.length} failed` : h.provider.last_success ? 'Answered' : 'Unused',
      tone: h.provider.recent_failures.length ? 'warn' : 'neutral', sub: h.provider.last_success ? `last success ${when(h.provider.last_success)}` : 'deterministic fallback in use', open: () => setMlTab('experiments') },
    { key: 'data', label: 'Dataset quality', value: h.datasets.quality_failures ? `${h.datasets.quality_failures.length} failing` : 'None yet',
      tone: h.datasets.quality_failures?.length ? 'warn' : 'neutral', sub: h.datasets.as_of ? `contract ${when(h.datasets.as_of)}` : 'next run records one', open: () => setMlTab('data') },
    { key: 'integrity', label: 'Artifact integrity', value: h.artifact_integrity.ok == null ? 'Unchecked' : h.artifact_integrity.ok ? 'Verified' : 'Problems',
      tone: h.artifact_integrity.ok == null ? 'neutral' : h.artifact_integrity.ok ? 'good' : 'bad',
      sub: h.artifact_integrity.checked_at ? `${h.artifact_integrity.checked} snapshots · ${when(h.artifact_integrity.checked_at)}` : 'run Verify artifacts', open: () => setMlTab('jobs') },
  ] : [];
  const rows = jobs.data?.jobs ?? [];
  return (
    <div className="space-y-2.5">
      {health.isError ? <Failed what="system health" error={health.error} /> : h ? <GlanceStrip label="Research operations" tiles={tiles}
        note={h.jobs.worker.alive ? null : 'No job worker heartbeat: queued jobs wait until the API process starts its supervisor (see docs/ML_OPERATIONS.md).'} /> : <Loading what="system health" />}
      <Panel title="Start a job" sub="Scheduled and manual jobs share one durable queue. An identical queued or running job is returned instead of a duplicate; the API enforces each kind's role.">
        <div className="flex flex-wrap gap-2">{SUBMIT.map((s) => <button key={s.kind} className="ml-btn" aria-description={s.hint} title={s.hint} disabled={!!pending} onClick={() => void submit(s.kind, s.config)}>{pending === s.kind ? 'Submitting…' : s.label}</button>)}</div>
        {message && <p role="status" className="text-xs mt-2">{message}</p>}
      </Panel>
      <Panel bodyClass="ml-scroll" title="Jobs" sub="Persisted job history. States: queued, running, completed, failed, cancelled, interrupted. Select a job for its timeline and worker output.">
        {jobs.isError ? <Failed what="jobs" error={jobs.error} /> : !jobs.data ? <Loading what="jobs" /> : !rows.length
          ? <Unavailable fallback="No jobs recorded yet. Start one above, or wait for the schedule (discovery on the 3rd at 07:30 UTC, shadow update daily at 08:30 UTC)." className="text-xs text-text-tertiary" />
          : <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr>{['Job', 'State', 'Stage / progress', 'Attempts', 'Owner', 'Created', 'Finished', 'Reason'].map((x) => <th key={x} className="text-left p-2">{x}</th>)}</tr></thead>
            <tbody>{rows.map((j) => <tr key={j.id} className={`border-t border-border align-top cursor-pointer ${selected === j.id ? 'bg-surface-3' : ''}`} tabIndex={0}
              onClick={() => setSelected(j.id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(j.id); } }} aria-selected={selected === j.id}>
              <td className="p-2">{j.label}<p className="text-text-tertiary font-mono">{short(j.id, 8)}</p></td>
              <td className="p-2"><span className="ml-pill" data-tone={STATE_TONE[j.state]}>{j.state}</span>{j.cancel_requested && j.state === 'running' ? <p className="text-text-tertiary">stopping…</p> : null}</td>
              <td className="p-2">{j.stage}{j.progress != null && j.state === 'running' ? <div className="h-1 mt-1 bg-surface-3 rounded" role="progressbar" aria-valuenow={Math.round(j.progress * 100)} aria-valuemin={0} aria-valuemax={100}><div className="h-1 bg-bloomberg rounded" style={{ width: `${Math.round(j.progress * 100)}%` }} /></div> : null}<p className="text-text-tertiary">{j.message}</p></td>
              <td className="p-2">{j.attempts}/{j.max_attempts}</td>
              <td className="p-2">{j.owner}<p className="text-text-tertiary">{j.source}</p></td>
              <td className="p-2">{when(j.created_at)}</td><td className="p-2">{when(j.finished_at)}</td>
              <td className="p-2 max-w-xs break-words">{j.error ?? '—'}</td></tr>)}</tbody></table></div>}
      </Panel>
      {selected && <JobDetail id={selected} onMessage={setMessage} />}
      {h && <Panel title="Limits and budgets" sub="Applied to every job process and its children.">
        <ul className="text-xs list-disc pl-4 space-y-1">
          <li>At most {h.jobs.limits.max_running} jobs at once, one per exclusive group (research, replay, storage).</li>
          <li>Lease {h.jobs.limits.lease_seconds}s renewed by the supervisor; an expired lease is recovered with bounded retries.</li>
          <li>CPU: {h.jobs.limits.cpu}. Memory: {h.jobs.limits.memory}.</li>
          <li>Storage quota {bytes(h.jobs.storage.quota_bytes)} for the research directory, checked before a job starts.</li>
          {Object.entries(h.jobs.kinds).map(([k, v]) => <li key={k}>{v.label}: timeout {Math.round(v.timeout_s / 60)} min, {v.max_attempts} attempt(s), roles {v.roles.join('/')}.</li>)}
        </ul>
        {h.serving && !h.serving.error && <p className="text-xs mt-2">Serving: {h.serving.pointers} factor champion(s); {h.serving.recent_inferences} logged inference(s){h.serving.median_latency_ms != null ? `, median ${fixedDp(h.serving.median_latency_ms, 1)} ms` : ''}; {h.serving.recent_fallbacks?.length ?? 0} recent fallback(s).</p>}
        {!!h.training_failures?.length && <p className="text-xs mt-2 text-amber">Recent research task failures: {h.training_failures.map((f) => `${f.task} (${f.reason})`).join(', ')}</p>}
      </Panel>}
    </div>
  );
}

function JobDetail({ id, onMessage }: { id: string; onMessage: (m: string) => void }) {
  const job = useJobQ(id), log = useJobLogQ(id);
  const [pending, setPending] = useState(false);
  const j = job.data;
  const cancel = async () => {
    setPending(true);
    try { const r = await send<JobCancelResponse>(`/api/v1/ml/jobs/${id}/cancel`, 'POST'); onMessage(r.decision === 'applied' ? 'Cancelled before it started.' : r.decision === 'requested' ? 'Cancellation requested; the worker and its child processes are being stopped.' : `Not cancelled: ${r.reason}`); }
    catch (e) { onMessage(`Cancel refused: ${errText(e)}`); } finally { setPending(false); void job.refetch(); }
  };
  return (
    <Panel title={j ? `${j.label} · ${short(id, 8)}` : 'Job'} sub={j ? `Owner ${j.owner} · ${j.source} · budget: timeout ${Math.round(j.budget.timeout_s / 60)} min, ${j.budget.memory_mb} MB, ${j.budget.cpu_seconds} CPU s` : undefined}
      actions={j && ['queued', 'running'].includes(j.state) ? <button className="ml-btn" disabled={pending || j.cancel_requested} onClick={() => void cancel()}>{j.cancel_requested ? 'Stopping…' : 'Cancel job'}</button> : null}>
      {job.isError ? <Failed what="this job" error={job.error} /> : !j ? <Loading what="job" /> : <div className="ml-grid-12 text-xs">
        <div className="ml-span-6"><b>Timeline</b><ol className="mt-1 space-y-1">{j.events.map((e, i) => <li key={i}><span className="font-mono text-text-tertiary">{when(e.at)}</span> {e.state ? <span className="ml-pill" data-tone={STATE_TONE[e.state]}>{e.state}</span> : <span className="text-text-tertiary">{e.stage}</span>} {e.message}</li>)}</ol>
          {j.result != null && <><b className="block mt-3">Result</b><pre className="mt-1 whitespace-pre-wrap break-words text-2xs bg-surface-2 p-2 rounded max-h-60 overflow-auto">{JSON.stringify(j.result, null, 1)}</pre></>}
          {j.config && Object.keys(j.config).length ? <p className="mt-2 text-text-tertiary">Config: {JSON.stringify(j.config)}</p> : null}</div>
        <div className="ml-span-6"><b>Worker output</b>{log.data?.lines?.length ? <pre className="mt-1 whitespace-pre-wrap break-words text-2xs bg-surface-2 p-2 rounded max-h-72 overflow-auto">{log.data.lines.join('\n')}</pre> : <p className="text-text-tertiary mt-1">{log.isError ? 'Log unavailable.' : 'No output recorded.'}</p>}</div>
      </div>}
    </Panel>
  );
}

// ── Data contracts ───────────────────────────────────────────────────────────
const CLASS_LABEL: Record<string, string> = { point_in_time_vintage: 'Point-in-time vintage', market_unrevised: 'Market (unrevised)', revised_lagged: 'Revised, lagged approximation', synthetic_fixture: 'Synthetic fixture' };

export function DataContracts() {
  const cat = useCatalogueQ(), targets = useTargetsQ();
  const [filter, setFilter] = useState(''), [klass, setKlass] = useState('all');
  const rows = useMemo(() => (cat.data?.series ?? []).filter((s) => (klass === 'all' || s.availability === klass) && (!filter || `${s.key} ${s.provider} ${s.series_id}`.toLowerCase().includes(filter.toLowerCase()))), [cat.data, filter, klass]);
  const counts: Record<string, number> = {};
  for (const s of cat.data?.series ?? []) counts[s.availability] = (counts[s.availability] ?? 0) + 1;
  const t = chartTheme();
  return (
    <div className="space-y-2.5">
      <Panel title="Research input catalogue" sub="Every series that enters factor research, with its contract. The class says how far its timing can be trusted; a revised series shifted by a lag does not reconstruct what was known historically.">
        {cat.isError ? <Failed what="the data catalogue" error={cat.error} /> : !cat.data ? <Loading what="data contracts" /> : !cat.data.series.length
          ? <Unavailable fallback="No data contract recorded yet. The next discovery run records one for every input series." className="text-xs text-text-tertiary" />
          : <>
            <div className="ml-grid-12">
              <div className="ml-span-4"><EChart height={200} ariaLabel="Series by availability class" option={{ tooltip: { trigger: 'item' }, grid: { left: 150, right: 20, top: 10, bottom: 24 },
                xAxis: { type: 'value', ...axisStyle(t), name: 'series' }, yAxis: { type: 'category', data: Object.keys(counts).map((k) => CLASS_LABEL[k] ?? k), ...axisStyle(t) },
                series: [{ type: 'bar', data: Object.values(counts), barMaxWidth: 14, itemStyle: { color: t.series[0], borderRadius: 3 } }] }} />
                <p className="text-2xs text-text-tertiary">Series count by availability class · {cat.data.series.length} series · {cat.data.runs?.[0] ? `contract ${when(cat.data.runs[0].recorded_at)}` : ''}</p></div>
              <div className="ml-span-8 text-xs space-y-1">{Object.entries(cat.data.classes).map(([k, v]) => <p key={k}><b>{CLASS_LABEL[k] ?? k}.</b> {String(v)}</p>)}<p className="text-text-tertiary">{cat.data.note}</p></div>
            </div>
            <div className="flex flex-wrap gap-2 mt-3 items-center">
              <input aria-label="Filter series" className="ml-input text-xs px-2 h-7 bg-surface-2 border border-border rounded" placeholder="Filter series…" value={filter} onChange={(e) => setFilter(e.target.value)} />
              <select aria-label="Availability class" className="text-xs h-7 bg-surface-2 border border-border rounded" value={klass} onChange={(e) => setKlass(e.target.value)}>
                <option value="all">All classes</option>{Object.keys(counts).map((k) => <option key={k} value={k}>{CLASS_LABEL[k] ?? k}</option>)}</select>
              <span className="text-2xs text-text-tertiary">{rows.length} shown</span>
            </div>
            <div className="overflow-x-auto mt-2 max-h-[520px]"><table className="w-full text-xs"><thead className="sticky top-0 bg-surface-1"><tr>{['Series', 'Provider / id', 'Units · frequency · SA', 'Transform · lag', 'Class', 'Coverage', 'Quality', 'Version', 'Receipts'].map((x) => <th key={x} className="text-left p-2">{x}</th>)}</tr></thead>
              <tbody>{rows.map((s) => <tr key={s.key} className="border-t border-border align-top">
                <td className="p-2 break-all">{s.key}</td><td className="p-2">{s.provider}<p className="text-text-tertiary">{s.series_id}</p></td>
                <td className="p-2">{s.units ?? 'unrecorded'} · {s.frequency} · {s.seasonal_adjustment ?? 'unrecorded'}</td>
                <td className="p-2">{s.transform ?? '—'} · lag {s.lag_months ?? 'as cached'}{s.timing_limitation ? <p className="text-amber">{s.timing_limitation}</p> : null}</td>
                <td className="p-2"><span className="ml-pill">{CLASS_LABEL[s.availability] ?? s.availability}</span></td>
                <td className="p-2">{s.quality.from}–{s.quality.to}<p className="text-text-tertiary">{s.quality.observations} obs · gaps {pct(s.quality.interior_gap_share)} · {s.quality.months_behind}m behind</p></td>
                <td className="p-2">{s.quality.passed ? <span className="ml-pill" data-tone="prod">passed</span> : <span className="text-amber">{s.quality.failures.join('; ')}</span>}</td>
                <td className="p-2 font-mono">{short(s.version, 12)}<p className="text-text-tertiary">first seen {when(s.first_version_seen)}</p></td>
                <td className="p-2">{s.received_periods} periods<p className="text-text-tertiary">{s.revisions_recorded} revision(s) since {when(s.archive_started)}</p></td></tr>)}</tbody></table></div>
            <p className="text-2xs text-text-tertiary mt-2">Licences: FRED terms of use apply to FRED series (attribution, no raw redistribution); Yahoo prices are for research use only. Contracts and receipts are append-only.</p>
          </>}
      </Panel>
      <Panel title="Label contracts" sub="How each forecast question is defined, when its answer matures and how revisions are treated.">
        {targets.isError ? <Failed what="label contracts" error={targets.error} /> : !targets.data ? <Loading what="label contracts" /> :
          <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr>{['Task', 'Outcome interval', 'Earliest maturity', 'Observation policy', 'Revision policy'].map((x) => <th key={x} className="text-left p-2">{x}</th>)}</tr></thead>
            <tbody>{targets.data.targets.map((t2) => <tr key={t2.task} className="border-t border-border align-top"><td className="p-2">{t2.task}<p className="text-text-tertiary">{t2.question}</p></td><td className="p-2">{t2.outcome_interval}</td><td className="p-2">{t2.earliest_maturity}</td><td className="p-2">{t2.observation_policy}</td><td className="p-2">{t2.revision_policy}</td></tr>)}</tbody></table></div>}
      </Panel>
    </div>
  );
}

// ── Experiments & forecasts ──────────────────────────────────────────────────
const MODEL_NAME: Record<string, string> = { base_rate: 'Base rate', baseline: 'Baseline (task inputs)', candidate: 'Baseline + factor', logistic: 'Logistic', logistic_factor: 'Logistic + factor', tree: 'Shallow boosting', tree_factor: 'Shallow boosting + factor' };
const aucText = (k: string, v: number | null) => (k === 'base_rate' || v == null ? '—' : fixedDp(v, 3));
const STATUS_COLOR: Record<string, number> = { 'needs prospective validation': 2, 'not supported after multiplicity control': 1, 'not supported': 0, 'insufficient evidence': 3, 'evaluation failed': 4 };

export function ExperimentsForecasts() {
  const runs = useExperimentsQ();
  const [run, setRun] = useState<string | null>(null);
  const current = run ?? runs.data?.runs?.find((r) => r.state === 'completed')?.run_id ?? null;
  return (
    <div className="space-y-2.5">
      <Panel title="Discovery runs" sub="Each run records its code digests, environment, budgets, data contract and every candidate tried — including failures. Select a run to inspect it.">
        {runs.isError ? <Failed what="experiment runs" error={runs.error} /> : !runs.data ? <Loading what="runs" /> : !runs.data.runs.length
          ? <Unavailable fallback="No discovery run recorded yet." className="text-xs text-text-tertiary" />
          : <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr>{['Run', 'Started', 'State', 'Protocol', 'Factors / evaluations', 'Outcome', 'Code revision'].map((x) => <th key={x} className="text-left p-2">{x}</th>)}</tr></thead>
            <tbody>{runs.data.runs.map((r) => <tr key={r.run_id} tabIndex={0} aria-selected={current === r.run_id} className={`border-t border-border cursor-pointer ${current === r.run_id ? 'bg-surface-3' : ''}`}
              onClick={() => setRun(r.run_id)} onKeyDown={(e) => { if (e.key === 'Enter') setRun(r.run_id); }}>
              <td className="p-2 font-mono">{short(r.run_id, 12)}</td><td className="p-2">{when(r.started_at)}</td>
              <td className="p-2"><span className="ml-pill" data-tone={r.state === 'completed' ? 'prod' : r.state === 'failed' ? 'bad' : 'shadow'}>{r.state}</span>{r.failure ? <p className="text-text-tertiary">{r.failure}</p> : null}</td>
              <td className="p-2">{r.protocol ?? '—'}</td><td className="p-2">{r.tested_factors ?? '—'} / {r.results}</td>
              <td className="p-2">{Object.entries(r.statuses).map(([k, v]) => `${v} ${k}`).join(' · ') || '—'}</td>
              <td className="p-2 font-mono">{short(r.revision?.commit, 8)}{r.revision?.ml_tree_dirty ? ' (uncommitted ML sources)' : ''}</td></tr>)}</tbody></table></div>}
      </Panel>
      {current && <RunDetail id={current} />}
      <Forecasts />
      <Hypotheses />
    </div>
  );
}

function RunDetail({ id }: { id: string }) {
  const q = useExperimentQ(id);
  const [task, setTask] = useState('all');
  const [pick, setPick] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const d = q.data;
  const results = (d?.results ?? []).filter((r) => task === 'all' || r.task === task);
  const tasks = [...new Set((d?.results ?? []).map((r) => r.task))] as string[];
  const t = chartTheme();
  const replay = async () => {
    try { const r = await send<JobSubmitResponse>('/api/v1/ml/jobs', 'POST', { kind: 'experiment_replay', config: { run_id: id } }); setMessage(r.created ? 'Replay queued; follow it under Jobs & health. It re-evaluates recorded snapshots only, never current data.' : `Replay already queued (${r.job.state}).`); }
    catch (e) { setMessage(`Replay rejected: ${errText(e)}`); }
  };
  const statuses = [...new Set(results.map((r) => r.status))] as string[];
  const scatter = {
    tooltip: { trigger: 'item', formatter: (p: unknown) => { const r = (p as { data: { r: EvaluationResult } }).data.r; return `${r.factor}<br/>${r.task}<br/>earlier gain ${fixedDp(r.discovery_gain, 5)} · recent ${fixedDp(r.recent_48m_gain, 5)}<br/>p ${r.p_value == null ? '—' : fixedDp(r.p_value, 3)} · adjusted ${r.adjusted_p == null ? '—' : fixedDp(r.adjusted_p, 3)}<br/>${r.status}`; } },
    legend: { top: 0 }, grid: { left: 60, right: 20, top: 40, bottom: 44 },
    xAxis: { type: 'value', name: 'Earlier Brier gain', nameLocation: 'middle', nameGap: 28, ...axisStyle(t) },
    yAxis: { type: 'value', name: 'Recent 48m gain', nameLocation: 'middle', nameGap: 46, ...axisStyle(t) },
    dataZoom: [{ type: 'inside', xAxisIndex: 0 }, { type: 'inside', yAxisIndex: 0 }],
    series: statuses.map((s) => ({ name: s, type: 'scatter', symbolSize: 9, itemStyle: { color: t.series[(STATUS_COLOR[s] ?? 5) % t.series.length] },
      data: results.filter((r) => r.status === s && r.discovery_gain != null).map((r) => ({ value: [r.discovery_gain, r.recent_48m_gain], r, id: r.candidate_id })),
      markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: t.mutedText, type: 'dashed' }, data: [{ xAxis: 0 }, { yAxis: 0 }] } })),
  };
  const chosen = results.find((r) => r.candidate_id === pick) ?? null;
  return (
    <Panel title={`Run ${short(id, 12)}`} sub="Candidates against the matched baseline on purged expanding windows. Exploratory screening only: revised history and repeated searching mean a surviving gain still needs prospective evidence."
      actions={<button className="ml-btn" onClick={() => void replay()} title="Re-run the recorded evaluation batches from their snapshots and compare">Replay from snapshots</button>}>
      {message && <p role="status" className="text-xs mb-2">{message}</p>}
      {q.isError ? <Failed what="this run" error={q.error} /> : !d ? <Loading what="run" /> : <>
        <div className="text-xs grid gap-1 md:grid-cols-2">
          <p>Data contract: {d.data_contract ? <>{short(d.data_contract.digest, 12)} · {Object.entries(d.data_contract.classes).map(([k, v]) => `${v} ${CLASS_LABEL[k] ?? k}`).join(', ')}</> : 'not recorded (run predates data contracts)'}</p>
          <p>Environment: Python {d.started?.environment?.python ?? '—'} · {Object.entries(d.started?.environment?.libraries ?? {}).map(([k, v]) => `${k} ${v}`).join(', ')}</p>
          <p>Batches: {d.batches.map((b) => `${b.task} (${short(b.snapshot, 8)})`).join(', ')}</p>
          <p>Shadow candidates enrolled: {d.shadow_candidates.length || 'none'} · duplicates skipped: {d.skipped.length}</p>
          {d.replays?.[0] && <p className="md:col-span-2">Last replay {when(d.replays[0].at)}: {d.replays[0].matches ? 'reproduced every recorded result' : 'differences found'}{d.replays[0].code_changed_since_run?.length ? ` (code changed since the run: ${d.replays[0].code_changed_since_run.join(', ')})` : ''}.</p>}
        </div>
        <div className="flex gap-2 items-center mt-3"><label className="text-xs" htmlFor="run-task">Task</label>
          <select id="run-task" className="text-xs h-7 bg-surface-2 border border-border rounded" value={task} onChange={(e) => { setTask(e.target.value); setPick(null); }}>
            <option value="all">All tasks</option>{tasks.map((x) => <option key={x} value={x}>{x}</option>)}</select>
          <span className="text-2xs text-text-tertiary">{results.length} evaluations · click a point for its evidence</span></div>
        {results.some((r) => r.discovery_gain != null)
          ? <EChart height={320} ariaLabel="Candidate gains: earlier versus recent" option={scatter} onReady={(c) => { c.off('click'); c.on('click', (e: unknown) => setPick((e as { data?: { id?: string } }).data?.id ?? null)); }} />
          : <p className="text-xs text-text-tertiary mt-2">No candidate in this selection had enough evaluation months to plot.</p>}
        <p className="text-2xs text-text-tertiary">Metric: mean paired Brier gain (baseline minus candidate; positive is better). Period: annual walk-forward origins recorded per result. Data status: revised history with publication lags unless the data contract says otherwise.</p>
        {chosen && <CandidateEvidence r={chosen} />}
        <details className="mt-3 text-xs"><summary>All evaluations ({results.length})</summary>
          <div className="overflow-x-auto"><table className="w-full"><thead><tr>{['Factor', 'Task', 'Earlier gain', 'Recent 48m', '90% CI', 'p', 'Adjusted p', 'Trials', 'Status'].map((x) => <th key={x} className="text-left p-2">{x}</th>)}</tr></thead>
            <tbody>{results.map((r, i) => <tr key={i} className="border-t border-border cursor-pointer" onClick={() => setPick(r.candidate_id)}>
              <td className="p-2 break-all max-w-xs">{r.factor}</td><td className="p-2">{r.task}</td><td className="p-2">{r.discovery_gain == null ? '—' : fixedDp(r.discovery_gain, 5)}</td>
              <td className="p-2">{r.recent_48m_gain == null ? '—' : fixedDp(r.recent_48m_gain, 5)}</td><td className="p-2">{r.gain_ci90 ? `${fixedDp(r.gain_ci90[0], 5)} … ${fixedDp(r.gain_ci90[1], 5)}` : '—'}</td>
              <td className="p-2">{r.p_value == null ? '—' : fixedDp(r.p_value, 3)}</td><td className="p-2">{r.adjusted_p == null ? '—' : fixedDp(r.adjusted_p, 3)}</td>
              <td className="p-2">{r.trials_searched ?? '—'}</td><td className="p-2">{r.status}{r.reason ? ` (${r.reason})` : ''}</td></tr>)}</tbody></table></div></details>
      </>}
    </Panel>
  );
}

function CandidateEvidence({ r }: { r: EvaluationResult }) {
  const t = chartTheme();
  if (!r.metrics) return <p className="text-xs mt-3 text-text-tertiary">{r.factor}: this result was recorded under {r.protocol ?? 'an earlier protocol'}, which did not store log loss, discrimination, calibration or subgroup evidence. Re-running discovery records them.</p>;
  const cal = r.calibration?.bins ?? [];
  const decades = Object.entries(r.subgroups?.by_decade ?? {}) ;
  return (
    <div className="ml-inspection-card mt-3 text-xs">
      <b>{r.factor} → {r.task}</b> <span className="text-text-tertiary">{r.evaluation_months} evaluation months, {r.from}–{r.to}, {r.positives} positive outcomes</span>
      <div className="overflow-x-auto mt-2"><table className="w-full"><thead><tr>{['Forecast', 'Brier', 'Log loss', 'AUC'].map((x) => <th key={x} className="text-left p-1">{x}</th>)}</tr></thead>
        <tbody>{Object.entries(r.metrics).map(([k, m]) => <tr key={k} className="border-t border-border"><td className="p-1">{MODEL_NAME[k] ?? k}</td><td className="p-1">{fixedDp(m.brier, 4)}</td><td className="p-1">{fixedDp(m.log_loss, 4)}</td><td className="p-1">{aucText(k, m.auc)}</td></tr>)}</tbody></table></div>
      <p className="mt-1 text-text-tertiary">Gain 90% block-bootstrap interval {r.gain_ci90 ? `${fixedDp(r.gain_ci90[0], 5)} … ${fixedDp(r.gain_ci90[1], 5)}` : 'unavailable'} (12-month blocks; a statistical interval for the mean, not a forecast interval). Regularization chosen on a purged inner block: {Object.entries(r.regularization?.chosen_counts ?? {}).map(([c, n]) => `C=${c}×${n}`).join(', ')}.</p>
      <div className="ml-grid-12 mt-2">
        <div className="ml-span-6"><EChart height={230} ariaLabel="Reliability of the candidate's walk-forward probabilities" option={{ tooltip: { trigger: 'item', formatter: (p: unknown) => { const q = p as { seriesName: string; value: number[]; data?: { n?: number } }; return `${q.seriesName}<br/>predicted ${pct(q.value[0])} · observed ${pct(q.value[1])}${q.data?.n ? ` · n ${q.data.n}` : ''}`; } },
          grid: { left: 52, right: 12, top: 30, bottom: 36 }, xAxis: { type: 'value', min: 0, max: 1, name: 'Predicted', nameLocation: 'middle', nameGap: 24, ...axisStyle(t) }, yAxis: { type: 'value', min: 0, max: 1, name: 'Observed', nameLocation: 'middle', nameGap: 34, ...axisStyle(t) }, legend: { top: 0, right: 60 },
          series: [{ name: 'Perfect calibration', type: 'line', data: [[0, 0], [1, 1]], symbol: 'none', lineStyle: { color: t.mutedText, type: 'dashed' } },
            { name: 'Candidate', type: 'scatter', data: cal.map((b) => ({ value: [b.predicted, b.observed], n: b.n })), symbolSize: (_v: unknown, p: unknown) => 4 + Math.sqrt((p as { data: { n: number } }).data.n), itemStyle: { color: t.series[0] } }] }} />
          <p className="text-2xs text-text-tertiary">Reliability on walk-forward origins · ECE {fixedDp(r.calibration?.ece, 3)} · point size = months in bin. Raw logistic probabilities, not recalibrated.</p></div>
        <div className="ml-span-6"><EChart height={230} ariaLabel="Mean gain by decade" option={{ tooltip: { trigger: 'axis' }, grid: { left: 60, right: 12, top: 28, bottom: 36 },
          xAxis: { type: 'category', data: decades.map(([k]) => k), ...axisStyle(t) }, yAxis: { type: 'value', name: 'Mean Brier gain', ...axisStyle(t) },
          series: [{ type: 'bar', data: decades.map(([, v]) => ({ value: v.mean_gain, n: v.n })), barMaxWidth: 22, itemStyle: { color: t.series[1], borderRadius: 3 } }] }} />
          <p className="text-2xs text-text-tertiary">Subgroups by decade ({decades.map(([k, v]) => `${k}: ${v.n}`).join(', ')} months). Small subgroups are noisy.</p></div>
      </div>
      {r.model_comparison?.available ? <div className="mt-2"><b>Matched model comparison</b> <span className="text-text-tertiary">{r.model_comparison.months} months · {r.model_comparison.note}</span>
        <div className="overflow-x-auto"><table className="w-full"><thead><tr>{['Model', 'Brier', 'Log loss', 'AUC'].map((x) => <th key={x} className="text-left p-1">{x}</th>)}</tr></thead>
          <tbody>{Object.entries(r.model_comparison.models).map(([k, m]) => <tr key={k} className="border-t border-border"><td className="p-1">{MODEL_NAME[k] ?? k}</td><td className="p-1">{fixedDp(m.brier, 4)}</td><td className="p-1">{fixedDp(m.log_loss, 4)}</td><td className="p-1">{aucText(k, m.auc)}</td></tr>)}</tbody></table></div>
        <p className="text-text-tertiary">The native neural, forest and boosting models are compared on their own matched walk-forward record in the Model lab.</p></div>
        : <p className="mt-2 text-text-tertiary">Model-class comparison runs only for candidates whose earlier and recent gains are both positive{r.model_comparison?.reason ? ` (${r.model_comparison.reason})` : ''}.</p>}
    </div>
  );
}

function Forecasts() {
  const q = useForecastsQ();
  const t = chartTheme();
  const rows = q.data?.forecasts ?? [];
  return (
    <Panel title="Shadow forecasts and outcomes" sub="Frozen forecasts issued before their target month, never replaced, and scored only after the outcome matures. Backdated rows never count as prospective evidence.">
      {q.isError ? <Failed what="shadow forecasts" error={q.error} /> : !q.data ? <Loading what="forecasts" /> : !rows.length
        ? <Unavailable fallback="No shadow forecast has been issued from real data. A candidate must first survive the multiplicity-corrected screen; then its forecast horizons must elapse before anything can be scored." className="text-xs text-text-tertiary" />
        : <>
          <EChart height={260} ariaLabel="Forecast timeline: issue, target and maturity" option={{ tooltip: { trigger: 'item', formatter: (p: unknown) => { const r = (p as { data: { r: ShadowForecast } }).data.r; return `${r.task}<br/>issued ${when(r.issued_at)} for ${r.origin}<br/>matures ${r.matures}<br/>probability ${pct(r.challenger)} · ${r.outcome == null ? 'not yet scored' : `outcome ${r.outcome}`}`; } },
            grid: { left: 110, right: 20, top: 20, bottom: 36 }, xAxis: { type: 'time', ...axisStyle(t) }, yAxis: { type: 'category', data: [...new Set(rows.map((r) => r.task))], ...axisStyle(t) },
            dataZoom: [{ type: 'inside' }],
            series: [{ name: 'Target month', type: 'scatter', data: rows.map((r) => ({ value: [`${r.origin}-01`, r.task], r })), itemStyle: { color: t.series[0] } },
              { name: 'Maturity', type: 'scatter', symbol: 'diamond', data: rows.map((r) => ({ value: [`${r.matures}-01`, r.task], r })), itemStyle: { color: t.series[2] } }] }} />
          <div className="overflow-x-auto mt-2"><table className="w-full text-xs"><thead><tr>{['Task', 'Issued', 'Inputs', 'Target', 'Matures', 'Candidate', 'Baseline', 'Label set', 'Outcome', 'Prospective'].map((x) => <th key={x} className="text-left p-2">{x}</th>)}</tr></thead>
            <tbody>{rows.map((r) => <tr key={r.id} className="border-t border-border"><td className="p-2">{r.task}</td><td className="p-2">{when(r.issued_at)}</td><td className="p-2">{r.as_of}</td><td className="p-2">{r.origin}</td><td className="p-2">{r.matures}</td>
              <td className="p-2">{pct(r.challenger)}</td><td className="p-2">{pct(r.baseline)}</td><td className="p-2">{JSON.stringify(r.label_set)}</td><td className="p-2">{r.outcome ?? 'pending'}</td><td className="p-2">{r.prospective ? 'yes' : 'no'}</td></tr>)}</tbody></table></div>
        </>}
      {!!q.data?.abstentions?.length && <p className="text-xs mt-2 text-text-tertiary">Withheld forecasts: {q.data.abstentions.slice(0, 8).map((a) => `${a.origin ?? 'no origin'} — ${a.reason}`).join('; ')}</p>}
      {!!q.data?.label_revisions?.length && <p className="text-xs mt-2 text-amber">{q.data.label_revisions.length} label revision(s) recorded beside the originally scored outcomes.</p>}
    </Panel>
  );
}

function Hypotheses() {
  const q = useHypothesesQ(), storage = useStorageQ();
  const d = q.data;
  const suggestions = d?.task_suggestions?.[0];
  return (
    <Panel title="Hypotheses, task suggestions and storage" sub="Model output is untrusted data: validated against schemas and the catalogue, it cannot change evaluation rules, execute code or promote a model.">
      {q.isError ? <Failed what="hypotheses" error={q.error} /> : !d ? <Loading what="hypotheses" /> : <div className="text-xs space-y-3">
        <details open><summary>Recorded hypotheses ({d.hypotheses.reduce((n: number, h) => n + (h.proposals?.length ?? 0), 0)})</summary>
          {d.hypotheses.length ? d.hypotheses.flatMap((h) => (h.proposals ?? []).map((p) => <div key={h.identity + p.factor} className="mt-2"><b>{p.factor}</b> <span className="text-text-tertiary">{h.provider} {h.model} · {when(h.recorded_at)}</span><p>{p.hypothesis}</p><p className="text-text-tertiary">Mechanism: {p.mechanism}</p><p className="text-text-tertiary">Reject if: {p.rejection_criterion}</p></div>))
            : <p className="mt-1 text-text-tertiary">No provider hypotheses recorded; the deterministic grammar supplied every candidate.</p>}</details>
        <details><summary>Suggested new tasks (research-only)</summary>
          {suggestions ? <>
            <p className="mt-1 text-text-tertiary">Provider: {suggestions.provider?.used ? `${suggestions.provider.provider} ${suggestions.provider.model}` : `unavailable (${suggestions.provider?.failure ?? 'not used'}); deterministic fallback`}. {suggestions.scope}</p>
            {suggestions.suggestions.map((s) => <div key={s.name} className="mt-2"><b>{s.name}</b> — {s.question}<p className="text-text-tertiary">{s.mechanism} · history {s.checks.target_history_months} months · {s.checks.history_sufficient ? 'enough labelled history' : 'not enough labelled history'} · {s.gate}</p></div>)}
            {!!suggestions.rejected?.length && <p className="mt-2 text-text-tertiary">Rejected: {suggestions.rejected.map((r) => `${r.proposal?.target_series ?? '?'} (${r.reason})`).join('; ')}</p>}
            {!!suggestions.coverage_gaps?.length && <p className="mt-2 text-text-tertiary">Coverage gaps: {suggestions.coverage_gaps.slice(0, 12).map((g) => `${g.key} (${g.issues.join(', ')})`).join('; ')}</p>}
          </> : <p className="mt-1 text-text-tertiary">No task suggestion recorded yet; the next discovery run records one.</p>}</details>
        {!!d.provider_failures?.length && <p className="text-amber">The AI provider failed for {d.provider_failures.length} batch(es): {[...new Set(d.provider_failures.map((f) => f.reason))].join(', ')}. The deterministic fallback ran.</p>}
        {storage.data && <p>Snapshots: {storage.data.storage.snapshots} ({bytes(storage.data.storage.snapshot_bytes)}), {storage.data.storage.referenced_snapshots} referenced by evidence. Retention would remove {storage.data.retention_plan.count} unreferenced snapshot(s) older than {storage.data.retention_plan.older_than_days} days ({bytes(storage.data.retention_plan.bytes)}). {storage.data.retention_plan.policy}</p>}
      </div>}
    </Panel>
  );
}
