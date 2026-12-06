// KPI tripwires (stock pages): alerts on the company's own reported figures — set a level on gross margin, leverage,
// share count … or "tell me when the next 10-Q lands". Stored as ordinary alerts (ALRT) on fund:SYMBOL:metric.
import { useMemo, useState } from 'react';
import { Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { errorMessage } from '@/lib/errors';
import { Panel } from './shared';
import { useJSON } from './shared.lib';
import { call } from './MyTools.lib';
import { type TripKind, type TripPanel, describeTrip, levelProblem, toInput, toStored, unitHint } from './Tripwires.lib';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary';

export function KpiTripwires({ symbol }: { symbol: string }) {
  const q = useJSON<TripPanel>(`/api/v1/mkt/tripwires/${encodeURIComponent(symbol)}`);
  const d = q.data;
  const [metric, setMetric] = useState('gross_margin');
  const [kind, setKind] = useState<TripKind>('field_below');
  const [level, setLevel] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const groups = useMemo(() => [...new Set((d?.metrics ?? []).map((m) => m.group))], [d?.metrics]);
  if (q.error || !d || !d.available) return null;                // not a covered US SEC filer: stay quiet
  const m = d.metrics.find((x) => x.key === metric) ?? d.metrics[0];
  const create = async (body: { metric: string; kind: TripKind; value: number }) => {
    setBusy(true); setErr(null);
    try {
      await call('/api/v1/mkt/alerts', 'POST', { symbol: `fund:${d.symbol}:${body.metric}`, kind: body.kind, value: body.value });
      setLevel(''); q.retry();
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const submit = () => {
    const v = toStored(level, m.unit);
    const p = levelProblem(kind, v, m.value);
    if (p) { setErr(p); return; }
    create({ metric: m.key, kind, value: v ?? 0 });
  };
  const remove = async (id: number) => {
    try { await call(`/api/v1/mkt/alerts/${id}`, 'DELETE'); q.retry(); } catch (e) { setErr(errorMessage(e)); }
  };
  const active = d.tripwires.filter((t) => t.active);
  const fired = d.tripwires.filter((t) => !t.active);
  return (
    <Panel title={`KPI tripwires — ${d.symbol}`} right={<span className="text-[10px] text-text-tertiary">figures to {d.period_end ?? '—'} · filed {d.filed ?? '—'}</span>}>
      {d.suggestions.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-[11px] mb-2">
          <span className="text-text-tertiary mr-1">Suggested</span>
          {d.suggestions.map((s) => (
            <button key={`${s.metric}:${s.kind}`} disabled={busy} onClick={() => create(s)} title="Add this tripwire"
              className="px-2 py-0.5 border border-border text-text-secondary hover:text-bloomberg hover:border-bloomberg disabled:opacity-40">+ {s.text}</button>))}
        </div>)}
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Figure" value={m.key} onChange={(e) => { setMetric(e.target.value); setLevel(''); setErr(null); }} className={cn(inp, 'min-w-[12rem]')}>
          {groups.map((g) => <optgroup key={g} label={g}>{d.metrics.filter((x) => x.group === g).map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</optgroup>)}
        </select>
        <select aria-label="Condition" value={kind} onChange={(e) => setKind(e.target.value as TripKind)} className={inp}>
          <option value="field_below">falls below</option><option value="field_above">rises above</option></select>
        <input aria-label="Level" value={level} onChange={(e) => setLevel(e.target.value)} placeholder={toInput(m.value, m.unit) || 'level'} className={cn(inp, 'w-24')} />
        <span className="text-[11px] text-text-tertiary w-6">{unitHint(m.unit)}</span>
        <button onClick={submit} disabled={busy} className="px-3 py-1 text-xs bg-bloomberg text-bg disabled:opacity-40">Add tripwire</button>
        <span className="text-[11px] text-text-tertiary">now {m.value_text ?? '—'}{m.sector_pct != null ? ` · ${Math.round(m.sector_pct)}th pct in sector` : ''}</span>
      </div>
      {m.desc && <p className="text-[10px] text-text-tertiary mt-1">{m.desc}</p>}
      {err && <p className="text-[11px] text-red mt-1">{err}</p>}
      {(active.length > 0 || fired.length > 0) && (
        <ul className="mt-2 space-y-0.5">
          {active.map((t) => (
            <li key={t.id} className="flex items-center justify-between gap-2 text-[11px]">
              <span className="text-text-primary">{describeTrip(t, d.metrics)} <span className="text-text-tertiary">· now {t.current_text ?? '—'}</span></span>
              <button onClick={() => remove(t.id)} aria-label="Delete tripwire" className="text-text-tertiary hover:text-red"><Trash2 size={11} /></button>
            </li>))}
          {fired.map((t) => (
            <li key={t.id} className="flex items-center justify-between gap-2 text-[11px]">
              <span className="text-amber" title={t.triggered_text ?? undefined}>Fired {t.triggered_at?.slice(0, 10)}: {t.triggered_text ?? describeTrip(t, d.metrics)}</span>
              <button onClick={() => remove(t.id)} aria-label="Delete tripwire" className="text-text-tertiary hover:text-red"><Trash2 size={11} /></button>
            </li>))}
        </ul>)}
      <p className="text-[10px] text-text-tertiary mt-2">{d.note} All your tripwires are also listed under Alerts (ALRT).</p>
    </Panel>
  );
}
