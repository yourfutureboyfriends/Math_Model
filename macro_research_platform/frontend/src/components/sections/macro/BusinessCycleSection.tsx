/**
 * Global Business Cycle — the PMI-style view of every market the terminal covers, from free official data:
 * OECD composite leading indicator, business confidence (the national manufacturing survey, standing in for the
 * licensed PMIs) and consumer confidence. World breadth (share of economies with business confidence rising and
 * above 100), the OECD cycle phase per economy, and a sortable, filterable table with each reading's month and
 * freshness. Reads GET /api/v1/macro/business-cycle (api/business_cycle.py).
 */
import { useMemo, useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { Sparkline } from '@/components/ui/Sparkline';
import { useApiData } from '@/hooks/useApiData';
import { errorMessage } from '@/lib/errors';
import { fixedDp } from '@/lib/format';
import {
  type BusinessCycleResponse, type CycleRow, type DiffusionStat, type IndicatorKey, type IndicatorReading, PHASES,
  PHASE_HINT, PHASE_LABEL, PHASE_TONE, type Phase, type SortKey, filterRows, monthLabel, regionsOf, signed, sortRows,
  sparkPoints,
} from './BusinessCycleSection.lib';

const STATUS_TONE: Record<string, string> = { FRESH: '', LAGGING: 'text-amber', STALE: 'text-red' };

function Breadth({ label, stat, hint }: { label: string; stat: DiffusionStat; hint: string }) {
  const tone = stat.pct === null ? 'text-text-tertiary' : stat.pct >= 50 ? 'text-green' : 'text-red';
  return (
    <div className="flex-1 min-w-[8rem] p-2 border border-border bg-surface-1" title={hint}>
      <div className="text-2xs text-text-tertiary uppercase tracking-wider">{label}</div>
      <div className={`font-mono font-bold text-sm ${tone}`}>{stat.pct === null ? '—' : `${fixedDp(stat.pct, 0)}%`}</div>
      <div className="text-2xs text-text-tertiary">{stat.count} of {stat.n} economies</div>
    </div>
  );
}

function MiniSpark({ r }: { r: IndicatorReading | null }) {
  if (!r || r.history.length < 2) return null;
  const { points, ref } = sparkPoints(r.history.map((p) => p.value), 48, 14);
  const up = (r.change_3m ?? 0) >= 0;
  return (
    <svg width={48} height={14} className="inline-block align-middle ml-1" aria-hidden="true">
      {ref !== null && <line x1={0} x2={48} y1={ref} y2={ref} stroke="currentColor" strokeOpacity={0.25} strokeDasharray="2 2" />}
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth={1}
        className={up ? 'text-green' : 'text-red'} />
    </svg>
  );
}

function Cell({ r, spark }: { r: IndicatorReading | null; spark?: boolean }) {
  if (!r) return <td className="px-2 py-1 text-right text-text-tertiary">—</td>;
  const tone = r.value >= 100 ? 'text-green' : 'text-red';
  return (
    <td className="px-2 py-1 text-right font-mono whitespace-nowrap"
      title={`${monthLabel(r.period)} · 1m ${signed(r.change_1m)} · 3m ${signed(r.change_3m)} · ${r.status} (${r.months_behind} months behind)${r.source && r.source !== 'OECD' ? ` · ${r.source}` : ''}`}>
      <span className={tone}>{fixedDp(r.value, 1)}</span>
      {r.source && r.source !== 'OECD' && <span className="text-[9px] text-text-tertiary align-super" aria-label="national source">†</span>}
      <span className={`ml-1 text-2xs ${(r.change_1m ?? 0) >= 0 ? 'text-green' : 'text-red'}`}>{signed(r.change_1m, 1)}</span>
      {spark && <MiniSpark r={r} />}
      {r.status !== 'FRESH' && <span className={`ml-1 text-2xs ${STATUS_TONE[r.status]}`}>{monthLabel(r.period).slice(0, 3)}</span>}
    </td>
  );
}

const COLS: { key: SortKey; label: string; num?: boolean }[] = [
  { key: 'name', label: 'Economy' }, { key: 'region', label: 'Region' },
  { key: 'bci', label: 'Business conf.', num: true }, { key: 'cli', label: 'Leading ind.', num: true },
  { key: 'cci', label: 'Consumer conf.', num: true }, { key: 'phase', label: 'Phase' },
];

export function BusinessCycleSection() {
  const { data, loading, error, refetch } = useApiData<BusinessCycleResponse>('/api/v1/macro/business-cycle');
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'bci', desc: true });
  const [region, setRegion] = useState('all');
  const [phase, setPhase] = useState<Phase | 'all'>('all');
  const [selected, setSelected] = useState<string | null>(null);

  const rows = useMemo(() => (data?.economies ? sortRows(filterRows(data.economies, region, phase), sort.key, sort.desc) : []),
    [data, region, phase, sort]);
  const regions = useMemo(() => regionsOf(data?.economies ?? []), [data]);
  const focus: CycleRow | undefined = data?.economies.find((r) => r.code === selected) ?? data?.aggregates.find((r) => r.code === selected);

  const header = (
    <div className="section-header mb-3">
      <div className="section-header-left">
        <span className="section-tag"><Activity className="w-3 h-3" /></span>
        <h2 className="section-title">Global Business Cycle</h2>
        {data && <DataLineagePopover lineage={{ source: data.source, fetched_at: data.checked, formula: data.phase_rule, notes: `${data.note} ${data.freshness_rule}` }} />}
      </div>
      <button type="button" onClick={refetch} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
        <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
      </button>
    </div>
  );

  if (!data) {
    return (
      <div>
        {header}
        {loading && !error && <div className="p-3 text-2xs text-text-tertiary">Loading OECD leading indicators and surveys…</div>}
        {error && <div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {errorMessage(error)}</div>}
      </div>
    );
  }
  if (!data.available) {
    return <div>{header}<div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {data.reason ?? 'no data'}</div></div>;
  }

  const sortBy = (key: SortKey) => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== 'name' && key !== 'region' }));
  const d = data.diffusion;
  const ind = (k: IndicatorKey) => data.indicators.find((i) => i.key === k);

  return (
    <div>
      {header}
      <p className="text-2xs text-text-tertiary mb-2">
        Latest month {monthLabel(data.as_of)} · {data.coverage.covered} of {data.coverage.universe} markets on the OECD scale
        {data.coverage.national_only ? ` (+${data.coverage.national_only} with national indicators below)` : ''}; † = national leading index on the same 100 = trend basis. {data.note}
      </p>

      <div className="flex flex-wrap gap-2 mb-3" aria-label="World breadth">
        <Breadth label="Business conf. rising" stat={d.bci_rising_1m} hint="Share of economies whose business confidence rose on the month — the global-PMI breadth reading." />
        <Breadth label="Business conf. > 100" stat={d.bci_above_100} hint="Share above their long-run average (a PMI above 50)." />
        <Breadth label="Leading ind. > 100" stat={d.cli_above_100} hint="Share of OECD leading indicators above trend." />
        <Breadth label="Consumer conf. > 100" stat={d.cci_above_100} hint="Share of household surveys above their long-run average." />
      </div>

      <div className="flex flex-wrap gap-1 mb-2 text-2xs" role="group" aria-label="Filter by cycle phase">
        <button type="button" onClick={() => setPhase('all')}
          className={`px-2 py-0.5 border ${phase === 'all' ? 'border-bloomberg text-bloomberg' : 'border-border-subtle text-text-tertiary'}`}>
          All phases
        </button>
        {PHASES.map((p) => (
          <button key={p} type="button" onClick={() => setPhase(p)} title={PHASE_HINT[p]} aria-pressed={phase === p}
            className={`px-2 py-0.5 border ${phase === p ? 'border-bloomberg' : 'border-border-subtle'} ${PHASE_TONE[p]}`}>
            {PHASE_LABEL[p]} {data.phases[p] ?? 0}
          </button>
        ))}
        <label className="ml-auto flex items-center gap-1 text-text-tertiary">
          Region
          <select value={region} onChange={(e) => setRegion(e.target.value)} className="bg-surface-1 border border-border-subtle px-1 py-0.5">
            <option value="all">All</option>
            {regions.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
      </div>

      {data.aggregates.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-2 text-2xs">
          {data.aggregates.map((a) => (
            <button key={a.code} type="button" onClick={() => setSelected(a.code)}
              className={`px-2 py-1 border ${selected === a.code ? 'border-bloomberg' : 'border-border-subtle'} bg-surface-1`}>
              <span className="text-text-secondary">{a.name}</span>{' '}
              <span className="font-mono">{a.bci ? fixedDp(a.bci.value, 1) : '—'}</span>{' '}
              <span className={`font-mono ${(a.bci?.change_1m ?? 0) >= 0 ? 'text-green' : 'text-red'}`}>{signed(a.bci?.change_1m ?? null, 1)}</span>
            </button>
          ))}
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-xs" aria-label="Business cycle by economy">
          <thead>
            <tr className="text-2xs text-text-tertiary uppercase tracking-wider border-b border-border">
              {COLS.map((c) => (
                <th key={c.key} scope="col" className={`px-2 py-1 ${c.num ? 'text-right' : 'text-left'}`}
                  aria-sort={sort.key === c.key ? (sort.desc ? 'descending' : 'ascending') : 'none'}>
                  <button type="button" onClick={() => sortBy(c.key)} className="uppercase tracking-wider hover:text-bloomberg">
                    {c.label}{sort.key === c.key ? (sort.desc ? ' ▼' : ' ▲') : ''}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.code} onClick={() => setSelected(r.code)}
                className={`border-b border-border-subtle cursor-pointer hover:bg-surface-2 ${selected === r.code ? 'bg-surface-2' : ''}`}>
                <td className="px-2 py-1 whitespace-nowrap"><span className="font-mono text-text-tertiary mr-1">{r.code}</span>{r.name}</td>
                <td className="px-2 py-1 text-text-tertiary">{r.region ?? '—'}</td>
                <Cell r={r.bci} spark />
                <Cell r={r.cli} />
                <Cell r={r.cci} />
                <td className={`px-2 py-1 whitespace-nowrap ${r.phase ? PHASE_TONE[r.phase] : 'text-text-tertiary'}`}
                  title={r.phase ? `${PHASE_HINT[r.phase]} (${r.phase_basis})` : 'No usable leading indicator or survey'}>
                  {r.phase ? PHASE_LABEL[r.phase] : '—'}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={COLS.length} className="px-2 py-2 text-text-tertiary">No economy matches the filters.</td></tr>}
          </tbody>
        </table>
      </div>

      {(data.national?.length ?? 0) > 0 && (
        <div className="mt-3">
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">National indicators (own units — not in the world breadth)</div>
          <table className="w-full text-xs" aria-label="National business-cycle indicators">
            <tbody>
              {data.national!.flatMap((n) => n.indicators.map((i, k) => (
                <tr key={`${n.code}-${i.label}`} className="border-b border-border-subtle">
                  <td className="px-2 py-1 whitespace-nowrap">{k === 0 && <><span className="font-mono text-text-tertiary mr-1">{n.code}</span>{n.name}</>}</td>
                  <td className="px-2 py-1 text-text-secondary" title={i.source}>{i.label} <span className="text-2xs text-text-tertiary">· {i.unit}</span></td>
                  <td className="px-2 py-1 text-right font-mono whitespace-nowrap">{fixedDp(i.value, 1)}
                    <span className={`ml-1 text-2xs ${(i.change ?? 0) >= 0 ? 'text-green' : 'text-red'}`} title={i.change_label}>{signed(i.change, 1)}</span></td>
                  <td className={`px-2 py-1 text-2xs whitespace-nowrap ${STATUS_TONE[i.status]}`} title={`${i.months_behind} months behind`}>
                    {i.period.includes('-Q') ? i.period : monthLabel(i.period)}{i.status !== 'FRESH' ? ` · ${i.status.toLowerCase()}` : ''}</td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
      )}

      {focus && (
        <div className="mt-3 p-2 border border-border bg-surface-1" aria-label={`${focus.name} detail`}>
          <div className="flex items-center justify-between text-2xs mb-1">
            <span className="text-text-secondary font-semibold">{focus.name} — last 24 months (100 = long-run average)</span>
            <button type="button" onClick={() => setSelected(null)} className="text-text-tertiary hover:text-bloomberg">Close</button>
          </div>
          <div className="grid gap-2 sm:grid-cols-3">
            {(['bci', 'cli', 'cci'] as IndicatorKey[]).map((k) => {
              const r = focus[k];
              return (
                <div key={k}>
                  <div className="text-2xs text-text-tertiary">{ind(k)?.label ?? k} · {r ? `${fixedDp(r.value, 1)} (${monthLabel(r.period)}, ${r.status.toLowerCase()})` : 'not published'}</div>
                  {r && r.history.length > 1 && (
                    <Sparkline data={r.history.map((p) => p.value)} labels={r.history.map((p) => monthLabel(p.period))}
                      direction={(r.change_3m ?? 0) >= 0 ? 'up' : 'down'} height={44} format={(v) => fixedDp(v, 2)} />
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <p className="mt-2 text-2xs text-text-tertiary">
        {data.phase_rule} {data.freshness_rule}{' '}
        {data.coverage.uncovered.length > 0 && <>No free machine-readable survey found: {data.coverage.uncovered.map((u) => u.name).join(', ')}.</>}
        {(data.unavailable_indicators?.length ?? 0) > 0 && <> Could not load: {data.unavailable_indicators!.join(', ')}.</>}
      </p>
    </div>
  );
}
