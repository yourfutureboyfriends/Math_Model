// Macro monitoring rules (in-app only): selected releases, revisions, thresholds, regime changes and overdue sources.
// Alerts go to the existing workflow inbox with dedupe + cooldown; data-quality alerts are labelled apart from
// economic signals. No external messages are sent.
import { useState } from 'react';
import { PanelHeader, States } from './shared';
import { WS_API, fmtTime, send, useWorkspaceJSON } from './shared.lib';

type Rule = { id: string; kind: string; category: string; params: Record<string, unknown>; cooldown_minutes: number; enabled: boolean; last_fired_at: string | null };
type Run = { id?: number; run_id?: number; origin?: string; status: string; fired: number | null; suppressed: number | null; missed: number | null;
             started_at?: string; due_at?: string | null; detail: string | null; delivery?: string };
type Schedule = { configured: boolean; enabled: boolean; state: string; interval_minutes?: number; next_run_at?: string | null;
                  last_run_at?: string | null; last_success_at?: string | null; last_error?: string | null; missed_runs?: number;
                  consecutive_failures?: number; runs: Run[]; note: string };
const STATE: Record<string, string> = { not_configured: '○ not enabled', paused: '‖ paused', scheduled: '● scheduled', overdue: '▲ overdue (scheduler not running?)',
  failing: '▲ last run failed', stale_input: '◐ inputs stale — economic rules skipped', no_snapshot: '○ no snapshot yet' };

