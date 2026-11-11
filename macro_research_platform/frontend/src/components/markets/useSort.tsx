// Client-side table sorting with a clickable, accessible header cell.
import { useMemo, useState } from 'react';
import { cn } from '@/lib/utils';

export function useSort<T extends object>(rows: T[] | undefined, initial?: { key: string; dir: 1 | -1; }) {
  const [s, setS] = useState<{ key: string; dir: 1 | -1; } | null>(initial ?? null);
  const sorted = useMemo(() => {
    const r = [...(rows ?? [])];
    if (!s) return r;
    const val = (x: T) => {
      // a dotted key walks into nested objects; sortable leaves are numbers or strings
      const v = s.key.split('.').reduce<unknown>((o, k) => (o == null ? o : (o as Record<string, unknown>)[k]), x) as number | string | null | undefined;
      return typeof v === 'number' && !Number.isFinite(v) ? null : typeof v === 'string' ? v.toLowerCase() : v;
    };
    return r.sort((a, b) => {
      const va = val(a), vb = val(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1; // blanks always last
      if (vb == null) return -1;
      return (va < vb ? -1 : va > vb ? 1 : 0) * s.dir;
    });
  }, [rows, s]);
  const toggleSort = (key: string, numeric: boolean) => setS(p => p?.key === key ? { key, dir: (p.dir * -1) as 1 | -1 } : { key, dir: numeric ? -1 : 1 });
  const th = (key: string, label: React.ReactNode, className = '', numeric = true) => (
    <th className={cn('font-normal cursor-pointer select-none hover:text-text-primary whitespace-nowrap', className)} aria-sort={s?.key === key ? (s.dir > 0 ? 'ascending' : 'descending') : undefined}
      tabIndex={0} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleSort(key, numeric); } } } onClick={() => toggleSort(key, numeric)} title="Sort · Enter or Space">
      {label}{s?.key === key ? <span className="text-bloomberg ml-0.5">{s.dir > 0 ? '▲' : '▼'}</span> : null}</th>
  );
  return { rows: sorted, th, sort: s };
}
/** Instrument type from a Yahoo symbol, for lists that only carry symbols (FX needs 4–5 decimals). */
