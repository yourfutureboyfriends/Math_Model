// The evidence behind the regime call: which 0–1 scores moved over the last month (thresholds crossed), and how often
// each confirmed call's growth side matched the S&P 500's next 63 trading days over the replay window.
import { cn } from '@/lib/utils';
import { pct } from '@/lib/format';
import type { RegimeCallRecord, RegimeDrivers } from '@/types/dashboard';

export function RegimeEvidence({ drivers, record, current }: { drivers?: RegimeDrivers | null; record?: RegimeCallRecord | null; current: string }) {
  if (!drivers && !record) return null;
  const rows = Object.entries(record?.by_regime ?? {}).sort((a, b) => b[1].days_scored - a[1].days_scored);
  return (
    <div className="border border-border bg-surface-1 p-3 space-y-2 text-2xs">
      {drivers && (
        <div>
          <div className="text-text-tertiary mb-1">What moved since {drivers.since} ({drivers.days} trading days)</div>
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {drivers.inputs.map((d) => (
              <span key={d.input} className="font-mono">
                <span className="font-sans text-text-secondary capitalize">{d.input}</span>{' '}
                {d.change == null ? 'unavailable' : `${d.then} → ${d.now} (${d.change > 0 ? '+' : ''}${d.change})`}
                {d.crossed.length > 0 && <span className="text-amber"> crossed {d.crossed.join(', ')}</span>}
              </span>))}
          </div>
        </div>)}
      {record && rows.length > 0 && (
        <div className="overflow-x-auto">
          <div className="text-text-tertiary mb-1" title={record.rule}>
            Call record {record.window ? `${record.window[0]} → ${record.window[1]}` : ''}: growth side vs the S&P 500 {record.horizon_days} trading days later
          </div>
          <table className="w-full">
            <thead><tr className="text-left text-text-tertiary"><th className="font-normal">Call</th><th className="font-normal">Side</th>
              <th className="font-normal text-right">Hit rate</th><th className="font-normal text-right">Mean fwd return</th>
              <th className="font-normal text-right">Days / episodes</th></tr></thead>
            <tbody>{rows.map(([lab, r]) => (
              <tr key={lab} className={cn('border-t border-border-subtle', lab.toLowerCase() === current.toLowerCase() && 'text-text-primary font-semibold')}>
                <td className="capitalize">{lab}</td><td>{r.side}</td>
                <td className={cn('text-right font-mono', r.hit_rate < 0.5 && 'text-red')}>{pct(r.hit_rate)}</td>
                <td className="text-right font-mono">{pct(r.mean_forward_return)}</td>
                <td className="text-right font-mono">{r.days_scored} / {r.episodes}</td>
              </tr>))}
            </tbody>
          </table>
          <div className="text-text-tertiary mt-1">Consecutive days share most of their forward window, so episodes, not days, are the independent evidence.</div>
        </div>)}
    </div>
  );
}
