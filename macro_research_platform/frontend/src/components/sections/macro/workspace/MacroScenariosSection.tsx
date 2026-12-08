// Macro scenario workbench: saved HYPOTHETICAL shocks, priced (where supported) by the existing What-if factor
// engine. User assumptions, model estimates and unsupported shocks are shown apart; nothing here changes model
// settings, positions or orders.
import { useState } from 'react';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { PanelHeader, States } from './shared';
import { TradingDraftForm } from './TradingDraftForm';
import { WS_API, fmtNum, fmtTime, send, useWorkspaceJSON } from './shared.lib';

type Shock = { kind: string; magnitude: number; units: string; assumed_10y_passthrough_bp?: number };
type Scenario = { id: string; name: string; label: string; horizon: string; baseline_date: string; transmission_assumptions: string; shocks: Shock[]; version: number; updated_at: string };
type List = { scenarios: Scenario[]; supported: Record<string, { units: string; description: string }>; unsupported: Record<string, { units: string; reason: string }> };
type Run = { label: string; method: string; data_window: string; isolation: string;
             user_assumptions: { statement: string }[]; unsupported_shocks: { shock: string; magnitude: number; units: string; reason: string }[];
             unsupported_exposures: { instruments_without_loadings: string[]; book: string | null };
             model_estimate: null | { book: { available: boolean; pnl?: number; pnl_pct_capital?: number | null; reason?: string };
                                       models: { name: string; available: boolean; tactical?: { return: number } }[] } };

