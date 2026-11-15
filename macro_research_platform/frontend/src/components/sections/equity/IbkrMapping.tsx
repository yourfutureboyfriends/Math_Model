/**
 * Contract mapping for older ticker-only positions (IBKR, read-only link). Shows each unmapped position with the
 * account's contracts it could be — proposed, ambiguous, conflicting or none — and records only the selections the user
 * makes explicitly. The server re-validates every selection against a fresh snapshot; one bad selection refuses the set
 * and nothing changes. Quantities and costs are never modified, only contract identity.
 * Backend: GET /api/v1/broker/ibkr/mapping, POST /api/v1/broker/ibkr/mapping/apply.
 */
import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';

interface Candidate { conid: string; broker_symbol: string | null; exchange: string | null; currency: string | null; asset_class: string | null; quantity?: number }
interface MapRow { position_id: number; symbol: string; book: string | null; quantity: number; platform_currency: string | null; platform_unit: string | null;
  status: 'proposed' | 'ambiguous' | 'conflict' | 'no_candidate'; problem?: string; candidates: Candidate[] }
interface MappingView { account_id: string | null; source: string; rows: MapRow[]; unresolved: number }

const TONE: Record<MapRow['status'], string> = { proposed: 'text-green', ambiguous: 'text-amber', conflict: 'text-red', no_candidate: 'text-text-tertiary' };

export function IbkrMapping() {
  const [view, setView] = useState<MappingView | null>(null);
  const [pick, setPick] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; tone: string } | null>(null);
  const load = async () => {
    setBusy(true); setMsg(null);
    try {
      const v = (await apiCall('/api/v1/broker/ibkr/mapping')) as MappingView;
      setView(v);
      setPick(Object.fromEntries(v.rows.filter((r) => r.status === 'proposed').map((r) => [r.position_id, r.candidates[0].conid])));
    } catch (e) { setMsg({ text: (e as Error).message, tone: 'text-red' }); } finally { setBusy(false); }
  };
  const apply = async () => {
    const selections = Object.entries(pick).filter(([, c]) => c).map(([id, conid]) => ({ position_id: Number(id), conid }));
    if (!selections.length) return;
    setBusy(true);
    try {
      const r = (await apiCall('/api/v1/broker/ibkr/mapping/apply', 'POST', { confirm: true, selections })) as { mapped: unknown[] };
      setMsg({ text: `Recorded contract identity on ${r.mapped.length} position(s).`, tone: 'text-green' });
      await load();
    } catch (e) { setMsg({ text: (e as Error).message, tone: 'text-red' }); } finally { setBusy(false); }
  };
  return (
    <div className="border border-border p-2 space-y-1" aria-label="Contract mapping">
      <div className="flex items-center gap-2">
        <span className="text-2xs text-text-tertiary uppercase">Contract mapping (ticker-only positions)</span>
        <button type="button" className="px-2 py-0.5 border border-border text-2xs" disabled={busy} onClick={load}>
          {busy ? <Loader2 className="w-3 h-3 animate-spin inline" /> : view ? 'Refresh' : 'Review unmapped positions'}</button>
        {view && <span className="text-[10px] text-text-tertiary">account {view.account_id ?? '—'} · {view.unresolved} unresolved</span>}
      </div>
      {view && (view.rows.length === 0 ? <div className="text-[11px] text-text-tertiary">Every position carries a contract id.</div> : (
        <table className="w-full text-[11px]"><tbody>
          {view.rows.map((r) => (
            <tr key={r.position_id} className="border-b border-border-subtle align-top">
              <td className="py-0.5 font-mono">{r.symbol}<div className="text-[10px] text-text-tertiary">{r.book} · {r.quantity} · {r.platform_currency} ({r.platform_unit})</div></td>
              <td className={cn('px-1', TONE[r.status])}>{r.status.replace('_', ' ')}{r.problem ? ` — ${r.problem}` : ''}</td>
              <td>
                {r.candidates.length > 0 && r.status !== 'conflict' ? (
                  <select aria-label={`Contract for ${r.symbol}`} value={pick[r.position_id] ?? ''} onChange={(e) => setPick({ ...pick, [r.position_id]: e.target.value })}
                    className="bg-surface-2 border border-border px-1 font-mono text-[10px]">
                    <option value="">— leave unmapped —</option>
                    {r.candidates.map((c) => <option key={c.conid} value={c.conid}>conid {c.conid} · {c.broker_symbol} · {c.exchange} · {c.currency} · {c.asset_class}</option>)}
                  </select>) : <span className="text-text-tertiary">{r.candidates.length ? 'not mappable' : 'no contract in this account'}</span>}
              </td>
            </tr>))}
        </tbody></table>))}
      {view && view.rows.length > 0 && (
        <button type="button" className="px-2 py-0.5 border border-bloomberg text-bloomberg text-2xs disabled:opacity-40" disabled={busy || !Object.values(pick).some(Boolean)} onClick={apply}>
          Record selected mappings</button>)}
      {msg && <div className={cn('text-[11px]', msg.tone)} role="status">{msg.text}</div>}
      <div className="text-[10px] text-text-tertiary">Ambiguous positions are never merged automatically: choose the contract explicitly, or leave them unmapped (they stay as reconciliation breaks).</div>
    </div>
  );
}