export function MacroMonitorSection() {
  const load = useWorkspaceJSON<{ rules: Rule[] }>(`${WS_API}/rules`);
  const [kind, setKind] = useState('release');
  const [msg, setMsg] = useState<string | null>(null);
  const [result, setResult] = useState<Run | null>(null);
  const sched = useWorkspaceJSON<Schedule>(`${WS_API}/monitor`);
  const setSchedule = async (enabled: boolean, interval: number) => {
    try { await send(`${WS_API}/monitor`, 'POST', { enabled, interval_minutes: interval }); sched.reload(); }
    catch (e) { setMsg(`Not saved: ${e instanceof Error ? e.message : e}`); }
  };
  const add = async (form: HTMLFormElement) => {
    const f = new FormData(form);
    const params: Record<string, unknown> = {};
    if (f.get('series_id')) params.series_id = String(f.get('series_id')).toUpperCase();
    if (kind === 'threshold') { if (f.get('output')) params.output = f.get('output'); params.op = f.get('op'); params.value = Number(f.get('value')); }
    try { await send(`${WS_API}/rules`, 'POST', { kind, params, cooldown_minutes: Number(f.get('cooldown')) }); setMsg('Rule saved.'); load.reload(); }
    catch (e) { setMsg(`Not saved: ${e instanceof Error ? e.message : e}`); }
  };
  const evaluate = async () => {
    try { setResult(await send<Run>(`${WS_API}/rules/evaluate`, 'POST')); sched.reload(); } catch (e) { setMsg(`Evaluation failed: ${e instanceof Error ? e.message : e}`); }
  };
  const remove = async (id: string) => { try { await send(`${WS_API}/rules/${encodeURIComponent(id)}`, 'DELETE'); load.reload(); } catch (e) { setMsg(String(e)); } };
  return (
    <div>
      <PanelHeader title="Macro Monitoring" sub="scheduled · in-app alerts · dedupe + cooldown" right={<button type="button" className="text-2xs underline" onClick={evaluate}>Check now</button>} />
      <States load={sched} empty={null}>
        {(sc) => (
          <div className="mb-2.5 text-xs rounded-xl border border-border bg-surface-1 p-3 space-y-1.5 shadow-sm" data-testid="monitor-schedule">
            <div className="flex flex-wrap items-center gap-2">
              <b>{STATE[sc.state] ?? sc.state}</b>
              <label className="text-2xs">every <select aria-label="Monitoring interval" value={sc.interval_minutes ?? 60}
                onChange={(e) => setSchedule(sc.enabled, Number(e.target.value))} className="bg-surface-2 border border-border">
                {[15, 30, 60, 240, 1440].map((m) => <option key={m} value={m}>{m >= 60 ? `${m / 60} h` : `${m} min`}</option>)}</select></label>
              <button type="button" className="border border-border px-2 py-0.5 text-2xs" onClick={() => setSchedule(!sc.enabled, sc.interval_minutes ?? 60)}>
                {sc.enabled ? 'Pause' : sc.configured ? 'Resume' : 'Enable'}</button>
            </div>
            {sc.configured && <p className="text-2xs text-text-tertiary">Next run {fmtTime(sc.next_run_at)} · last run {fmtTime(sc.last_run_at)} · last successful {fmtTime(sc.last_success_at)}
              {sc.missed_runs ? ` · ${sc.missed_runs} run(s) missed while the server was down (not replayed)` : ''}</p>}
            {sc.last_error && <p className="text-2xs text-red" role="alert">▲ {sc.last_error} ({sc.consecutive_failures} consecutive failure(s))</p>}
            <p className="text-2xs text-text-tertiary">{sc.note}</p>
            {sc.runs.length > 0 && (
              <details><summary className="text-2xs cursor-pointer">Recent runs ({sc.runs.length})</summary>
                <ul className="text-2xs font-mono">{sc.runs.map((r) => <li key={r.id}>{fmtTime(r.started_at)} · {r.origin} · {r.status} · fired {r.fired ?? 0} · suppressed {r.suppressed ?? 0}{r.missed ? ` · missed ${r.missed}` : ''}{r.detail ? ` — ${r.detail}` : ''}</li>)}</ul>
              </details>)}
          </div>
        )}
      </States>
      <States load={load} empty="No monitoring rules yet." isEmpty={(d) => d.rules.length === 0}>
        {(d) => (
          <table className="w-full text-xs"><thead><tr className="text-2xs text-text-tertiary text-left"><th>Rule</th><th>Category</th><th>Parameters</th><th>Cooldown</th><th>Last fired</th><th /></tr></thead>
            <tbody>{d.rules.map((r) => (
              <tr key={r.id} className="border-t border-border-subtle"><td>{r.kind}</td>
                <td>{r.category === 'data_quality' ? '▲ data quality' : '◆ economic signal'}</td>
                <td className="font-mono">{JSON.stringify(r.params)}</td><td>{r.cooldown_minutes} min</td><td>{r.last_fired_at ?? '—'}</td>
                <td><button type="button" className="underline" aria-label={`Delete rule ${r.id}`} onClick={() => remove(r.id)}>Delete</button></td></tr>))}</tbody></table>
        )}
      </States>
      {result && (
        <div role="status" className="text-xs mt-2">
          <p>Manual run: {result.status} — {result.fired ?? 0} new alert(s) in your inbox, {result.suppressed ?? 0} suppressed as duplicates or in cooldown.{result.detail ? ` ${result.detail}` : ''}</p>
          <p className="text-2xs text-text-tertiary">{result.delivery}</p>
        </div>
      )}
      <form className="mt-2 flex flex-wrap gap-1 items-end text-2xs" onSubmit={(e) => { e.preventDefault(); add(e.currentTarget); }}>
        <label className="flex flex-col">Kind<select value={kind} onChange={(e) => setKind(e.target.value)} className="bg-surface-2 border border-border">
          <option value="release">new release</option><option value="revision">revision</option><option value="threshold">threshold</option>
          <option value="model_state">regime change</option><option value="source_overdue">overdue / failed source</option></select></label>
        {kind !== 'model_state' && <label className="flex flex-col">FRED series<input name="series_id" placeholder="e.g. UNRATE" className="bg-surface-2 border border-border px-1 w-24" /></label>}
        {kind === 'threshold' && <>
          <label className="flex flex-col">or output<select name="output" className="bg-surface-2 border border-border"><option value="">—</option>
            {['recession_probability', 'composite_score', 'regime_confidence', 'nowcast', 'ten_year', 'vix'].map((o) => <option key={o}>{o}</option>)}</select></label>
          <select name="op" aria-label="Comparison" className="bg-surface-2 border border-border"><option>&gt;=</option><option>&lt;=</option></select>
          <input name="value" type="number" step="any" required aria-label="Threshold value" className="bg-surface-2 border border-border w-20 px-1" /></>}
        <label className="flex flex-col">Cooldown (min)<input name="cooldown" type="number" min={0} max={10080} defaultValue={360} className="bg-surface-2 border border-border w-20 px-1" /></label>
        <button type="submit" className="border border-border px-2 py-0.5">Add rule</button>
      </form>
      {msg && <p role="status" className="text-2xs mt-1">{msg}</p>}
    </div>
  );
}