export function MacroScenariosSection() {
  const load = useWorkspaceJSON<List>(`${WS_API}/scenarios`);
  const theme = useChartTheme();
  const [shocks, setShocks] = useState<Shock[]>([{ kind: 'curve_parallel', magnitude: 25, units: 'bp' }]);
  const [msg, setMsg] = useState<string | null>(null);
  const [runs, setRuns] = useState<Record<string, Run | string>>({});
  const [drafting, setDrafting] = useState<string | null>(null);
  const kinds = load.data ? { ...Object.fromEntries(Object.entries(load.data.supported).map(([k, v]) => [k, v.units])),
                              ...Object.fromEntries(Object.entries(load.data.unsupported).map(([k, v]) => [k, v.units])) } : {};
  const save = async (form: HTMLFormElement) => {
    const f = new FormData(form);
    try {
      await send(`${WS_API}/scenarios`, 'POST', { name: f.get('name'), horizon: f.get('horizon'), baseline_date: f.get('baseline_date'),
        transmission_assumptions: f.get('assumptions'), shocks: shocks.map((s) => ({ ...s, units: kinds[s.kind] })) });
      setMsg('Saved as a hypothetical scenario.'); load.reload();
    } catch (e) { setMsg(`Not saved: ${e instanceof Error ? e.message : e}`); }
  };
  const run = async (id: string) => {
    setRuns((r) => ({ ...r, [id]: 'Running…' }));
    try { const out = await send<Run>(`${WS_API}/scenarios/${encodeURIComponent(id)}/run`, 'POST'); setRuns((r) => ({ ...r, [id]: out })); }
    catch (e) { setRuns((r) => ({ ...r, [id]: `Failed: ${e instanceof Error ? e.message : e}` })); }
  };
  const handoff = async (s: Scenario) => {
    try { const r = await send<{ id: string }>(`${WS_API}/handoff`, 'POST', { source: 'scenario', scenario_id: s.id, title: `Scenario: ${s.name}` }); setMsg(`Attached to research record ${r.id}.`); }
    catch (e) { setMsg(`Not attached: ${e instanceof Error ? e.message : e}`); }
  };
  return (
    <div>
      <PanelHeader title="Macro Scenarios" sub="hypothetical shocks — not forecasts" />
      <States load={load} empty="No scenarios saved for this account/fund yet." isEmpty={(d) => d.scenarios.length === 0}>
        {(d) => (
          <ul className="space-y-2">
            {d.scenarios.map((s) => {
              const r = runs[s.id];
              return (
                <li key={s.id} className="rounded-xl border border-border bg-surface-1 p-3 text-xs shadow-sm space-y-1.5">
                  <div className="flex flex-wrap gap-2 items-center">
                    <span className="rounded text-2xs border border-amber/50 bg-amber/10 text-amber px-1.5 py-0.5 font-mono">{s.label}</span>
                    <b>{s.name}</b><span className="text-text-tertiary">horizon {s.horizon} · baseline {s.baseline_date} · v{s.version} · {fmtTime(s.updated_at)}</span>
                    <button type="button" className="ml-auto rounded border border-bloomberg/50 bg-bloomberg/10 px-2 py-0.5 font-mono text-2xs text-bloomberg hover:bg-bloomberg/20" onClick={() => run(s.id)}>Run</button>
                    <button type="button" className="rounded border border-border px-2 py-0.5 text-2xs text-text-secondary hover:text-text-primary" onClick={() => handoff(s)}>Attach to research note</button>
                    <button type="button" className="rounded border border-border px-2 py-0.5 text-2xs text-text-secondary hover:text-text-primary" onClick={() => setDrafting(s.id)}>Draft Trading idea</button>
                  </div>
                  <p className="text-text-secondary">Shocks: {s.shocks.map((x) => `${x.kind} ${x.magnitude > 0 ? '+' : ''}${x.magnitude} ${x.units}`).join(', ')}</p>
                  <p className="text-text-tertiary">Transmission assumptions (user): {s.transmission_assumptions}</p>
                  {drafting === s.id && <TradingDraftForm source="scenario" scenarioId={s.id} onClose={() => setDrafting(null)} />}
                  {typeof r === 'string' && r && <p role="status">{r}</p>}
                  {r && typeof r !== 'string' && (
                    <div className="mt-1 space-y-0.5" data-testid="scenario-result">
                      <p><b>User assumptions:</b> {r.user_assumptions.length ? r.user_assumptions.map((a) => a.statement).join(' ') : 'none beyond the shocks'}</p>
                      <p><b>Model estimate (factor-model association):</b> {r.model_estimate ? (r.model_estimate.book.available
                        ? `book P&L ${fmtNum(r.model_estimate.book.pnl, 0)}${r.model_estimate.book.pnl_pct_capital != null ? ` (${fmtNum(r.model_estimate.book.pnl_pct_capital * 100)}% of capital)` : ''}`
                        : `book not estimated — ${r.model_estimate.book.reason}`) : 'no supported shock to price'}</p>
                      {r.model_estimate?.models.filter((m) => m.available).map((m) => <p key={m.name} className="text-text-tertiary">{m.name} tactical portfolio: {fmtNum((m.tactical?.return ?? NaN) * 100)}%</p>)}
                      {r.model_estimate && r.model_estimate.models.filter((m) => m.available && typeof m.tactical?.return === 'number').length > 0 && (() => {
                        const ms = r.model_estimate!.models.filter((m) => m.available && typeof m.tactical?.return === 'number');
                        const ax = axisStyle(theme);
                        return (
                          <div className="mt-1.5 rounded-lg border border-border-subtle bg-surface-2/40 p-2">
                            <EChart
                              height={Math.max(115, ms.length * 26 + 24)}
                              ariaLabel={`Scenario ${s.name} tactical portfolio return impact`}
                              option={{
                                grid: { left: 8, right: 44, top: 8, bottom: 16, containLabel: true },
                                toolbox: { show: false },
                                tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
                                xAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
                                yAxis: { ...ax, type: 'category', inverse: true, data: ms.map((m) => m.name), axisLine: { show: false }, splitLine: { show: false } },
                                series: [{
                                  type: 'bar',
                                  barMaxWidth: 14,
                                  data: ms.map((m) => {
                                    const pctVal = Number(fixedDp((m.tactical?.return ?? 0) * 100, 2));
                                    return { value: pctVal, itemStyle: { borderRadius: pctVal >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4], color: pctVal >= 0 ? alpha(theme.green, 0.82) : alpha(theme.red, 0.82) } };
                                  }),
                                  label: { show: true, position: 'right', formatter: '{c}%', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
                                }],
                              }}
                            />
                          </div>
                        );
                      })()}
                      {r.unsupported_shocks.length > 0 && <p className="text-amber">Not priced: {r.unsupported_shocks.map((u) => `${u.shock} (${u.reason})`).join(' ')}</p>}
                      {r.unsupported_exposures.instruments_without_loadings.length > 0 && <p className="text-amber">No exposure model for: {r.unsupported_exposures.instruments_without_loadings.join(', ')}</p>}
                      <p className="text-2xs text-text-tertiary">{r.method} {r.data_window} {r.isolation}</p>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </States>
      {load.data && (
        <form className="mt-3 border border-border p-2 text-2xs grid gap-1" onSubmit={(e) => { e.preventDefault(); save(e.currentTarget); }}>
          <div className="grid md:grid-cols-3 gap-1">
            <label className="flex flex-col">Name<input name="name" required minLength={3} className="bg-surface-2 border border-border px-1" /></label>
            <label className="flex flex-col">Horizon<input name="horizon" required defaultValue="instantaneous" className="bg-surface-2 border border-border px-1" /></label>
            <label className="flex flex-col">Baseline date<input name="baseline_date" type="date" required defaultValue={new Date().toISOString().slice(0, 10)} className="bg-surface-2 border border-border" /></label>
          </div>
          <label className="flex flex-col">Transmission assumptions (required)<textarea name="assumptions" required minLength={10} className="bg-surface-2 border border-border px-1" /></label>
          {shocks.map((s, i) => (
            <div key={i} className="flex flex-wrap gap-1 items-center">
              <select aria-label="Shock kind" value={s.kind} onChange={(e) => setShocks(shocks.map((x, j) => j === i ? { ...x, kind: e.target.value } : x))} className="bg-surface-2 border border-border">
                {Object.keys(kinds).map((k) => <option key={k} value={k}>{k}{load.data!.unsupported[k] ? ' (not priced)' : ''}</option>)}
              </select>
              <input aria-label="Magnitude" type="number" step="any" value={s.magnitude} onChange={(e) => setShocks(shocks.map((x, j) => j === i ? { ...x, magnitude: Number(e.target.value) } : x))} className="bg-surface-2 border border-border w-20 px-1" />
              <span>{kinds[s.kind]}</span>
              {s.kind === 'policy_rate' && <input aria-label="Assumed 10Y pass-through (bp)" placeholder="assumed 10Y bp (optional)" type="number" step="any"
                onChange={(e) => setShocks(shocks.map((x, j) => j === i ? { ...x, assumed_10y_passthrough_bp: e.target.value === '' ? undefined : Number(e.target.value) } : x))} className="bg-surface-2 border border-border w-40 px-1" />}
              <button type="button" aria-label="Remove shock" onClick={() => setShocks(shocks.filter((_, j) => j !== i))}>×</button>
            </div>
          ))}
          <div className="flex gap-2"><button type="button" className="underline" onClick={() => setShocks([...shocks, { kind: 'usd', magnitude: 0, units: 'pct' }])}>Add shock</button>
            <button type="submit" className="border border-border px-2 py-0.5 ml-auto">Save scenario</button></div>
          {msg && <p role="status">{msg}</p>}
        </form>
      )}
    </div>
  );
}
