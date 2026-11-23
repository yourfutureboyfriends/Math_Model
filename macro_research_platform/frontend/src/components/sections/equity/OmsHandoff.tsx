// Research → OMS hand-off for one Quant deployment: review the latest recorded decision as order intents, then stage
// them as 'Proposed' trade ideas in Trading (four-eyes approval). Nothing here executes or reaches a broker.
import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { api } from '../model/quant/shared.lib';
import { errorMessage } from '@/lib/errors';
import { pct } from '@/lib/format';

export interface OmsIntent {
  intent_id: string; symbol: string; target_weight: number; current_qty: number; price: number | null;
  target_qty?: number; delta_qty?: number; side?: 'BUY' | 'SELL' | null; quantity?: number; notional?: number;
  refusal?: string | null;
}
export interface OmsPlan {
  available: boolean; deployment_id: number; inputs_asof?: string | null; weights_hash?: string | null;
  execution_mode: string; sizing_base: number | null; account_nav: number | null; sizing_basis?: string;
  intents: OmsIntent[]; orders: number; shorts?: string[]; reasons: string[]; book?: string;
}
interface StageResult { ideas: { intent_id: string; idea_id: number; state: string; created: boolean; pretrade?: string }[] }

const fmt = (v: number | null | undefined, d = 0) => (v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: d }));

export function OmsHandoff({ deploymentId }: { deploymentId: number }) {
  const [plan, setPlan] = useState<OmsPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<StageResult | null>(null);
  const load = async () => {
    setBusy(true); setErr(null); setDone(null);
    try { setPlan(await api<OmsPlan>(`/api/v1/quant/trader/deployments/${deploymentId}/oms-plan`)); }
    catch (e) { setErr(errorMessage(e)); }
    finally { setBusy(false); }
  };
  const stage = async () => {
    if (!plan?.weights_hash) return;
    setBusy(true); setErr(null);
    try {
      setDone(await api<StageResult>(`/api/v1/quant/trader/deployments/${deploymentId}/oms-intents`,
        { method: 'POST', json: { weights_hash: plan.weights_hash } }));
    } catch (e) { setErr(errorMessage(e)); }
    finally { setBusy(false); }
  };
  if (!plan) return (
    <div className="text-[10px]">
      <button onClick={load} disabled={busy} className="inline-flex items-center gap-1 px-2 py-1 border border-border text-text-secondary hover:border-bloomberg disabled:opacity-50">
        {busy && <Loader2 className="w-3 h-3 animate-spin" />}Review hand-off to Trading
      </button>
      {err && <span role="alert" className="ml-2 text-red">{err}</span>}
    </div>
  );
  const orders = plan.intents.filter((i) => i.quantity);
  return (
    <div className="p-2 border border-border space-y-1 text-[10px]">
      <div className="flex items-center gap-2">
        <span className="font-semibold text-text-primary">Hand-off to Trading</span>
        <span className="text-text-tertiary">decision {plan.inputs_asof ?? '—'} · {plan.execution_mode.replace('_', ' ')} · book {plan.book ?? '—'}</span>
        <button onClick={() => setPlan(null)} className="ml-auto underline text-text-tertiary">close</button>
      </div>
      <div className="text-text-tertiary" title={plan.sizing_basis}>
        Sizing base {fmt(plan.sizing_base)} (account NAV {fmt(plan.account_nav)}) · staged ideas need four-eyes approval; nothing executes here
      </div>
      {plan.reasons.length > 0 && (
        <ul role="alert" className="text-red list-disc pl-4">{plan.reasons.map((r) => <li key={r}>{r}</li>)}</ul>)}
      {plan.intents.length > 0 && (
        <div className="overflow-x-auto"><table className="w-full font-mono">
          <thead><tr className="text-text-tertiary text-left font-sans"><th>Symbol</th><th className="text-right">Weight</th>
            <th className="text-right">Held</th><th className="text-right">Target</th><th className="text-right">Order</th><th className="text-right">Notional</th></tr></thead>
          <tbody>{plan.intents.map((i) => (
            <tr key={i.intent_id} className="border-t border-border-subtle" title={i.refusal ?? i.intent_id}>
              <td>{i.symbol}</td><td className="text-right">{pct(i.target_weight)}</td>
              <td className="text-right">{fmt(i.current_qty)}</td><td className="text-right">{fmt(i.target_qty)}</td>
              <td className={cn('text-right', i.side === 'SELL' && 'text-red', i.refusal && 'text-text-tertiary')}>
                {i.refusal ? 'refused' : i.side ? `${i.side} ${fmt(i.quantity)}` : 'none'}</td>
              <td className="text-right">{fmt(i.notional)}</td></tr>))}
          </tbody></table></div>)}
      {done ? (
        <div className="text-text-secondary">
          {done.ideas.filter((i) => i.created).length} idea(s) staged, {done.ideas.filter((i) => !i.created).length} already staged —
          approve them in <a href="#trade-ideas" className="underline text-bloomberg">Trade Ideas</a>.
        </div>
      ) : (
        <button onClick={stage} disabled={busy || !plan.available || orders.length === 0}
          className="inline-flex items-center gap-1 px-2 py-1 border border-border hover:border-bloomberg disabled:opacity-50">
          {busy && <Loader2 className="w-3 h-3 animate-spin" />}
          {orders.length ? `Stage ${orders.length} idea${orders.length === 1 ? '' : 's'} for approval` : 'Nothing to trade'}
        </button>)}
      {err && <div role="alert" className="text-red">{err}</div>}
    </div>
  );
}
