// Risk-limit history: status transitions (OK / WARN / BREACH / N/A) with value, thresholds and NAV at the time, and a
// one-time acknowledgement by a risk user. From /api/v1/risk/limits/history (api/limit_monitor.py).
import { useCallback, useEffect, useState } from 'react';
import { apiCall } from '@/lib/http';
import { useAuth } from '@/context/AuthContext.lib';
import type { LimitEvent } from '@/types/fund';

const TONE: Record<string, string> = { OK: 'text-green', WARN: 'text-amber', BREACH: 'text-red', 'N/A': 'text-text-tertiary' };

export function LimitHistory({ refreshKey }: { refreshKey?: unknown }) {
  const { user } = useAuth();
  const [rows, setRows] = useState<LimitEvent[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    setErr(null);
    try { setRows((await apiCall<{ events: LimitEvent[] }>('/api/v1/risk/limits/history?limit=50')).events); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }, []);
  useEffect(() => { void load(); }, [load, refreshKey]);
  const ack = async (id: number) => {
    try { await apiCall(`/api/v1/risk/limits/events/${id}/ack`, 'POST', { note: null }); void load(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <div className="p-3 bg-surface-1 border border-border">
      <div className="text-2xs text-text-tertiary mb-2">Limit history (status changes, newest first)</div>
      {err && <div role="alert" className="text-2xs text-red">History unavailable: {err} <button onClick={load} className="underline">retry</button></div>}
      {!rows && !err && <div className="text-2xs text-text-tertiary">Loading…</div>}
      {rows && rows.length === 0 && <div className="text-2xs text-text-tertiary">No limit has changed status since monitoring began.</div>}
      {rows && rows.length > 0 && (
        <div className="overflow-x-auto"><table className="w-full text-2xs">
          <thead><tr className="text-left text-text-tertiary"><th>When (UTC)</th><th>Limit</th><th>Change</th><th className="text-right">Value</th><th className="text-right">Soft / hard</th><th>Acknowledged</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.id} className="border-t border-border-subtle">
              <td className="font-mono">{r.at.slice(0, 16).replace('T', ' ')}</td>
              <td>{r.label ?? r.metric}</td>
              <td><span className={TONE[r.from_status ?? ''] ?? 'text-text-tertiary'}>{r.from_status ?? 'new'}</span> → <span className={TONE[r.to_status]}>{r.to_status}</span></td>
              <td className="text-right font-mono">{r.value ?? '—'}</td>
              <td className="text-right font-mono text-text-tertiary">{r.soft ?? '—'} / {r.hard ?? '—'}</td>
              <td>{r.ack_by ? `${r.ack_by} ${r.ack_at?.slice(0, 16).replace('T', ' ') ?? ''}`
                : r.to_status === 'OK' ? '—'
                : user?.role === 'risk' ? <button onClick={() => ack(r.id)} className="underline text-bloomberg">acknowledge</button>
                : <span className="text-amber">open</span>}</td>
            </tr>))}
          </tbody></table></div>)}
    </div>
  );
}
