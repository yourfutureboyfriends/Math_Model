/** Global volatility-regime shadow forecast for 13 equity markets (api/ml/global_vol.py). */
import { fixedDp, pct } from '@/lib/format';
import { EChart } from '@/components/ml/ui/EChart';
import { axisStyle, chartTheme } from '@/components/ml/ui/chartHelpers';
import { DataGrid, type GridColumns } from '@/components/ml/ui/DataGrid';
import { Hint, Panel, Stat } from '@/components/ml/ui/Controls';
import { type GvRow, gvRows, riskLevel, useGlobalVolQ } from './globalVolLib';

const p3 = (v: number | null | undefined) => (v == null ? '—' : v < 0.001 ? '<0.001' : fixedDp(v, 3));
const signed = (v: number | null | undefined) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${fixedDp(v, 3)}`);

export function GlobalVolatility() {
  const q = useGlobalVolQ();
  const d = q.data;
  if (q.isError) return <Panel title="Global volatility"><p className="text-xs text-amber">{(q.error as Error).message}</p></Panel>;
  if (!d?.markets) return <Panel title="Global volatility"><p className="text-xs text-text-tertiary">Loading…</p></Panel>;
  const rows = gvRows(d);
  const bt = d.backtest;
  const month = d.latest_issue?.month ?? d.preview?.month;
  const issuedThisMonth = !!d.latest_issue && d.latest_issue.month === d.preview?.month;
  const t = chartTheme();
  const withF = rows.filter((r) => r.current);
  const bars = withF.length > 0 && {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: number) => (v == null ? '—' : pct(v)) },
    legend: { top: 0, left: 0 },
    grid: { left: 44, right: 12, top: 28, bottom: 56 },
    xAxis: { type: 'category', data: withF.map((r) => r.market), ...axisStyle(t), axisLabel: { ...axisStyle(t).axisLabel, rotate: 35 } },
    yAxis: { type: 'value', min: 0, max: 1, ...axisStyle(t), axisLabel: { ...axisStyle(t).axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [
      { name: 'Probability of a turbulent quarter', type: 'bar', barMaxWidth: 22, data: withF.map((r) => r.current!.probability), itemStyle: { color: t.series[0], borderRadius: [3, 3, 0, 0] } },
      { name: 'Persistence benchmark', type: 'scatter', symbol: 'diamond', symbolSize: 9, data: withF.map((r) => r.current!.persistence ?? null), itemStyle: { color: t.series[1] } },
      { name: 'Base rate', type: 'scatter', symbol: 'rect', symbolSize: [16, 3], data: withF.map((r) => r.current!.base_rate), itemStyle: { color: t.mutedText } },
    ],
  };
  const cols: GridColumns<GvRow> = [
    { id: 'market', header: 'Market', accessorKey: 'market', cell: (c) => <Hint text={c.row.original.index}><span>{c.getValue() as string}</span></Hint> },
    { id: 'p', header: month ? `${month}${issuedThisMonth ? '' : ' (preview)'}` : 'Probability', accessorFn: (r) => r.current?.probability ?? null, meta: { numeric: true }, cell: (c) => pct(c.getValue()) },
    { id: 'level', header: 'Reading', accessorFn: (r) => riskLevel(r.current) },
    { id: 'base', header: 'Base rate', accessorFn: (r) => r.current?.base_rate ?? null, meta: { numeric: true }, cell: (c) => pct(c.getValue()) },
    { id: 'pers', header: 'Persistence', accessorFn: (r) => r.current?.persistence ?? null, meta: { numeric: true, title: 'One-input benchmark: current 3-month volatility relative to its norm' }, cell: (c) => pct(c.getValue()) },
    { id: 'skill', header: 'Walk-forward skill', accessorFn: (r) => r.rec?.skill ?? null, meta: { numeric: true, title: 'Brier skill against the expanding base rate, yearly refits on known outcomes' }, cell: (c) => signed(c.getValue() as number) },
    { id: 'recent', header: 'Since 2013', accessorFn: (r) => r.rec?.skill_since_2013 ?? null, meta: { numeric: true }, cell: (c) => signed(c.getValue() as number) },
    { id: 'pskill', header: 'Persistence skill', accessorFn: (r) => r.rec?.persistence_skill ?? null, meta: { numeric: true }, cell: (c) => signed(c.getValue() as number) },
    { id: 'dmp', header: 'DM p vs persistence', accessorFn: (r) => r.rec?.dm_p_vs_persistence ?? null, meta: { numeric: true, title: 'One-sided Diebold–Mariano: chance the model is not better than the persistence benchmark' }, cell: (c) => p3(c.getValue() as number) },
    { id: 'auc', header: 'AUC', accessorFn: (r) => r.rec?.auc ?? null, meta: { numeric: true } },
    { id: 'value', header: 'Peak value', accessorFn: (r) => r.rec?.value_peak ?? null, meta: { numeric: true, title: 'Relative economic value at the best cost/loss ratio' }, cell: (c) => pct(c.getValue()) },
    { id: 'since', header: 'From', accessorFn: (r) => r.rec?.period?.[0] ?? '—' },
    { id: 'live', header: 'Live scored', accessorFn: (r) => r.prospective?.scored ?? 0, meta: { numeric: true } },
  ];
  const rv = d.review;
  return (
    <div className="space-y-2.5">
      <Panel title="Global volatility — will the next quarter be turbulent?"
        sub={<>{d.question} One pooled model across 13 markets; issued once a month on days 1–7 and scored when the 63-day window ends. {d.shadow}</>}>
        <div className="flex flex-wrap gap-2 mb-2">
          <Stat label="Walk-forward skill (mean)" value={signed(bt?.mean_skill)} tone={(bt?.mean_skill ?? 0) > 0 ? 'good' : undefined} hint={`Positive in ${bt?.positive_markets ?? '—'} of 13 markets`} />
          <Stat label="Since 2013" value={signed(bt?.mean_skill_since_2013)} />
          <Stat label="Persistence benchmark" value={signed(bt?.mean_persistence_skill)} tone="warn"
            hint={`The model beats the one-input persistence benchmark significantly in ${bt?.beats_persistence ?? '—'} of 13 markets — most of the skill is volatility clustering itself.`} />
          <Stat label="Issued months" value={String(d.issues)} hint={`Next issue window opens ${d.next_issue_window}`} />
          <Stat label="Review" value={rv.state} hint={`${rv.reason}. ${rv.policy.rule}`} />
        </div>
        {!issuedThisMonth && d.preview && <p className="text-xs text-text-secondary mb-2">{d.preview.note} Next issue window opens {d.next_issue_window}.</p>}
        {!bt && <p className="text-xs text-text-tertiary mb-2">{d.computing ? 'Computing the walk-forward record across 13 markets (about half a minute)…' : 'No walk-forward record cached yet.'}</p>}
        {bars && <EChart option={bars} height={260} ariaLabel="Probability of a turbulent quarter by market" />}
      </Panel>
      <Panel title="By market" sub="This month's reading beside each market's walk-forward record (yearly refits since 1998 on outcomes known at each refit). Live scores accrue from the first issued month.">
        <DataGrid data={rows} columns={cols} initialSort={[{ id: 'p', desc: true }]} filterPlaceholder="Filter markets…" />
      </Panel>
      <Panel title="Pre-registered review policy" sub={rv.policy.id}>
        <p className="text-xs">{rv.policy.rule}</p>
        <p className="text-xs text-text-secondary mt-1">Status: <b>{rv.state}</b> — {rv.reason}. {rv.scored_forecasts} market-months scored so far
          {rv.prospective_skill != null && <>; prospective skill {signed(rv.prospective_skill)}</>}
          {rv.gain_vs_persistence != null && <>; Brier gain over persistence {signed(rv.gain_vs_persistence)}</>}.</p>
      </Panel>
    </div>
  );
}
