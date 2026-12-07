/**
 * One panel for every global dataset (api/global_data.py): a sortable table with each row's latest period, freshness
 * and a sparkline, the dataset's summary figures, source and notes. Used by the Global Liquidity, Supply Chain &
 * Uncertainty, Job Postings, Currency Valuation, House Prices and Commodity Prices panels.
 */
import { useMemo, useState } from 'react';
import { Database, RefreshCw } from 'lucide-react';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { useApiData } from '@/hooks/useApiData';
import { errorMessage } from '@/lib/errors';
import { type Dataset, type DatasetRow, cellText, isChange, periodText, sortRows, spark } from './GlobalDatasetSection.lib';

const STATUS_TONE: Record<string, string> = { FRESH: 'text-text-tertiary', LAGGING: 'text-amber', STALE: 'text-red', UNKNOWN: 'text-text-tertiary' };

function Spark({ r }: { r: DatasetRow }) {
  const vals = r.history.map((h) => h.value);
  const points = spark(vals, 96, 20);
  if (!points) return null;
  const up = vals[vals.length - 1] >= vals[0];
  return (
    <svg width={96} height={20} aria-hidden="true" className="block">
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth={1} className={up ? 'text-green' : 'text-red'} />
    </svg>
  );
}

export function GlobalDatasetSection({ datasetId }: { datasetId: string }) {
  const { data, loading, error, refetch } = useApiData<Dataset>(`/api/v1/macro/dataset/${datasetId}`);
  const [sort, setSort] = useState<{ key: string | null; desc: boolean }>({ key: null, desc: true });
  const rows = useMemo(() => sortRows(data?.rows ?? [], sort.key, sort.desc), [data, sort]);

  const header = (
    <div className="section-header mb-3">
      <div className="section-header-left">
        <span className="section-tag"><Database className="w-3 h-3" /></span>
        <h2 className="section-title">{data?.title ?? 'Loading…'}</h2>
        {data?.available && <DataLineagePopover lineage={{ source: data.source, fetched_at: data.as_of, notes: data.notes.join(' ') }} />}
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
        {loading && !error && <div className="p-3 text-2xs text-text-tertiary">Loading…</div>}
        {error && <div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {errorMessage(error)}</div>}
      </div>
    );
  }
  if (!data.available) {
    return <div>{header}<div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {data.reason ?? 'no data from the source'}</div></div>;
  }
  const sortBy = (key: string) => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== 'name' }));
  const arrow = (key: string) => (sort.key === key ? (sort.desc ? ' ▼' : ' ▲') : '');
  const errs = Object.entries(data.errors ?? {});

  return (
    <div>
      {header}
      <p className="text-2xs text-text-tertiary mb-2">{data.description}</p>
      {data.summary.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-2">
          {data.summary.map((s) => (
            <div key={s.label} className="px-2 py-1 border border-border bg-surface-1">
              <div className="text-2xs text-text-tertiary">{s.label}</div>
              <div className={`font-mono text-sm font-bold ${s.unit === '%' && s.value !== null ? (s.value >= 0 ? 'text-green' : 'text-red') : ''}`}>
                {s.unit === '%' && s.value !== null && s.value > 0 ? '+' : ''}{cellText(s.value, s.unit ?? '')}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-xs" aria-label={data.title}>
          <thead>
            <tr className="text-2xs text-text-tertiary uppercase tracking-wider border-b border-border">
              <th scope="col" className="px-2 py-1 text-left">
                <button type="button" onClick={() => sortBy('name')} className="uppercase tracking-wider hover:text-bloomberg">Name{arrow('name')}</button>
              </th>
              {data.columns.map((c) => (
                <th key={c.key} scope="col" className="px-2 py-1 text-right" title={c.unit}
                  aria-sort={sort.key === c.key ? (sort.desc ? 'descending' : 'ascending') : 'none'}>
                  <button type="button" onClick={() => sortBy(c.key)} className="uppercase tracking-wider hover:text-bloomberg">{c.label}{arrow(c.key)}</button>
                </th>
              ))}
              <th scope="col" className="px-2 py-1 text-right">Period</th>
              <th scope="col" className="px-2 py-1 text-left">Trend</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.code} className="border-b border-border-subtle">
                <td className="px-2 py-1 whitespace-nowrap text-text-primary">{r.name}</td>
                {data.columns.map((c) => {
                  const v = r.cells[c.key];
                  const tone = isChange(c.key) && typeof v === 'number' ? (v >= 0 ? 'text-green' : 'text-red') : '';
                  const unit = c.key === 'price' && typeof r.cells.unit === 'string' ? r.cells.unit
                    : c.key === 'local' && typeof r.cells.ccy === 'string' ? r.cells.ccy : '';
                  return (
                    <td key={c.key} className={`px-2 py-1 text-right font-mono whitespace-nowrap ${tone}`}>
                      {isChange(c.key) && typeof v === 'number' && v > 0 ? '+' : ''}{cellText(v, c.unit)}
                      {unit && <span className="ml-1 text-2xs text-text-tertiary">{unit}</span>}
                    </td>
                  );
                })}
                <td className={`px-2 py-1 text-right text-2xs whitespace-nowrap ${STATUS_TONE[r.status]}`} title={r.status.toLowerCase()}>
                  {periodText(r.period)}{r.status !== 'FRESH' ? ` · ${r.status.toLowerCase()}` : ''}
                </td>
                <td className="px-2 py-1"><Spark r={r} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-2xs text-text-tertiary">
        Source: {data.source}. {data.notes.join(' ')}
        {errs.length > 0 && <span className="text-amber"> Not loaded: {errs.map(([k, v]) => `${k} (${v})`).join('; ')}.</span>}
      </p>
    </div>
  );
}
