// Macro monitoring rules (in-app only): selected releases, revisions, thresholds, regime changes and overdue sources.
// Alerts go to the existing workflow inbox with dedupe + cooldown; data-quality alerts are labelled apart from
// economic signals. No external messages are sent.
import { useState } from 'react';
import { PanelHeader, States } from './shared';
import { WS_API, send, useWorkspaceJSON } from './shared.lib';

type Rule = { id: string; kind: string; category: string; params: Record<string, unknown>; cooldown_minutes: number; enabled: boolean; last_fired_at: string | null };
type Eval = { fired: { rule: string; summary: string; category: string }[]; suppressed: { rule: string; reason: string }[]; delivery: string };

export function MacroMonitorSection() {
  const load = useWorkspaceJSON<{ rules: Rule[] }>(`${WS_API}/rules`);
  const [kind, setKind] = useState('release');
  const [msg, setMsg] = useState<string | null>(null);
  const [result, setResult] = useState<Eval | null>(null);
  const add = async (form: HTMLFormElement) => {
    const f = new FormData(form);
    const params: Record<string, unknown> = {};
    if (f.get('series_id')) params.series_id = String(f.get('series_id')).toUpperCase();
    if (kind === 'threshold') { if (f.get('output')) params.output = f.get('output'); params.op = f.get('op'); params.value = Number(f.get('value')); }
    try { await send(`${WS_API}/rules`, 'POST', { kind, params, cooldown_minutes: Number(f.get('cooldown')) }); setMsg('Rule saved.'); load.reload(); }
    catch (e) { setMsg(`Not saved: ${e instanceof Error ? e.message : e}`); }
  };
  const evaluate = async () => {
    try { setResult(await send<Eval>(`${WS_API}/rules/evaluate`, 'POST')); } catch (e) { setMsg(`Evaluation failed: ${e instanceof Error ? e.message : e}`); }
  };
  const remove = async (id: string) => { try { await send(`${WS_API}/rules/${encodeURIComponent(id)}`, 'DELETE'); load.reload(); } catch (e) { setMsg(String(e)); } };
  return (
    <div>
      <PanelHeader title="Macro Monitoring" sub="in-app alerts · dedupe + cooldown" right={<button type="button" className="text-2xs underline" onClick={evaluate}>Check now</button>} />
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
          {result.fired.length ? result.fired.map((f, k) => <p key={k}>{f.category === 'data_quality' ? '▲' : '◆'} {f.summary}</p>) : <p>No new alerts ({result.suppressed.length} suppressed as duplicates or in cooldown).</p>}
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
