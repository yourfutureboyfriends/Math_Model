/** Operational status, schedules, incidents, reliability and backups (Jobs & health), and task data readiness
 *  (Data contracts). Everything is read from persisted operational records; nothing here is estimated. */
import { useState } from 'react';
import { pct } from '@/lib/format';
import { Panel } from './ui/Controls';
import { type MlTab, setMlTab } from './mlShared';
import type { OpsWindow, Schedule } from '@/types/mlOps';
import { send, useBackupsQ, useIncidentsQ, useOpsStatusQ, useOpsSummaryQ, useReadinessQ, useReliabilityQ, useSchedulesQ } from './api';

const when = (s?: string | null) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—');
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const TONE: Record<string, string> = { healthy: 'prod', degraded: 'eligible', unavailable: 'bad', waiting_for_data: 'shadow', paused: 'shadow',
  open: 'bad', acknowledged: 'eligible', resolved: 'prod', critical: 'bad', warning: 'eligible' };
const LABEL: Record<string, string> = { waiting_for_data: 'waiting for data' };
const TABS: Record<string, MlTab> = { jobs: 'jobs', data: 'data', experiments: 'experiments', registry: 'registry' };
function Failed({ what, error }: { what: string; error: unknown }) {
  const m = errText(error);
  return <p role="alert" className="text-xs text-red">{/401|Authentication/.test(m) ? `Sign in to see ${what}.` : /403/.test(m) ? `Your role cannot see ${what}.` : `${what} unavailable: ${m}`}</p>;
}
const Pill = ({ s }: { s: string }) => <span className="ml-pill" data-tone={TONE[s]}>{LABEL[s] ?? s}</span>;

