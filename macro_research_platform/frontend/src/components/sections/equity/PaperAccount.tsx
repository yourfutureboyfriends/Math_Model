/**
 * The decision-based paper account of one deployment (GET /api/v1/quant/trader/deployments/{id}/paper): scheduled
 * decision capture (opt-in, pause / resume) and the ledger that traces each session from the recorded decision to
 * the simulated execution, resulting holdings, valuation and return. Local paper simulation — never broker fills.
 */
import { useCallback, useState } from 'react';
import { errorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { ErrorNote } from '@/components/sections/model/quant/shared';
import { api, money, num, spct } from '@/components/sections/model/quant/shared.lib';

export interface CaptureRun { inputs_asof: string; state: string; attempts: number; error: string | null; cutoff: string | null; decision_id: number | null }
export interface CaptureStatus {
  enabled: boolean; paused: boolean; convention: string; calendar_group: string | null; unsupported_reason: string | null;
  window?: { inputs_asof: string; cutoff: string; execution_estimate: string };
  next_window_opens?: string; missed: number; decisions: number;
  last_success: { finished_at: string | null; inputs_asof: string } | null; last_failure: { error: string | null; inputs_asof: string } | null;
  recent_runs: CaptureRun[];
}
interface Fill { symbol: string; units: number; price_account: number; notional: number; cost: number }
interface LedgerRow {
  session: string; status: string; reason?: string; stored?: boolean; nav?: number; ret?: number | null; cash?: number;
  holdings?: Record<string, number>;
  decision: { id: number | null; recorded_at?: string; inputs_asof?: string; eligible?: boolean; reason: string } | null;
  execution: { simulated: boolean; convention: string; cost_total: number; fills: Fill[]; instant: string } | null;
}
interface Paper {
  capture: CaptureStatus;
  ledger: { rows: LedgerRow[]; status: string; pending_reason: string | null; account_currency?: string; basis?: string;
    summary?: { sessions: number; executed_decisions: number; ineligible_decisions: number; sessions_without_decision: number; return: number | null; corrections: number } };
}

const t = (s?: string | null) => (s ? s.replace('T', ' ').slice(0, 16) + ' UTC' : '—');

export function PaperAccount({ id, name, canManage }: { id: number; name: string; canManage: boolean }) {
  const [p, setP] = useState<Paper | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true); setErr(null);
    try { setP(await api(`/api/v1/quant/trader/deployments/${id}/paper`, { timeoutMs: 150_000 })); }
    catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  }, [id]);
  const change = async (body: Record<string, unknown>) => {
    setErr(null);
    try { await api(`/api/v1/quant/trader/deployments/${id}/capture`, { method: 'PUT', json: body }); await load(); }
    catch (e) { setErr(errorMessage(e)); }
  };
  const c = p?.capture;
  const ccy = p?.ledger.account_currency ?? 'USD';
  return (
    <details className="text-[10px]" onToggle={(e) => { if ((e.target as HTMLDetailsElement).open && !p) load(); }}>
      <summary className="cursor-pointer text-text-secondary">Decision ledger and scheduled capture</summary>
      <div className="mt-1 space-y-1">
        {busy && <div role="status">Loading the paper account…</div>}
        <ErrorNote msg={err} />
        {c && (
          <div role="group" aria-label={`Decision capture for ${name}`} className="flex flex-wrap items-center gap-2">
            <span className={cn(c.enabled && !c.paused ? 'text-green' : 'text-text-tertiary')}>
              Capture {c.enabled ? (c.paused ? 'paused' : 'on') : 'off'}{c.calendar_group ? ` · ${c.calendar_group} calendar · ${c.convention.replace('_', ' ')}` : ''}
            </span>
            {c.unsupported_reason && <span className="text-amber">Unsupported: {c.unsupported_reason}</span>}
            {c.window && <span className="text-text-tertiary">window: inputs {c.window.inputs_asof} · cutoff {t(c.window.cutoff)} · next opens {t(c.next_window_opens)}</span>}
            <span className="text-text-tertiary">last success {t(c.last_success?.finished_at)}</span>
            {c.last_failure && <span className="text-red">last failure ({c.last_failure.inputs_asof}): {c.last_failure.error}</span>}
            {c.missed > 0 && <span className="text-amber">{c.missed} missed window(s)</span>}
            {canManage && !c.enabled && !c.unsupported_reason && <button type="button" className="px-1.5 border border-border hover:border-bloomberg" onClick={() => change({ enabled: true })}>Enable scheduled capture</button>}
            {canManage && c.enabled && <button type="button" className="px-1.5 border border-border" onClick={() => change({ paused: !c.paused })}>{c.paused ? 'Resume capture' : 'Pause capture'}</button>}
            {canManage && c.enabled && <button type="button" className="px-1.5 border border-border" onClick={() => change({ enabled: false })}>Disable capture</button>}
            <button type="button" className="px-1.5 border border-border" onClick={load} aria-label={`Refresh the paper account of ${name}`}>Refresh</button>
          </div>)}
        {p && (
          <>
            <div className="text-text-tertiary">{p.ledger.basis ?? 'Decision ledger'} · {p.ledger.summary ? `${p.ledger.summary.executed_decisions} executed decision(s), ${p.ledger.summary.ineligible_decisions} ineligible, ${p.ledger.summary.sessions_without_decision} session(s) without a decision, ${p.ledger.summary.corrections} correction(s); return ${spct(p.ledger.summary.return, 2)}` : ''}</div>
            {p.ledger.status !== 'ok' && <div className="text-amber" role="status">{p.ledger.status === 'pending' ? 'Pending' : 'Unavailable'}: {p.ledger.pending_reason}</div>}
            {p.ledger.rows.length === 0 ? <div className="text-text-tertiary">No session computed yet — decisions are recorded only by scheduled capture.</div> : (
              <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label={`Decision ledger of ${name}`}>
                <table className="w-full font-mono">
                  <thead className="text-text-tertiary"><tr>{['Session', 'Decision (recorded · inputs as of)', 'Simulated execution', 'Holdings after', 'NAV', 'Return', 'Status'].map((h) => <th key={h} className="text-left font-normal px-1">{h}</th>)}</tr></thead>
                  <tbody>{p.ledger.rows.slice(-60).map((r) => (
                    <tr key={r.session} className="border-t border-border-subtle align-top">
                      <td className="px-1">{r.session}</td>
                      <td className="px-1 font-sans" title={r.decision?.reason}>{r.decision?.id ? `#${r.decision.id} · ${t(r.decision.recorded_at)} · ${r.decision.inputs_asof}${r.decision.eligible ? '' : ' · NOT executed'}` : 'none'}
                        {r.decision?.id && !r.decision.eligible && <div className="text-amber">{r.decision.reason}</div>}</td>
                      <td className="px-1">{r.execution ? `${r.execution.fills.map((f) => `${f.symbol} ${num(f.units, 2)} @ ${num(f.price_account, 2)}`).join(', ') || 'no trades'} · cost ${money(r.execution.cost_total, ccy, 2)}` : '—'}</td>
                      <td className="px-1">{r.holdings ? Object.entries(r.holdings).map(([k, v]) => `${k} ${num(v, 2)}`).join(', ') || 'cash' : '—'}</td>
                      <td className="px-1">{r.nav != null ? money(r.nav, ccy, 0) : '—'}</td>
                      <td className="px-1">{r.ret != null ? spct(r.ret, 2) : '—'}</td>
                      <td className={cn('px-1 font-sans', r.status === 'pending' ? 'text-amber' : r.status === 'provisional' ? 'text-text-tertiary' : '')}>{r.status}{r.stored ? ' · stored' : ''}{r.reason ? ` — ${r.reason}` : ''}</td>
                    </tr>))}</tbody>
                </table>
              </div>)}
          </>)}
      </div>
    </details>
  );
}
