/** The ML autopilot: the self-learning loop, its mode, and what it decided for each task (api/ml/autopilot.py). */
import { useState } from 'react';
import { pct } from '@/lib/format';
import { DataGrid, type GridColumns } from '@/components/ml/ui/DataGrid';
import { Hint, Panel, Stat } from '@/components/ml/ui/Controls';
import { mlQueryClient, send } from '@/components/ml/api';
import { setMlTab, setMlTask } from '@/components/ml/mlShared';
import { type Decision, actionTone, stageTone, useAutopilotQ, waitingFor } from './autopilotLib';

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function Autopilot() {
  const q = useAutopilotQ();
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState('');
  const d = q.data?.policy ? q.data : undefined;
  if (q.isError) return <Panel title="Autopilot"><p className="text-xs text-amber">{(q.error as Error).message}</p></Panel>;
  if (!d) return <Panel title="Autopilot"><p className="text-xs text-text-tertiary">Loading the learning loop…</p></Panel>;
  const auto = d.policy.mode === 'auto';
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setMsg(null);
    try { await fn(); setMsg(done); await mlQueryClient.invalidateQueries({ queryKey: ['ml'] }); } catch (e) { setMsg(`Refused: ${errText(e)}`); } finally { setBusy(false); }
  };
  const cols: GridColumns<Decision> = [
    { id: 'task', header: 'Forecast', accessorFn: (r) => r.title, cell: (c) => <span className="text-text-primary">{c.getValue() as string}</span> },
    { id: 'served', header: 'Served', accessorFn: (r) => r.served ?? '—' },
    { id: 'p', header: 'Now', accessorKey: 'probability', meta: { numeric: true }, cell: (c) => pct(c.getValue()) },
    { id: 'action', header: 'Decision', accessorKey: 'action', cell: (c) => { const r = c.row.original;
      return <Hint text={r.reason}><span className="ml-pill" data-tone={actionTone(r.action)}>{r.action}{r.model ? ` ${r.model}` : ''}{r.applied ? ' · applied' : ''}</span></Hint>; } },
    { id: 'waiting', header: 'Waiting for', accessorFn: (r) => waitingFor(r), cell: (c) => <Hint text={(c.row.original.needs ?? []).join('; ') || c.row.original.reason}><span>{c.getValue() as string}</span></Hint> },
    { id: 'live', header: 'Live months', accessorKey: 'live_months', meta: { numeric: true } },
    { id: 'cusum', header: 'Decay alarm', accessorFn: (r) => r.cusum?.statistic ?? null, meta: { numeric: true, title: `One-sided CUSUM of the served model's live loss minus the champion's; alarm above ${d.policy.cusum.h}` },
      cell: (c) => { const cs = c.row.original.cusum; return cs ? <span className={cs.alarm ? 'ml-tone-bad' : ''}>{cs.statistic} / {d.policy.cusum.h}</span> : <span className="text-text-tertiary">champion served</span>; } },
  ];
  return (
    <div className="space-y-2.5">
      <Panel title="Autopilot — the self-learning loop"
        sub={<>The engine refits every month on new outcomes, recalibrates, re-chooses its best five, screens new factors and retrains shadow candidates by itself. The autopilot closes the loop: each morning it promotes a challenger that has passed every gate, rolls a served challenger back to the champion if its live losses decay or its inputs fail, and records why. It never trades, never relaxes a gate and never edits a model.</>}>
        <div className="flex flex-wrap gap-2 mb-3">
          <Stat label="Mode" value={auto ? 'Auto' : 'Advise'} tone={auto ? 'good' : undefined}
            hint={auto ? 'Decisions are applied through the engine’s own promote and roll-back, recorded with “autopilot” as the approver.' : 'Decisions are recorded and shown; nothing served changes.'} />
          <Stat label="Last pass" value={d.last_run ? d.last_run.at.slice(0, 16).replace('T', ' ') : 'none yet'} />
          <Stat label="Holding" value={String(d.latest.filter((x) => x.action === 'hold').length)} />
          <Stat label="Changes applied" value={String(d.applied.length)} />
        </div>
        <ol className="grid sm:grid-cols-2 xl:grid-cols-3 gap-2 mb-3" aria-label="Learning loop stages">
          {d.loop.map((s) => <li key={s.stage} className="border border-border rounded-lg p-3 text-xs">
            <div className="flex items-center justify-between gap-2"><b>{s.stage}</b><span className="ml-pill" data-tone={stageTone(s.state)}>{s.state}</span></div>
            <p className="text-text-secondary mt-1">{s.detail}</p></li>)}
        </ol>
        <div className="flex flex-wrap items-end gap-2 text-xs">
          <button className="ml-btn" disabled={busy} onClick={() => void act(() => send('/api/v1/ml/autopilot/run', 'POST'), 'Pass complete.')}>Run a pass now</button>
          <label className="flex-1 min-w-[220px]">Reason for a mode change
            <input className="block w-full h-7 px-2 mt-1 bg-surface-2 border border-border rounded" value={reason} maxLength={300} placeholder="e.g. approved at the risk committee"
              onChange={(e) => setReason(e.target.value)} /></label>
          <button className="ml-btn" data-variant={auto ? undefined : 'primary'} disabled={busy || reason.trim().length < 3}
            onClick={() => void act(() => send('/api/v1/ml/autopilot/mode', 'POST', { mode: auto ? 'advise' : 'auto', reason }), auto ? 'Switched to advise.' : 'Switched to auto.')}>
            {auto ? 'Switch to advise' : 'Switch to auto'}</button>
        </div>
        <p className="text-[10px] text-text-tertiary mt-1">Switching needs a PM or risk role and a reason; it is recorded. Guardrails: promotion only of models the gate lists as eligible, at most {d.policy.max_promotions_per_month} a month, {d.policy.cooldown_days}-day cooldown per task; roll-back on a CUSUM alarm (k {d.policy.cusum.k}, h {d.policy.cusum.h}) or failing inputs. Policy {d.policy.id}{d.policy.changed_by ? `, last changed by ${d.policy.changed_by}` : ''}.</p>
        {msg && <p role="status" className="text-xs mt-2">{msg}</p>}
      </Panel>
      <Panel title="Today’s decisions" sub="One decision per task from recorded evidence: the engine’s gate, live-scored forecasts, data checks and fit freshness. Click a row to open the task.">
        {d.latest.length ? <DataGrid data={d.latest} columns={cols} filterPlaceholder="Filter forecasts…" onRowClick={(r) => { setMlTask(r.task); setMlTab('lab'); }} />
          : <p className="text-xs text-text-tertiary">No pass has run yet. The scheduled pass runs at 07:50 UTC, or run one now.</p>}
      </Panel>
      <Panel title="Applied changes and mode history" sub="Append-only: every promotion or roll-back the autopilot applied, and every switch between advise and auto.">
        {d.applied.length ? d.applied.map((a) => <p key={a.at + a.task} className="text-xs py-0.5">{a.at.slice(0, 16).replace('T', ' ')} · {a.title}: <b>{a.action}</b> {a.model ?? ''} — {a.reason}</p>)
          : <p className="text-xs text-text-tertiary">No change applied yet.</p>}
        {d.mode_changes.map((m) => <p key={m.recorded_at} className="text-xs py-0.5 text-text-secondary">{m.recorded_at.slice(0, 16).replace('T', ' ')} · {m.by} switched {m.from} → {m.to}{m.reason ? ` (${m.reason})` : ''}</p>)}
      </Panel>
    </div>
  );
}
