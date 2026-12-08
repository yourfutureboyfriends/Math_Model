/** What moved each served forecast, input by input, with the served probability's 90% estimation band. */
import { useState } from 'react';
import { fixedDp, pct } from '@/lib/format';
import { EChart } from '@/components/ml/ui/EChart';
import { axisStyle, useChartTheme } from '@/components/ml/ui/chartHelpers';
import { DataGrid, type GridColumns } from '@/components/ml/ui/DataGrid';
import { Hint, Panel, Segmented } from '@/components/ml/ui/Controls';
import { setMlTab, setMlTask } from '@/components/ml/mlShared';
import { LAGS, type MoveDriver, type MovesRow, moveSentence, ppText, useMovesQ, useMovesSummaryQ, waterfall } from './movesLib';

const lagOptions = LAGS.map((l) => ({ value: l, label: l === '1' ? '1 month' : `${l} months` }));
const tone = (v: number | null | undefined) => (v == null || Math.abs(v) < 0.05 ? '' : v > 0 ? 'ml-tone-bad' : 'ml-tone-good');

/** Per task (Explainability): waterfall of the move and the drivers table. */
export function ForecastMoves({ task }: { task: string }) {
  const q = useMovesQ(task);
  const t = useChartTheme();
  const [lag, setLag] = useState<(typeof LAGS)[number]>('1');
  const d = q.data?.comparisons ? q.data : undefined;
  if (q.isError) return <Panel title="What moved this forecast"><p className="text-xs text-amber">{(q.error as Error).message}</p></Panel>;
  if (!d) return <Panel title="What moved this forecast"><p className="text-xs text-text-tertiary">Rebuilding the served model…</p></Panel>;
  const c = d.comparisons[lag] ?? d.comparisons['1'];
  if (!c) return <Panel title="What moved this forecast"><p className="text-xs text-text-tertiary">No earlier month with complete inputs to compare against.</p></Panel>;
  const w = waterfall(c);
  const cats = [`${c.from_inputs}`, ...w.bars.map((b) => b.label), `${c.to_inputs}`];
  const opt = {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (ps: { dataIndex: number }[]) => {
      const i = ps[0]?.dataIndex ?? 0;
      if (i === 0) return `Forecast on ${c.from_inputs} inputs: ${fixedDp(w.start, 1)}%`;
      if (i === cats.length - 1) return `Forecast on ${c.to_inputs} inputs: ${fixedDp(w.end, 1)}%`;
      return `${w.bars[i - 1].label}: ${ppText(w.bars[i - 1].pp)}`;
    } },
    grid: { left: 44, right: 16, top: 16, bottom: 72 },
    xAxis: { type: 'category', data: cats, ...axisStyle(t), axisLabel: { ...axisStyle(t).axisLabel, interval: 0, rotate: 28, width: 120, overflow: 'truncate' } },
    yAxis: { type: 'value', ...axisStyle(t), scale: true, axisLabel: { ...axisStyle(t).axisLabel, formatter: (v: number) => `${fixedDp(v, 0)}%` } },
    series: [
      { type: 'bar', stack: 'w', silent: true, itemStyle: { color: 'transparent' }, data: [0, ...w.bars.map((b) => b.base), 0] },
      { type: 'bar', stack: 'w', barMaxWidth: 34, data: [
        { value: w.start, itemStyle: { color: t.mutedText, borderRadius: [3, 3, 0, 0] } },
        ...w.bars.map((b) => ({ value: b.size, itemStyle: { color: b.up ? t.red : t.green, borderRadius: 3 } })),
        { value: w.end, itemStyle: { color: t.series[0], borderRadius: [3, 3, 0, 0] } }],
        label: { show: true, position: 'top', color: t.text, fontSize: 10, formatter: (p: { dataIndex: number }) => (p.dataIndex === 0 ? `${fixedDp(w.start, 1)}%` : p.dataIndex === cats.length - 1 ? `${fixedDp(w.end, 1)}%` : ppText(w.bars[p.dataIndex - 1].pp)) } },
    ],
  };
  const cols: GridColumns<MoveDriver> = [
    { header: 'Input', accessorKey: 'label', cell: (c2) => <span className="text-text-primary">{c2.getValue() as string}</span> },
    { header: c.from_inputs, accessorKey: 'before', meta: { numeric: true }, cell: (c2) => fixedDp(c2.getValue() as number, 2) },
    { header: c.to_inputs, accessorKey: 'after', meta: { numeric: true }, cell: (c2) => fixedDp(c2.getValue() as number, 2) },
    { id: 'pp', header: 'Push on the forecast', accessorKey: 'pp', meta: { numeric: true, title: 'Exact in the log-odds, scaled to probability points; positive raises the probability' },
      cell: (c2) => <span className={`whitespace-nowrap ${tone(c2.getValue() as number)}`}>{ppText(c2.getValue() as number)}</span> },
  ];
  return (
    <Panel title="What moved this forecast" sub={<>Served {d.served_model} model, rebuilt from the engine’s data{d.reproduces_served ? ' (matches the published forecast)' : ' — does not reproduce the published forecast; treat as indicative'}. Model held fixed; only the inputs move. Red raises the probability, green lowers it.</>}
      actions={<Segmented label="Compare with" value={lag} onChange={(v) => setLag(v)} options={lagOptions} />}>
      <p className="text-sm mb-1">{moveSentence(c, d.title)}</p>
      <p className="text-xs text-text-secondary mb-2">
        Now {pct(d.probability)}, 90% estimation band {pct(d.band_90[0])}–{pct(d.band_90[1])}.{' '}
        {c.requested_from !== c.from_inputs && <>The {c.requested_from} inputs are incomplete, so the comparison uses {c.from_inputs}. </>}
        {c.refit_effect_pp != null && <Hint text="The published forecast for the earlier month came from last month's fit. Today's model on the same inputs differs by this much: the effect of new data and refitting.">
          <span className="underline decoration-dotted cursor-help">Refit effect {ppText(c.refit_effect_pp)}</span></Hint>}
      </p>
      <EChart option={opt} height={300} ariaLabel="Waterfall of input contributions to the forecast change" />
      <DataGrid data={c.drivers} columns={cols} initialSort={[{ id: 'pp', desc: true }]} filterPlaceholder="Filter inputs…" />
      <p className="text-[10px] text-text-tertiary mt-2">{d.basis}</p>
    </Panel>
  );
}

