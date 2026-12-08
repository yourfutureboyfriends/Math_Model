/** Statistical tests on the engine's walk-forward record: Model Confidence Set, Diebold–Mariano against the champion,
 *  Murphy decomposition and the Giacomini–Rossi fluctuation test (api/ml/forecast_diagnostics.py). */
import { useMemo, useState } from 'react';
import { fixedDp, pct } from '@/lib/format';
import { EChart } from '@/components/ml/ui/EChart';
import { axisStyle, chartTheme } from '@/components/ml/ui/chartHelpers';
import { DataGrid, type GridColumns } from '@/components/ml/ui/DataGrid';
import { Hint, Panel, Stat } from '@/components/ml/ui/Controls';
import { setMlTab, setMlTask } from '@/components/ml/mlShared';
import { type DiagModel, type DiagnosticsSummaryRow, VERDICT_TEXT, alwaysOn, edgeText, episodeText, mcsVerdict, useDiagnosticsQ, useDiagnosticsSummaryQ, usefulText, valueChartModels, weakness } from './diagnosticsLib';


const level = (alpha: number) => `${Math.round((1 - alpha) * 100)}%`;
const p3 = (v: number | null | undefined) => (v == null ? '—' : v < 0.001 ? '<0.001' : fixedDp(v, 3));