export function OperationsPanel() {
  const st = useOpsStatusQ(), sch = useSchedulesQ(), inc = useIncidentsQ(), rel = useReliabilityQ(), bk = useBackupsQ();
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (key: string, action: 'acknowledge' | 'resolve') => {
    const note = action === 'resolve' ? window.prompt('Resolution note') ?? '' : '';
    if (action === 'resolve' && !note) return;
    try { await send(`/api/v1/ml/ops/incidents/${encodeURIComponent(key)}/${action}`, 'POST', { note }); setMsg(`Incident ${action}d.`); }
    catch (e) { setMsg(`Not applied: ${errText(e)}`); } finally { void inc.refetch(); }
  };
  const open = (inc.data?.incidents ?? []).filter((i) => i.state !== 'resolved');
  const resolved = (inc.data?.incidents ?? []).filter((i) => i.state === 'resolved');
  return (
    <Panel bodyClass="ml-scroll" title="Operational status" sub="Each component is healthy, degraded, unavailable, waiting for data or paused, with a link to its evidence. Optional providers never make the platform unavailable.">
      {msg && <p role="status" className="text-xs mb-2">{msg}</p>}
      {st.isError ? <Failed what="operational status" error={st.error} /> : !st.data ? <p className="text-xs text-text-tertiary" role="status">Loading status…</p> : <>
        <p className="text-xs mb-2">Overall: <Pill s={st.data.overall} /> <span className="text-text-tertiary">checked {when(st.data.checked_at)} UTC · {st.data.note}</span></p>
        <table className="w-full text-xs"><thead><tr>{['Component', 'Status', 'Detail', 'Essential', ''].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
          <tbody>{st.data.components.map((c) => <tr key={c.key} className="border-t border-border"><td className="p-1">{c.label}</td><td className="p-1"><Pill s={c.status} /></td>
            <td className="p-1">{c.detail}</td><td className="p-1">{c.essential ? 'yes' : 'optional'}</td>
            <td className="p-1">{TABS[c.link] && <button className="underline" onClick={() => setMlTab(TABS[c.link])}>evidence</button>}{c.evidence?.job ? <span className="ml-1 font-mono text-text-tertiary">job {String(c.evidence.job).slice(0, 8)}</span> : null}</td></tr>)}</tbody></table>
      </>}
      <details className="mt-3 text-xs" open={!!open.length}><summary>Incidents ({open.length} open, {resolved.length} resolved)</summary>
        {inc.isError ? <Failed what="incidents" error={inc.error} /> : !inc.data ? <p className="text-text-tertiary">Loading…</p> : !inc.data.incidents.length ? <p className="mt-1 text-text-tertiary">No incident has been detected.</p> :
          <table className="w-full mt-1"><thead><tr>{['Incident', 'Severity', 'State', 'First / last seen', 'Seen', 'Evidence', 'Affected', 'Action', ''].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{[...open, ...resolved.slice(0, 10)].map((i) => <tr key={i.key} className="border-t border-border align-top"><td className="p-1">{i.title}<p className="text-text-tertiary font-mono">{i.key}</p></td>
              <td className="p-1"><Pill s={i.severity} /></td><td className="p-1"><Pill s={i.state} />{i.resolution ? <p className="text-text-tertiary">{i.resolution}</p> : null}</td>
              <td className="p-1">{when(i.first_seen)}<br />{when(i.last_seen)}</td><td className="p-1">{i.occurrences}×</td>
              <td className="p-1 break-words max-w-xs">{Object.entries(i.evidence).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join('; ')}</td>
              <td className="p-1">{i.affected.join(', ')}</td><td className="p-1">{i.action}</td>
              <td className="p-1">{i.state !== 'resolved' && <div className="flex flex-col gap-1">{i.state === 'open' && <button className="ml-btn" onClick={() => void act(i.key, 'acknowledge')}>Acknowledge</button>}
                <button className="ml-btn" onClick={() => void act(i.key, 'resolve')}>Resolve</button></div>}</td></tr>)}</tbody></table>}
      </details>
      <details className="mt-3 text-xs"><summary>Schedules (UTC)</summary>
        {sch.isError ? <Failed what="schedules" error={sch.error} /> : !sch.data ? <p className="text-text-tertiary">Loading…</p> : <>
          <p className="mt-1 text-text-tertiary">{sch.data.policy}</p>
          <table className="w-full mt-1"><thead><tr>{['Schedule', 'Cadence', 'Current slot', 'Last success', 'Next due', 'Missed', 'Recent decisions'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{sch.data.schedules.map((s) => <tr key={s.id} className="border-t border-border align-top"><td className="p-1">{s.label}</td><td className="p-1">{s.cadence} · catch-up {s.catch_up_hours} h · {s.retries} retries</td>
              <td className="p-1 font-mono">{s.current_slot}</td><td className="p-1">{when(s.last_success)}</td><td className="p-1">{when(s.next_due)}</td><td className="p-1">{s.missed}</td>
              <td className="p-1">{s.history.slice(0, 3).map((h) => <p key={h.slot + h.attempt + h.state}>{h.slot} · {h.state}{h.reason ? ` — ${h.reason}` : ''}</p>)}{!s.history.length && <span className="text-text-tertiary">none recorded</span>}
                <CollectionDetail s={s} /></td></tr>)}</tbody></table></>}
      </details>
      <PlatformDiagnostics />
      <details className="mt-3 text-xs"><summary>Reliability measurements</summary>
        {rel.isError ? <Failed what="reliability" error={rel.error} /> : !rel.data ? <p className="text-text-tertiary">Loading…</p> : !rel.data.observation ? <p className="mt-1 text-text-tertiary">No job recorded yet.</p> : <>
          <p className="mt-1">Observation period {when(rel.data.observation.from)} – {when(rel.data.observation.to)} UTC ({rel.data.observation.days} days). <b>{rel.data.sufficient ? 'Enough evidence to judge the targets.' : 'Not enough evidence yet to judge sustained reliability.'}</b> {rel.data.note}</p>
          <table className="w-full mt-1"><thead><tr>{['Measure', 'Value', 'Sample', 'Target', 'Meets target'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
            <tbody>{Object.entries(rel.data.metrics).map(([k, m]) => <tr key={k} className="border-t border-border"><td className="p-1">{k.replace(/_/g, ' ')}</td>
              <td className="p-1">{m.value == null ? '—' : /rate|availability/.test(k) ? pct(m.value) : m.value}</td><td className="p-1">{m.n ?? '—'}</td><td className="p-1">{m.target ?? '—'}</td>
              <td className="p-1">{m.meets_target == null ? '—' : m.meets_target ? 'yes' : 'no'}</td></tr>)}</tbody></table></>}
      </details>
      <details className="mt-3 text-xs"><summary>Backups</summary>
        {bk.isError ? <Failed what="backups" error={bk.error} /> : !bk.data ? <p className="text-text-tertiary">Loading…</p> : <>
          {bk.data.backups.length ? bk.data.backups.map((b) => <p key={b.name} className="mt-1 font-mono">{b.name} · {b.files} files · {b.verified == null ? 'not re-verified here' : b.verified ? 'verified' : 'VERIFICATION FAILED'}</p>)
            : <p className="mt-1 text-text-tertiary">No backup yet. The daily ML backup job writes one to data/backups/ml.</p>}
          <p className="mt-1 text-text-tertiary">Restore (never over live state): <code>{bk.data.restore}</code></p></>}
      </details>
    </Panel>
  );
}

export function ReadinessPanel() {
  const q = useReadinessQ(); const d = q.data;
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Panel bodyClass="ml-scroll" title="Data readiness by task" sub="Whether each task's current inputs support development, shadow forecasting or production use, and exactly what blocks the next level. Revised history is never counted as recorded vintages.">
      {q.isError ? <Failed what="data readiness" error={q.error} /> : !d ? <p className="text-xs text-text-tertiary" role="status">Loading readiness…</p> : <div className="text-xs">
        <table className="w-full"><thead><tr>{['Task', 'Development', 'Shadow', 'Production', 'Blocking'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
          <tbody>{d.tasks.map((t) => <tr key={t.task} className="border-t border-border align-top cursor-pointer" tabIndex={0} onClick={() => setOpen(open === t.task ? null : t.task)}
            onKeyDown={(e) => { if (e.key === 'Enter') setOpen(open === t.task ? null : t.task); }} aria-expanded={open === t.task}>
            <td className="p-1">{t.title}</td>{(['development', 'shadow', 'production'] as const).map((k) => <td key={k} className="p-1"><span className="ml-pill" data-tone={t.supports[k] ? 'prod' : 'eligible'}>{t.supports[k] ? 'supported' : 'blocked'}</span></td>)}
            <td className="p-1">{(['development', 'shadow', 'production'] as const).flatMap((k) => t.blocking[k].slice(0, 2).map((b) => <p key={k + b.input}><b>{k}</b> · {b.input}: {b.reason}. {b.action}</p>))}
              {open === t.task && <div className="mt-2"><table className="w-full"><thead><tr>{['Input', 'Class', 'Coverage', 'Behind', 'Recorded vintages', 'Revisions'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
                <tbody>{t.inputs.map((i) => <tr key={i.key} className="border-t border-border"><td className="p-1">{i.key}</td><td className="p-1">{i.availability.replace(/_/g, ' ')}</td>
                  <td className="p-1">{i.coverage.from ?? '—'}–{i.coverage.to ?? '—'}</td><td className="p-1">{i.coverage.months_behind ?? '—'} m</td>
                  <td className="p-1">{i.receipts.months_of_recorded_vintages} m since {when(i.receipts.since)}</td><td className="p-1">{i.receipts.revisions}</td></tr>)}</tbody></table></div>}</td></tr>)}</tbody></table>
        <p className="mt-2 text-text-tertiary">Judged by data contract {String(d.tasks[0]?.contract.run ?? '—').slice(0, 24)} at {when(d.judged_at)} UTC. {d.note}</p>
      </div>}
    </Panel>
  );
}

/** Receipt collection only: the current / last wait for refreshed inputs and how recent runs turned out. */
export function CollectionDetail({ s }: { s: Schedule }) {
  if (s.id !== 'data_receipts') return null;
  const w = s.waiting, waiting = w && !w.resolved_at;
  return <div className="mt-1 space-y-0.5">
    {waiting && <p className="text-amber">Waiting since {when(w.since)} for refreshed inputs: {w.pending.join(', ')}. Latest permitted submission {when(w.latest_permitted)} UTC; after that it runs with the copies available.</p>}
    {w && !waiting && <p className="text-text-tertiary">Last wait {when(w.since)} → {when(w.resolved_at)} ({w.resolution}).</p>}
    {(s.outcomes ?? []).slice(0, 4).map((o, i) => <p key={`${o.job ?? o.slot ?? ''}${i}`} className={o.outcome === 'failed' || o.outcome === 'missed' ? 'text-red' : o.outcome === 'partial' ? 'text-amber' : ''}>
      {o.label}{o.at ? ` · ${when(o.at)}` : o.slot ? ` · ${o.slot}` : ''}{o.new_receipts != null ? ` · ${o.new_receipts} new receipts, ${o.revisions ?? 0} revisions` : ''}{o.quality_failures ? ` · ${o.quality_failures} series read but failing data-quality contracts` : ''}
      {o.older_inputs?.length ? ` · older copy used for ${o.older_inputs.map((x) => `${x.source} (refresh failed${x.reason ? `: ${x.reason}` : ''})`).join(', ')}` : ''}{o.detail ? ` — ${o.detail}` : ''}</p>)}
  </div>;
}

/** Persisted operational windows (fetched only when opened). Restarts are listed, never hidden by merged counters. */
function PlatformDiagnostics() {
  const [open, setOpen] = useState(false);
  const q = useOpsSummaryQ(open);
  const cur: OpsWindow = q.data?.current ?? {};
  return <details className="mt-3 text-xs" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}><summary>Platform diagnostics (persisted windows)</summary>
    {!open ? null : q.isError ? <Failed what="diagnostics" error={q.error} /> : !q.data ? <p className="text-text-tertiary">Loading…</p> : <>
      <p className="mt-1 text-text-tertiary">{q.data.note}</p>
      <p className="mt-1">This process: started {when(cur.process_started)} UTC · current window from {when(cur.window_from)} · {q.data.restarts.length} process start(s) in the stored history: {q.data.restarts.map((r) => when(r.started)).join(', ') || 'none stored yet'}.</p>
      <p>Providers this window: {Object.entries(cur.providers ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ') || 'no provider calls counted'}.</p>
      <p>Cache this window: {Object.entries(cur.cache ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ') || '—'} · registry cache hits {cur.coverage?.registry_cache?.hits ?? '—'}, misses {cur.coverage?.registry_cache?.misses ?? '—'}.</p>
      <p>Alert deliveries (all time): {Object.entries(cur.alert_deliveries ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ') || 'none recorded'} · Receipt collection: {(cur.collection?.outcomes ?? []).join(', ') || '—'}{cur.collection?.waiting ? ' · waiting for inputs' : ''}.</p>
      <p>Private registries configured: {(cur.coverage?.private_registries_configured ?? []).join(', ') || 'none'}.</p>
      <table className="w-full mt-1"><thead><tr>{['Route template', 'Requests', '5xx', '4xx', 'p50 ms', 'p95 ms'].map((h) => <th key={h} className="text-left p-1">{h}</th>)}</tr></thead>
        <tbody>{(cur.routes ?? []).slice(0, 12).map((r) => <tr key={r.route} className="border-t border-border"><td className="p-1 font-mono">{r.route}</td><td className="p-1">{r.requests}</td><td className="p-1">{r.errors_5xx}</td><td className="p-1">{r.errors_4xx}</td><td className="p-1">{Math.round(r.p50_ms)}</td><td className="p-1">{Math.round(r.p95_ms)}</td></tr>)}</tbody></table>
      <p className="text-text-tertiary">{cur.route_note}</p></>}
  </details>;
}