/** All tasks (Overview): ranked by the size of the move. */
export function MovesSummaryPanel() {
  const [lag, setLag] = useState<(typeof LAGS)[number]>('1');
  const q = useMovesSummaryQ(lag);
  const rows = (Array.isArray(q.data?.tasks) ? q.data.tasks : []).filter((r) => !r.error);
  const cols: GridColumns<MovesRow> = [
    { id: 'task', header: 'Forecast', accessorFn: (r) => r.title ?? r.task, cell: (c) => <span className="text-text-primary">{c.getValue() as string}</span> },
    { id: 'p', header: 'Now', accessorKey: 'probability', meta: { numeric: true }, cell: (c) => pct(c.getValue()) },
    { id: 'band', header: '90% band', accessorFn: (r) => (r.band_90 ? `${pct(r.band_90[0])}–${pct(r.band_90[1])}` : '—'), meta: { title: 'Estimation uncertainty of the served model (delta method, overlap-robust)' },
      cell: (c) => <span className="whitespace-nowrap">{c.getValue() as string}</span> },
    { id: 'chg', header: 'Change', accessorKey: 'change_pp', meta: { numeric: true }, cell: (c) => <span className={`whitespace-nowrap ${tone(c.getValue() as number)}`}>{ppText(c.getValue() as number)}</span> },
    { id: 'driver', header: 'Main driver', accessorFn: (r) => r.top_driver?.label ?? '—',
      cell: (c) => { const td = c.row.original.top_driver; return td ? <span>{td.label} <span className={tone(td.pp)}>({ppText(td.pp)})</span></span> : '—'; } },
  ];
  return (
    <Panel title="What moved this month" sub="Each task's served forecast compared with an earlier month, ranked by the size of the move; the main driver is the input that pushed it most. Click a row for the full breakdown."
      actions={<Segmented label="Compare with" value={lag} onChange={(v) => setLag(v)} options={lagOptions} />}>
      {q.isError ? <p className="text-xs text-amber">{(q.error as Error).message}</p>
        : !q.data ? <p className="text-xs text-text-tertiary">Rebuilding the served models…</p>
          : <DataGrid data={rows} columns={cols} filterPlaceholder="Filter forecasts…" onRowClick={(r) => { setMlTask(r.task); setMlTab('explain'); }} />}
    </Panel>
  );
}