export function ForecastDiagnostics({ task }: { task: string }) {
  const q = useDiagnosticsQ(task);
  // A payload without the ranked models and the confidence set (an older backend) is treated as not available.
  const d = q.data && Array.isArray(q.data.ranked) && q.data.models && q.data.mcs?.full ? q.data : undefined;
  const [pick, setPick] = useState<string | null>(null);
  const rows = useMemo(() => (d ? d.ranked.filter((k) => d.models[k]).map((k) => ({ k, ...d.models[k] })) : []), [d]);
  if (q.isError) return <Panel title="Which models are really better?"><p className="text-xs text-amber">{(q.error as Error).message}</p></Panel>;
  if (q.data && !d) return <Panel title="Which models are really better?"><p className="text-xs text-text-tertiary">The server returned no test results for this task — restart the backend to load the diagnostics endpoint.</p></Panel>;
  if (!d) return <Panel title="Which models are really better?"><p className="text-xs text-text-tertiary">Running the tests on the walk-forward record…</p></Panel>;
  type Row = (typeof rows)[number];
  const total = rows.length;
  const verdict = mcsVerdict(d.mcs.full.members, total);
  const challengers = rows.filter((r) => r.k !== d.base && r.fluctuation_vs_champion);
  const chosen = (pick && d.models[pick]?.fluctuation_vs_champion ? pick : null) ?? (d.ranked.find((k) => k !== d.base && d.models[k].fluctuation_vs_champion) ?? null);
  const f = chosen ? d.models[chosen].fluctuation_vs_champion : null;
  const t = chartTheme();
  const fluctOpt = f && {
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => fixedDp(v, 2) },
    grid: { left: 40, right: 76, top: 24, bottom: 28 },
    xAxis: { type: 'category', data: f.series.map((s) => s.end), boundaryGap: false, ...axisStyle(t) },
    // keep both significance bounds in view even when the statistic never reaches them
    yAxis: { type: 'value', ...axisStyle(t), min: (v: { min: number }) => Math.floor(Math.min(v.min, -f.critical) - 0.5), max: (v: { max: number }) => Math.ceil(Math.max(v.max, f.critical) + 0.5) },
    series: [{
      name: `${d.models[chosen!].name} vs champion`, type: 'line', showSymbol: false, data: f.series.map((s) => s.stat),
      lineStyle: { width: 2, color: t.series[0] }, itemStyle: { color: t.series[0] },
      markLine: { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: t.mutedText },
        label: { color: t.mutedText, fontSize: 10, formatter: (p: { value: number }) => (p.value > 0 ? 'better (5%)' : p.value < 0 ? 'worse (5%)' : '') },
        data: [{ yAxis: f.critical }, { yAxis: -f.critical }, { yAxis: 0, lineStyle: { type: 'solid', color: t.border }, label: { show: false } }] },
    }],
  };
  const valueKeys = valueChartModels(d.ranked, d.base).filter((k) => d.models[k].value);
  const valueOpt = valueKeys.length > 0 && {
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => (v == null ? '—' : pct(v)) },
    legend: { top: 0, left: 0, type: 'scroll' },
    grid: { left: 44, right: 16, top: 28, bottom: 36 },
    xAxis: { type: 'category', data: d.models[valueKeys[0]].value!.curve.map((c) => `${Math.round(c.alpha * 100)}%`), boundaryGap: false,
      name: 'cost of acting ÷ loss avoided', nameLocation: 'middle', nameGap: 24, ...axisStyle(t) },
    yAxis: { type: 'value', min: -0.5, max: 1, ...axisStyle(t), axisLabel: { ...axisStyle(t).axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: valueKeys.map((k, i) => ({
      name: d.models[k].name, type: 'line', showSymbol: false, data: d.models[k].value!.curve.map((c) => (c.value == null ? null : Math.max(c.value, -0.5))),
      lineStyle: { width: k === d.base ? 1.5 : 2, type: k === d.base ? 'dashed' : 'solid', color: k === d.base ? t.mutedText : t.series[i % t.series.length] },
      itemStyle: { color: k === d.base ? t.mutedText : t.series[i % t.series.length] },
      ...(i === 0 ? { markLine: { silent: true, symbol: 'none', lineStyle: { color: t.border }, label: { show: false }, data: [{ yAxis: 0 }] } } : {}),
    })),
  };
  const mcsPill = (inSet: boolean | null, p: number | null) => inSet == null ? '—'
    : <span className="ml-pill" data-tone={inSet ? 'eligible' : 'shadow'}>{inSet ? 'tied for best' : 'worse'} · p {p3(p)}</span>;
  const cols: GridColumns<Row> = [
    { id: 'model', header: 'Model', accessorKey: 'name', enableHiding: false },
    { header: 'Brier', accessorKey: 'brier', meta: { numeric: true }, sortDescFirst: false, cell: (c) => fixedDp(c.getValue(), 4) },
    { header: 'Skill', accessorKey: 'skill', meta: { numeric: true, title: 'Brier skill vs the base rate known at each refit' }, cell: (c) => (c.getValue() == null ? '—' : pct(c.getValue())) },
    { id: 'mcs', header: `${level(d.mcs.full.alpha)} confidence set`, accessorKey: 'mcs_p', meta: { numeric: true, title: 'Model Confidence Set (Hansen, Lunde & Nason 2011): in the set = cannot be shown worse than the best' }, cell: (c) => mcsPill(c.row.original.in_mcs, c.row.original.mcs_p) },
    { id: 'mcs_recent', header: `Since ${d.mcs.recent_from}`, accessorKey: 'mcs_p_recent', meta: { numeric: true }, cell: (c) => mcsPill(c.row.original.in_mcs_recent, c.row.original.mcs_p_recent) },
    { id: 'dm', header: 'DM p vs champion', accessorFn: (r) => r.dm_vs_champion?.p ?? null, meta: { numeric: true, title: 'Diebold–Mariano (HAC, Harvey–Leybourne–Newbold), one-sided: chance the model is not better than the champion' },
      cell: (c) => { const v = c.getValue() as number | null; return <span className={v != null && v < 0.05 ? 'ml-tone-good' : ''}>{p3(v)}</span>; } },
    { id: 'rel', header: 'Reliability', accessorFn: (r) => r.murphy.reliability, meta: { numeric: true, title: 'Calibration error (lower is better)' }, cell: (c) => fixedDp(c.getValue(), 4) },
    { id: 'res', header: 'Resolution', accessorFn: (r) => r.murphy.resolution, meta: { numeric: true, title: 'Discrimination (higher is better)' }, cell: (c) => fixedDp(c.getValue(), 4) },
    { id: 'weak', header: 'Main weakness', accessorFn: (r) => weakness(r.murphy), cell: (c) => c.getValue() as string },
    { id: 'value', header: 'Peak value', accessorFn: (r: DiagModel) => r.value?.peak ?? null, meta: { numeric: true, title: 'Best relative economic value over cost/loss ratios (Richardson 2000): share of a perfect forecast’s saving over the base rate' },
      cell: (c) => (c.getValue() == null ? '—' : pct(c.getValue())) },
    { id: 'useful', header: 'Worth acting on for', accessorFn: (r: DiagModel) => usefulText(r.value) },
    { id: 'episodes', header: 'Episodes caught', accessorFn: (r: DiagModel) => r.episodes?.caught ?? null, meta: { numeric: true, title: 'Runs of yes-months in which the model crossed its best decision threshold, and the share of no-months it flagged (false-positive rate)' },
      cell: (c) => { const e = c.row.original.episodes; return <Hint text={e ? `Threshold ${pct(e.threshold)} (the cost/loss ratio where its decision value peaks). Median first warning ${e.median_delay ?? '—'} months into a run; ${e.false_alarm_runs} runs of false alarms; precision ${e.precision == null ? '—' : pct(e.precision)}.` : ''}>
        <span className={alwaysOn(e) ? 'text-amber' : ''}>{episodeText(e)}{alwaysOn(e) ? ' — always on' : ''}</span></Hint>; } },
    { id: 'state', header: 'When it helps', accessorFn: (r: Row) => r.conditional_vs_champion?.reading ?? (r.k === d.base ? 'baseline' : '—'),
      meta: { title: 'Giacomini–White conditional ability vs the champion: is the gap predictable from how risky the outlook looked (the champion’s probability, terciles)?' },
      cell: (c) => { const g = c.row.original.conditional_vs_champion; return <Hint text={g ? `GW p ${p3(g.p)}. Mean Brier gain by risk: ${g.by_risk.map((b) => `${b.risk} ${b.mean_gain == null ? '—' : fixedDp(b.mean_gain * 1000, 1)}‰`).join(' · ')}` : ''}><span>{c.getValue() as string}</span></Hint>; } },
    { id: 'bands', header: 'Calibration misses', accessorFn: (r: DiagModel) => r.murphy.bins_outside_band ?? null, meta: { numeric: true, title: 'Probability bins whose observed frequency falls outside the 5–95% consistency band (Bröcker & Smith 2007); bands assume independent months, so treat small counts as indicative' } },
    { id: 'edge', header: 'Edge over time', accessorFn: (r: DiagModel) => edgeText(r.fluctuation_vs_champion), cell: (c) => c.row.original.k === d.base ? 'baseline' : c.getValue() as string },
  ];
  return (
    <Panel title="Which models are really better? — statistical tests"
      sub={<>{d.basis} {d.months} months {d.period?.[0]}–{d.period?.[1]}, {d.positives} yes-months, {d.horizon}-month horizon; bootstrap blocks of {d.mcs.full.block_months} months for overlapping outcomes.</>}>
      <div className="flex flex-wrap gap-2 mb-2">
        <Stat label={`${level(d.mcs.full.alpha)} confidence set`} value={`${d.mcs.full.members.length} of ${total}`} tone={verdict === 'indistinguishable' ? 'warn' : 'good'} hint={VERDICT_TEXT[verdict]} />
        <Stat label={`Set since ${d.mcs.recent_from}`} value={d.mcs.recent ? `${d.mcs.recent.members.length} of ${total}` : '—'} />
        <Stat label="Beat the champion (DM, 5%)" value={String(d.significant_vs_base.length)} tone={d.significant_vs_base.length ? 'good' : undefined}
          hint={d.significant_vs_base.map((k) => d.models[k].name).join(', ') || 'None — no model is significantly better than the baseline logistic.'} />
        <Stat label="Lowest Brier" value={d.models[d.ranked[0]]?.name ?? '—'} />
      </div>
      <p className="text-xs text-text-secondary mb-2">{VERDICT_TEXT[verdict]}</p>
      <DataGrid data={rows} columns={cols} initialSort={[{ id: 'brier', desc: false }]} filterPlaceholder="Filter models…" rowClassName={(r) => (r.in_mcs ? '' : 'opacity-70')} />
      {f && <div className="mt-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Hint text="Giacomini & Rossi (2010): the Diebold–Mariano statistic over rolling windows. Above the upper dashed line the model was significantly better than the champion in that window; below the lower line, significantly worse.">
            <span className="font-medium">Fluctuation test — rolling {f.window}-month edge over the champion</span>
          </Hint>
          <select aria-label="Model for the fluctuation test" className="h-7 bg-surface-2 border border-border rounded" value={chosen ?? ''} onChange={(e) => setPick(e.target.value)}>
            {challengers.map((r) => <option key={r.k} value={r.k}>{r.name}</option>)}
          </select>
          <span className="text-text-tertiary">latest {fixedDp(f.latest, 2)} · bound ±{fixedDp(f.critical, 2)}</span>
        </div>
        <EChart option={fluctOpt!} height={220} ariaLabel="Fluctuation test statistic over time" />
      </div>}
      {valueOpt && <div className="mt-3">
        <Hint text="Relative economic value (Richardson 2000). A user pays a cost C to protect against a loss L and acts when the forecast probability exceeds C/L. 100% = all the saving a perfect forecast would bring over acting on the base rate; 0 = none; below 0 = acting on the model costs more than ignoring it.">
          <span className="text-xs font-medium">Decision value — who is this forecast worth acting on for?</span>
        </Hint>
        <EChart option={valueOpt} height={240} ariaLabel="Relative economic value by cost/loss ratio" />
      </div>}
    </Panel>
  );
}

