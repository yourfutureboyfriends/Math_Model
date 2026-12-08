/**
 * Code of Ethics — each person's reports (initial and annual holdings, quarterly transactions, the annual attestation)
 * with their due dates; the quarterly report starts from the trades reported under pre-clearance. Compliance sees
 * everyone's state and reviews each report (never their own). Backend: /api/v1/compliance/ethics/* (api/ethics.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';
import { type Obligation, type Report, type Tx, parseHoldings, parseTransactions, txLine } from './Ethics.lib';

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const label = 'text-2xs uppercase tracking-wider text-text-tertiary';
const TONE = { due: 'text-amber', overdue: 'text-red', filed: 'text-bloomberg', reviewed: 'text-green' } as const;
type Overview = { people: { username: string; obligations: Obligation[] }[]; to_review: Report[]; counts: Record<string, number> };

export function CodeOfEthicsSection() {
  const [mine, setMine] = useState<{ obligations: Obligation[]; reports: Report[]; attestation: string } | null>(null);
  const [ov, setOv] = useState<Overview | null>(null);
  const [open, setOpen] = useState<Obligation | null>(null);
  const [f, setF] = useState({ accounts: '', holdings: '', none: false, tx: '', sign: '', affirm: false, exceptions: '' });
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { user } = useAuth();
  const isCompliance = user?.role === 'risk' || user?.role === 'admin';
  const load = useCallback(async () => {
    try { setMine(await apiCall('/api/v1/compliance/ethics/mine')); } catch (e) { setErr(errorMessage(e)); }
    // compliance only (risk or admin): other roles are refused with 403, which every visit logged in the browser console
    if (!isCompliance) { setOv(null); return; }
    try { setOv(await apiCall<Overview>('/api/v1/compliance/ethics/overview')); } catch { setOv(null); }
  }, [isCompliance]);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const start = async (o: Obligation) => {
    setOpen(o); setF({ accounts: '', holdings: '', none: false, tx: '', sign: '', affirm: false, exceptions: '' });
    if (o.kind === 'quarterly_transactions') {
      const r = await apiCall<{ transactions: Tx[] }>(`/api/v1/compliance/ethics/prefill?quarter=${o.period}`);
      setF((x) => ({ ...x, tx: r.transactions.map(txLine).join('\n') }));
    }
  };
  const submit = () => run(async () => {
    if (!open) return '';
    const body = open.kind === 'annual_attestation' ? { affirm: f.affirm, signature: f.sign, exceptions: f.exceptions }
      : open.kind === 'quarterly_transactions' ? { transactions: parseTransactions(f.tx), no_transactions: f.none }
        : { accounts: f.accounts.split('\n').map((x) => x.trim()).filter(Boolean), holdings: parseHoldings(f.holdings), no_accounts: f.none };
    const r = await apiCall<Report>('/api/v1/compliance/ethics', 'POST', { kind: open.kind, period: open.period, body });
    setOpen(null);
    return `${r.label} filed${r.flags.length ? ` — compliance will look at: ${r.flags.join('; ')}` : '.'}`;
  });

  return (
    <section id="code-of-ethics" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Code of Ethics</h2>
        <span className="text-2xs text-text-tertiary ml-2">Your holdings and transaction reports and the annual attestation</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      <div className="space-y-3">
        <div className="bg-surface-1 border border-border p-2">
          <div className={cn(label, 'mb-1')}>What you owe</div>
          {mine?.obligations.map((o) => <div key={o.kind + o.period} className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs border-t border-border-subtle">
            <span className="w-64">{o.label} <span className="text-text-tertiary">({o.period})</span></span>
            <span className="w-28 text-text-tertiary">due {o.due}</span><span className={TONE[o.state]}>{o.state}</span>
            {!!o.flags.length && <span className="text-2xs text-amber">{o.flags.join(' · ')}</span>}
            {o.state !== 'reviewed' && <button type="button" className={cn(button, 'ml-auto')} onClick={() => void start(o)}>{o.state === 'filed' ? 'Refile' : 'File'}</button>}
          </div>)}
        </div>

        {open && <div className="bg-surface-1 border border-border p-2 space-y-2 text-xs">
          <div className={label}>{open.label} — {open.period}</div>
          {(open.kind === 'initial_holdings' || open.kind === 'annual_holdings') && <>
            <textarea aria-label="Accounts" className={cn(input, 'w-full')} rows={2} placeholder="Every securities account, one per line (broker and last digits)" value={f.accounts} onChange={(e) => setF({ ...f, accounts: e.target.value })} />
            <textarea aria-label="Holdings" className={cn(input, 'w-full font-mono')} rows={4} placeholder={'Holdings, one per line: SYMBOL QUANTITY ACCOUNT\nMSFT 100 Broker-1234'} value={f.holdings} onChange={(e) => setF({ ...f, holdings: e.target.value })} />
            <label className="flex gap-2 items-center"><input type="checkbox" checked={f.none} onChange={(e) => setF({ ...f, none: e.target.checked })} />I have no securities accounts</label>
          </>}
          {open.kind === 'quarterly_transactions' && <>
            <textarea aria-label="Transactions" className={cn(input, 'w-full font-mono')} rows={5} placeholder={'One per line: DATE BUY|SELL SYMBOL QUANTITY PRICE #pre-clearance\n2026-08-04 BUY MSFT 5 400 #12'} value={f.tx} onChange={(e) => setF({ ...f, tx: e.target.value })} />
            <p className="text-2xs text-text-tertiary">Started from the trades you reported under pre-clearance. Add any others — a trade without a pre-clearance is flagged for compliance.</p>
            <label className="flex gap-2 items-center"><input type="checkbox" checked={f.none} onChange={(e) => setF({ ...f, none: e.target.checked })} />I had no reportable transactions this quarter</label>
          </>}
          {open.kind === 'annual_attestation' && <>
            <p className="text-text-secondary">{mine?.attestation}</p>
            <label className="flex gap-2 items-center"><input type="checkbox" checked={f.affirm} onChange={(e) => setF({ ...f, affirm: e.target.checked })} />I confirm the statement above</label>
            <textarea aria-label="Exceptions" className={cn(input, 'w-full')} rows={2} placeholder="Exceptions, if any (they go to compliance)" value={f.exceptions} onChange={(e) => setF({ ...f, exceptions: e.target.value })} />
            <input aria-label="Signature" className={cn(input, 'w-64')} placeholder="Type your full name to sign" value={f.sign} onChange={(e) => setF({ ...f, sign: e.target.value })} />
          </>}
          <div className="flex gap-2"><button type="button" className={button} disabled={busy} onClick={() => void submit()}>File report</button>
            <button type="button" className="px-2 py-1 text-xs text-text-tertiary" onClick={() => setOpen(null)}>Cancel</button></div>
        </div>}

        {ov && <div className="bg-surface-1 border border-border p-2 space-y-2">
          <div className="flex gap-3 items-baseline"><span className={label}>Compliance</span>
            <span className="text-2xs text-text-secondary">{Object.entries(ov.counts).map(([k, n]) => `${n} ${k}`).join(' · ')}</span></div>
          <div className="text-xs">{ov.people.map((p) => <div key={p.username} className="flex flex-wrap gap-x-3 py-0.5 border-t border-border-subtle">
            <span className="w-24">{p.username}</span>{p.obligations.map((o) => <span key={o.kind + o.period} className={cn('text-2xs', TONE[o.state])}>{o.label.replace(' report', '')} {o.state}</span>)}
          </div>)}</div>
          <div className={label}>To review ({ov.to_review.length})</div>
          {ov.to_review.map((r) => <div key={r.id} className="flex flex-wrap items-baseline gap-x-3 text-xs border-t border-border-subtle py-1">
            <span className="w-24">{r.username}</span><span>{r.label} ({r.period})</span>
            {!!r.flags.length && <span className="text-2xs text-amber">{r.flags.join(' · ')}</span>}
            <span className="ml-auto flex gap-1">
              <input aria-label={`Review note for report ${r.id}`} className={cn(input, 'w-56')} placeholder={r.flags.length ? 'How the flags were resolved' : 'Note (optional)'}
                value={notes[r.id] ?? ''} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} />
              <button type="button" className={button} disabled={busy || (!!r.flags.length && !(notes[r.id] ?? '').trim())}
                onClick={() => void run(async () => { await apiCall(`/api/v1/compliance/ethics/${r.id}/review`, 'POST', { note: notes[r.id] ?? '' }); return 'Reviewed.'; })}>Review</button></span>
          </div>)}
        </div>}
      </div>
    </section>
  );
}
