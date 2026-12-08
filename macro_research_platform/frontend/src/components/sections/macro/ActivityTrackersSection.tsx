/**
 * Weekly activity trackers — the free high-frequency nowcasts central banks publish: US Weekly Economic Index,
 * Bundesbank Weekly Activity Index, Czech National Bank Rushin index. Each on its own scale (stated); read direction
 * and change. Reads GET /api/v1/macro/activity-trackers (api/activity_trackers.py).
 */
import { Gauge, RefreshCw } from 'lucide-react';
import { DataLineagePopover } from '@/components/ui/DataLineagePopover';
import { useApiData } from '@/hooks/useApiData';
import { errorMessage } from '@/lib/errors';
import { fixedDp } from '@/lib/format';
import { type Tracker, type TrackersResponse, signedChange, zeroSpark } from './ActivityTrackersSection.lib';

const STATUS_TONE: Record<string, string> = { FRESH: 'text-green', LAGGING: 'text-amber', STALE: 'text-red' };

function Spark({ t }: { t: Tracker }) {
  const vals = (t.history ?? []).map((h) => h.value);
  const { points, zero } = zeroSpark(vals, 120, 24);
  if (!points) return null;
  const up = (t.change_13w ?? 0) >= 0;
  return (
    <svg width={120} height={24} aria-hidden="true" className="block">
      {zero !== null && <line x1={0} x2={120} y1={zero} y2={zero} stroke="currentColor" strokeOpacity={0.25} strokeDasharray="2 2" />}
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth={1} className={up ? 'text-green' : 'text-red'} />
    </svg>
  );
}

export function ActivityTrackersSection() {
  const { data, loading, error, refetch } = useApiData<TrackersResponse>('/api/v1/macro/activity-trackers');
  const header = (
    <div className="section-header mb-3">
      <div className="section-header-left">
        <span className="section-tag"><Gauge className="w-3 h-3" /></span>
        <h2 className="section-title">Weekly Activity Trackers</h2>
        {data && <DataLineagePopover lineage={{ source: data.trackers.map((t) => t.source).join('; '), fetched_at: data.checked, notes: `${data.note} ${data.freshness_rule}` }} />}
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
        {loading && !error && <div className="p-3 text-2xs text-text-tertiary">Loading weekly trackers…</div>}
        {error && <div className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {errorMessage(error)}</div>}
      </div>
    );
  }
  return (
    <div>
      {header}
      <div className="overflow-x-auto">
        <table className="w-full text-xs" aria-label="Weekly activity trackers">
          <thead>
            <tr className="text-2xs text-text-tertiary uppercase tracking-wider border-b border-border">
              <th scope="col" className="px-2 py-1 text-left">Economy · tracker</th>
              <th scope="col" className="px-2 py-1 text-right">Latest</th>
              <th scope="col" className="px-2 py-1 text-right">4 wk Δ</th>
              <th scope="col" className="px-2 py-1 text-right">13 wk Δ</th>
              <th scope="col" className="px-2 py-1 text-left">Last year</th>
            </tr>
          </thead>
          <tbody>
            {data.trackers.map((t) => (
              <tr key={t.code} className="border-b border-border-subtle align-top">
                <td className="px-2 py-1" title={t.definition}>
                  <div className="text-text-primary"><span className="font-mono text-text-tertiary mr-1">{t.code}</span>{t.name}</div>
                  <div className="text-2xs text-text-tertiary">{t.tracker} · {t.unit}</div>
                </td>
                {t.available ? <>
                  <td className="px-2 py-1 text-right font-mono whitespace-nowrap">
                    <div>{fixedDp(t.value, 2)}</div>
                    <div className={`text-2xs ${STATUS_TONE[t.status ?? ''] ?? ''}`} title={data.freshness_rule}>week of {t.week}</div>
                  </td>
                  <td className={`px-2 py-1 text-right font-mono ${(t.change_4w ?? 0) >= 0 ? 'text-green' : 'text-red'}`}>{signedChange(t.change_4w)}</td>
                  <td className={`px-2 py-1 text-right font-mono ${(t.change_13w ?? 0) >= 0 ? 'text-green' : 'text-red'}`}>{signedChange(t.change_13w)}</td>
                  <td className="px-2 py-1"><Spark t={t} /></td>
                </> : <td colSpan={4} className="px-2 py-1 text-2xs text-amber">Unavailable — {t.reason}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-2xs text-text-tertiary">{data.note} Not included: {data.not_included}</p>
    </div>
  );
}
