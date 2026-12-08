// The dashboard's data-health line: connection, request and economic-data freshness shown separately, and a clear
// banner whenever retained or server-stale data is on screen.
import { useMacroStore } from '@/store/macroStore';
import { fmtTime } from './shared.lib';

const CONN = { connecting: '◐ connecting', connected: '● prices streaming', disconnected: '○ price stream off', unavailable: '○ price stream unavailable (REST only)' };

export function MacroDataBanner() {
  const h = useMacroStore((s) => s.health);
  const hasData = useMacroStore((s) => s.fullDashboard !== null);
  const fetchDashboard = useMacroStore((s) => s.fetchDashboard);
  if (!h || !hasData) return null;
  const failed = h.request === 'failed' || h.request === 'timeout';
  const serverStale = h.request === 'ok' && h.freshness === 'stale';
  const mixed = h.request === 'ok' && h.retainedFields.length > 0;
  const tone = failed || serverStale ? 'border-amber/40 text-amber bg-amber/5' : 'border-border text-text-tertiary';
  return (
    <div className={`mb-3 px-3 py-1.5 text-2xs font-mono border ${tone} flex flex-wrap items-center gap-x-3 gap-y-1`}
         role={failed || serverStale ? 'alert' : 'status'} data-testid="macro-data-banner">
      {failed && <span>⟲ {h.request === 'timeout' ? 'Refresh timed out (request cancelled)' : 'Refresh failed'} — showing retained data
        built {fmtTime(h.serverBuiltAt)}, last successful refresh {fmtTime(h.lastSuccessfulRefresh)}. {h.lastError}</span>}
      {serverStale && <span>▲ The server served a stale build ({h.serverWarning || 'its live refresh is failing'}). Built {fmtTime(h.serverBuiltAt)}.</span>}
      {!failed && !serverStale && <span>● Request ok · built {fmtTime(h.serverBuiltAt)} · received {fmtTime(h.lastSuccessfulRefresh)}</span>}
      {mixed && <span title={h.retainedFields.join(', ')}>⟲ {h.retainedFields.length} field(s) missing from this response kept from an earlier one, with their original time</span>}
      <span className="text-text-tertiary">{CONN[h.connection]}</span>
      <span className="text-text-tertiary">Economic-series freshness: see Data gaps in At a Glance (graded per release calendar)</span>
      {(failed || serverStale) && <button type="button" onClick={() => fetchDashboard()} className="ml-auto underline hover:text-text-primary">Retry</button>}
    </div>
  );
}
