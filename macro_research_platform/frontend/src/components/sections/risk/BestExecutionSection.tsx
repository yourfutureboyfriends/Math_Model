/**
 * Best Execution — the quarterly review of how the fund's orders were executed: slippage against the arrival and
 * decision prices, fees, fill rate and delay by broker connection and order type, with every outlier explained and
 * compliance's signed conclusion. The PM prepares a finished quarter; compliance signs (never the preparer).
 * Backend: /api/v1/best-execution* (api/best_execution.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Stats = { orders: number; mean_slippage_arrival_bps: number | null; median_slippage_arrival_bps: number | null;
  mean_slippage_decision_bps: number | null; mean_fees_bps: number | null; fill_rate: number | null; mean_delay_seconds: number | null };
type Outlier = { order_id: number; date: string; symbol: string; side: string; venue: string; reasons: string[] };
type Review = { period: string; status: 'draft' | 'signed'; prepared_by: string; prepared_at: string; conclusion: string | null;
  signed_by: string | null; signed_at: string | null; unexplained: number[];
  explanations: Record<string, { text: string; by: string }>;
  data: { orders: number; overall: Stats; by_venue: (Stats & { venue: string; order_type: string })[]; outliers: Outlier[];
    simulated_share: number | null } };
type Overview = { reviews: Review[]; due: string | null; thresholds: { slippage_bps: number; fees_bps: number } };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const bps = (v: number | null) => (v == null ? '—' : `${v.toLocaleString('en-US', { maximumFractionDigits: 1 })} bp`);
const pct = (v: number | null) => (v == null ? '—' : `${Math.round(v * 100)}%`);

function StatsRow({ label, s }: { label: string; s: Stats }) {
  return <tr className="border-t border-border-subtle"><td>{label}</td><td className="text-right">{s.orders}</td>
    <td className="text-right font-mono">{bps(s.mean_slippage_arrival_bps)}</td><td className="text-right font-mono">{bps(s.median_slippage_arrival_bps)}</td>
    <td className="text-right font-mono">{bps(s.mean_slippage_decision_bps)}</td><td className="text-right font-mono">{bps(s.mean_fees_bps)}</td>
    <td className="text-right">{pct(s.fill_rate)}</td>
    <td className="text-right">{s.mean_delay_seconds == null ? '—' : `${s.mean_delay_seconds.toLocaleString('en-US', { maximumFractionDigits: 1 })}s`}</td></tr>;
}

export function BestExecutionSection() {
  const { user } = useAuth();
  const role = user?.role;
  const keeper = role === 'pm' || role === 'risk' || role === 'admin';
  const compliance = role === 'risk' || role === 'admin';
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState<Record<string, string>>({});
  const [concl, setConcl] = useState<Record<string, string>>({});
  const load = useCallback(() => apiCall<Overview>('/api/v1/best-execution').then((r) => { setD(r); setErr(null); })
    .catch((e) => setErr(errorMessage(e))), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const prepare = (p: string) => run(async () => {
    const r = await apiCall<Review>(`/api/v1/best-execution/${p}/prepare`, 'POST');
    return `${p} prepared: ${r.data.orders} orders, ${r.data.outliers.length} outlier(s).`;
  });
  const explain = (p: string, id: number) => run(async () => {
    await apiCall(`/api/v1/best-execution/${p}/explain`, 'POST', { order_id: id, text: (why[`${p}:${id}`] ?? '').trim() });
    return `Order #${id} explained.`;
  });
  const sign = (p: string) => run(async () => {
    await apiCall(`/api/v1/best-execution/${p}/sign`, 'POST', { conclusion: (concl[p] ?? '').trim() });
    return `${p} signed off.`;
  });
  return (
    <section id="best-execution" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Best Execution</h2>
        <span className="text-2xs text-text-tertiary ml-2">Quarterly review of execution quality, signed by compliance</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        {d.due && <div className="flex items-center gap-2 text-xs mb-2">
          <span className="text-amber">{d.due} review is due.</span>
          {keeper && <button type="button" className={button} disabled={busy} onClick={() => void prepare(d.due as string)}>Prepare {d.due}</button>}
        </div>}
        {!d.reviews.length && <div className="text-xs text-text-tertiary">No reviews yet.</div>}
        {d.reviews.map((r) => <div key={r.period} className="border border-border-subtle p-2 mb-2 text-xs">
          <div className="flex flex-wrap gap-2 items-baseline">
            <b>{r.period}</b><span className="uppercase text-2xs border border-border px-1">{r.status}</span>
            <span className="text-2xs text-text-tertiary">prepared by {r.prepared_by}{r.signed_by ? ` · signed by ${r.signed_by}` : ''}</span>
            {r.status === 'draft' && keeper && <button type="button" className={cn(button, 'ml-auto')} disabled={busy} onClick={() => void prepare(r.period)}>Refresh figures</button>}
          </div>
          {!!r.data.simulated_share && <div className="text-2xs text-amber">{pct(r.data.simulated_share)} of fills were simulated (paper phase): this tests the process, not a broker.</div>}
          {!r.data.orders ? <div className="text-text-tertiary mt-1">No executions in the quarter.</div> :
            <table className="w-full mt-1"><thead><tr className="text-text-tertiary text-2xs text-left"><th>Venue · order type</th><th className="text-right">Orders</th>
              <th className="text-right">Slippage vs arrival</th><th className="text-right">Median</th><th className="text-right">vs decision</th>
              <th className="text-right">Fees</th><th className="text-right">Filled</th><th className="text-right">Delay</th></tr></thead>
              <tbody>{r.data.by_venue.map((g) => <StatsRow key={`${g.venue}:${g.order_type}`} label={`${g.venue} · ${g.order_type}`} s={g} />)}
                <StatsRow label="All orders" s={r.data.overall} /></tbody></table>}
          {r.data.outliers.map((o) => {
            const ex = r.explanations[String(o.order_id)];
            const k = `${r.period}:${o.order_id}`;
            return <div key={o.order_id} className="mt-1 border-t border-border-subtle pt-1">
              <span className="text-amber">Outlier: order #{o.order_id} {o.side} {o.symbol} on {o.date} ({o.venue}) — {o.reasons.join('; ')}</span>
              {ex ? <div className="text-2xs text-text-secondary">Explained by {ex.by}: {ex.text}</div>
                : r.status === 'draft' && keeper && <div className="flex gap-1 mt-0.5">
                  <input aria-label={`Explanation for order ${o.order_id}`} className={cn(input, 'w-96')} placeholder="Why was this order's cost high?"
                    value={why[k] ?? ''} onChange={(e) => setWhy({ ...why, [k]: e.target.value })} />
                  <button type="button" className={button} disabled={busy || !(why[k] ?? '').trim()} onClick={() => void explain(r.period, o.order_id)}>Explain</button>
                </div>}
            </div>;
          })}
          {r.status === 'signed' ? <div className="mt-1 text-text-secondary">Conclusion: {r.conclusion}</div>
            : compliance && r.prepared_by !== user?.username ? <div className="flex gap-1 mt-1">
              <input aria-label={`Conclusion for ${r.period}`} className={cn(input, 'flex-1')} placeholder="Conclusion: is execution consistently in the fund's best interest? Anything to change?"
                value={concl[r.period] ?? ''} onChange={(e) => setConcl({ ...concl, [r.period]: e.target.value })} />
              <button type="button" className={button} disabled={busy || !!r.unexplained.length || !(concl[r.period] ?? '').trim()} onClick={() => void sign(r.period)}>Sign off</button>
            </div> : <div className="text-2xs text-amber mt-1">{r.unexplained.length ? `${r.unexplained.length} outlier(s) to explain, then ` : ''}waiting for compliance to sign.</div>}
        </div>)}
        <p className="text-2xs text-text-tertiary">Slippage is the fill price against the arrival quote (the price when the order was sent) and against the
          decision price, in basis points — positive is a cost. Orders worse than {d.thresholds.slippage_bps} bp of slippage or {d.thresholds.fees_bps} bp
          of fees are outliers and need an explanation. Compliance signs each finished quarter — never the person who prepared it — and a signed review is frozen.</p>
      </>}
    </section>
  );
}