export function DiagnosticsSummaryPanel() {
  const q = useDiagnosticsSummaryQ();
  const rows = (Array.isArray(q.data?.tasks) ? q.data.tasks : []).filter((r) => !r.error);
  type Row = DiagnosticsSummaryRow;
  const cols: GridColumns<Row> = [
    { id: 'task', header: 'Task', accessorFn: (r) => r.title ?? r.task },
    { header: 'Lowest Brier', accessorKey: 'best_name' },
    { header: 'Its skill', accessorKey: 'best_skill', meta: { numeric: true }, cell: (c) => (c.getValue() == null ? '—' : pct(c.getValue())) },
    { id: 'mcs', header: 'Tied for best', accessorFn: (r) => r.mcs?.length ?? 0, meta: { numeric: true, title: 'Models in the 90% Model Confidence Set' },
      cell: (c) => <Hint text={(c.row.original.mcs_names ?? c.row.original.mcs ?? []).join(', ')}><span>{c.getValue() as number}</span></Hint> },
    { id: 'recent', header: `Since ${q.data?.recent_from ?? '2013'}`, accessorFn: (r) => r.mcs_recent?.length ?? null, meta: { numeric: true } },
    { id: 'sig', header: 'Significantly beat champion', accessorFn: (r) => (r.significant_names ?? r.significant_vs_champion ?? []).join(', ') || 'none' },
    { id: 'value', header: 'Best’s peak value', accessorKey: 'best_value_peak', meta: { numeric: true, title: 'Relative economic value at the best cost/loss ratio' }, cell: (c) => (c.getValue() == null ? '—' : pct(c.getValue())) },
    { id: 'best_ep', header: 'Best caught', accessorFn: (r) => (r.best_episodes ? `${r.best_episodes.caught}/${r.best_episodes.episodes}` : '—') },
    { id: 'statedep', header: 'Helps in some states', accessorFn: (r) => (r.state_dependent_vs_champion ?? []).join(', ') || 'none' },
    { id: 'deep', header: 'Deep net tied for best', accessorFn: (r) => (r.deep_in_mcs == null ? '—' : r.deep_in_mcs ? 'yes' : 'no') },
  ];
  return (
    <Panel title="Model significance across tasks" sub={`${q.data?.method ?? 'Model Confidence Set and Diebold–Mariano tests'} Click a task for its full tests in the Model lab.`}>
      {q.isError ? <p className="text-xs text-amber">{(q.error as Error).message}</p>
        : !q.data ? <p className="text-xs text-text-tertiary">Running the tests on every task…</p>
          : <DataGrid data={rows} columns={cols} filterPlaceholder="Filter tasks…" onRowClick={(r) => { setMlTask(r.task); setMlTab('lab'); }} />}
    </Panel>
  );
}
