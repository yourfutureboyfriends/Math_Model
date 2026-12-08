/**
 * Investor Capital Accounts — the register of the fund's investors, each one's balance after fees, the subscriptions
 * and redemptions waiting for compliance, and a printable capital statement per investor. The PM and compliance
 * only (investor identities are confidential). In the paper phase the accounts are a rehearsal on paper returns.
 * Backend: /api/v1/capital* (api/capital_accounts.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';
import { money } from './PnlExplain.lib';

type Terms = { management: number; performance: number; hurdle: number };
type Flow = { id: number; investor_id: number; investor: string; kind: 'subscription' | 'redemption'; month: string; amount: number | null;
  note: string | null; status: 'pending' | 'approved' | 'rejected'; recorded_by: string; decided_by: string | null };
type Investor = { id: number; name: string; reference: string | null; terms: Terms; balance: number; since: string | null;
  itd_net_return: number | null; share: number | null; login?: string | null; class_id?: number | null; class_name?: string | null;
  side_letter?: boolean };
type ShareClass = { id: number; name: string; management: number | null; performance: number | null; hurdle: number | null;
  min_initial: number | null; min_additional: number | null; open: boolean; in_use: boolean; investors: number; balance: number };
type Overview = { classes?: ShareClass[]; issued: { month: string; issued_by: string; issued_at: string }[]; next_to_issue: string | null; investors: Investor[]; pending: Flow[]; recent: Flow[]; through: string | null; stopped: string | null; problems: string[];
  fund_terms: Terms | null; total: number; fund_nav: number | null; gap: number | null; paper: boolean };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const pct = (v: number | null | undefined, d = 2) => (v == null ? '—' : `${(v * 100).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}%`);
const amt = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: 0 }));
const termsText = (t: Terms | null) => (t ? `${pct(t.management)} mgmt · ${pct(t.performance, 0)} perf over ${pct(t.hurdle, 1)} hurdle` : 'no fee terms in the profile');

export function CapitalAccountsSection() {
  const { user } = useAuth();
  const compliance = user?.role === 'risk' || user?.role === 'admin';
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [inv, setInv] = useState({ name: '', reference: '', class_id: '' });
  const [nc, setNc] = useState({ name: '', management: '', performance: '', min_initial: '' });
  const [fl, setFl] = useState({ investor_id: '', kind: 'subscription', month: '', amount: '', note: '' });
  const [denied, setDenied] = useState(false);
  const load = useCallback(() => apiCall<Overview>('/api/v1/capital').then((r) => { setD(r); setErr(null); }).catch((e) => {
    const m = errorMessage(e);
    if (/cannot do this|read-only|forbidden/i.test(m)) setDenied(true); else setErr(m);
  }), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const addInvestor = () => run(async () => {
    await apiCall('/api/v1/capital/investors', 'POST', { name: inv.name.trim(), reference: inv.reference.trim() || null,
      class_id: inv.class_id ? Number(inv.class_id) : null });
    setInv({ name: '', reference: '', class_id: '' }); return 'Investor added to the register.';
  });
  const addFlow = () => run(async () => {
    await apiCall('/api/v1/capital/flows', 'POST', { investor_id: Number(fl.investor_id), kind: fl.kind, month: fl.month,
      amount: fl.amount.trim() ? Number(fl.amount) : null, note: fl.note });
    setFl({ ...fl, amount: '', note: '' }); return `${fl.kind === 'subscription' ? 'Subscription' : 'Redemption'} recorded — compliance approves it.`;
  });
  const decide = (f: Flow, ok: boolean) => run(async () => {
    await apiCall(`/api/v1/capital/flows/${f.id}/${ok ? 'approve' : 'reject'}`, 'POST', { note: '' });
    return `${f.investor}: ${f.kind} ${ok ? 'approved' : 'rejected'}.`;
  });
  const [stMonth, setStMonth] = useState('');
  const frac = (v: string) => (v.trim() ? Number(v) / 100 : null);                // entered in percent
  const addClass = () => run(async () => {
    await apiCall('/api/v1/capital/classes', 'POST', { name: nc.name.trim(), management: frac(nc.management), performance: frac(nc.performance),
      min_initial: nc.min_initial.trim() ? Number(nc.min_initial) : null });
    setNc({ name: '', management: '', performance: '', min_initial: '' }); return 'Share class created.';
  });
  const toggleClass = (k: ShareClass) => run(async () => {
    await apiCall(`/api/v1/capital/classes/${k.id}/${k.open ? 'close' : 'open'}`, 'POST');
    return `${k.name} ${k.open ? 'closed' : 'opened'} to new investors.`;
  });
  const setClass = (i: Investor, v: string) => run(async () => {
    await apiCall(`/api/v1/capital/investors/${i.id}/class`, 'POST', { class_id: v ? Number(v) : null });
    return `${i.name}: class updated.`;
  });
  const [logins, setLogins] = useState<Record<number, string>>({});
  const linkLogin = (i: Investor) => run(async () => {
    await apiCall(`/api/v1/capital/investors/${i.id}/login`, 'POST', { username: (logins[i.id] ?? '').trim() });
    setLogins({ ...logins, [i.id]: '' }); return `${i.name} can now sign in to the investor portal.`;
  });
  const unlinkLogin = (i: Investor) => run(async () => {
    await apiCall(`/api/v1/capital/investors/${i.id}/login`, 'DELETE'); return `${i.name}: portal access removed.`;
  });
  const issue = (m: string) => run(async () => {
    const r = await apiCall<{ statements: number }>('/api/v1/capital/issue', 'POST', { month: m });
    return `${m} issued: ${r.statements} statement(s) frozen.`;
  });
  const statement = (i: Investor) => run(async () => {
    const r = await fetch(`/api/v1/capital/investors/${i.id}/statement/page${stMonth ? `?month=${stMonth}` : ''}`);          // the app's fetch adds the token and fund
    if (!r.ok) throw new Error(`The statement couldn't be built (${r.status}).`);
    window.open(URL.createObjectURL(new Blob([await r.text()], { type: 'text/html' })), '_blank', 'noopener');
    return `${i.name}: statement opened — print or save it as PDF.`;
  });
  return (
    <section id="capital-accounts" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Investor Capital Accounts</h2>
        <span className="text-2xs text-text-tertiary ml-2">Each investor&apos;s balance after fees, flows and capital statements</span></div>
      {denied && <div className="text-xs text-text-tertiary mb-2">Only the PM and compliance see the investor register.</div>}
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        {d.paper && <div className="text-2xs text-amber mb-2">Paper phase: a rehearsal on the paper book&apos;s returns — no investor money is held or moved.</div>}
        <div className="text-2xs text-text-tertiary mb-2">Fund terms: {termsText(d.fund_terms)} · rolled to {d.through ?? '—'}
          {d.stopped ? ` · ${d.stopped}` : ''}</div>
        {d.problems.map((p) => <div key={p} className="text-2xs text-red">{p}</div>)}
        <div className="flex flex-wrap gap-2 items-center text-2xs mb-2">
          <span className="text-text-tertiary">Statements issued to {d.issued.length ? d.issued[d.issued.length - 1].month : '—'}
            {d.issued.length ? ` (by ${d.issued[d.issued.length - 1].issued_by})` : ''}</span>
          {d.next_to_issue && (compliance
            ? <button type="button" className={button} disabled={busy} onClick={() => void issue(d.next_to_issue as string)}>Issue {d.next_to_issue} statements</button>
            : <span className="text-amber">{d.next_to_issue} is ready for compliance to issue</span>)}
          <label className="ml-auto flex items-center gap-1 text-text-tertiary">Statement month
            <input aria-label="Statement month" type="month" className={input} value={stMonth} onChange={(e) => setStMonth(e.target.value)} /></label>
        </div>
        <div className="mb-2">
          <div className="text-2xs uppercase tracking-wider text-text-tertiary">Share classes</div>
          {!d.classes?.length ? <div className="text-2xs text-text-tertiary">No classes: every investor is on the fund&apos;s terms (or its own).</div> :
            <table className="w-full text-xs"><thead><tr className="text-text-tertiary text-2xs text-left"><th>Class</th><th>Fees</th>
              <th className="text-right">Min. first</th><th className="text-right">Min. later</th><th className="text-right">Investors</th>
              <th className="text-right">Balance</th><th /></tr></thead>
              <tbody>{d.classes.map((k) => <tr key={k.id} className="border-t border-border-subtle"><td>{k.name}</td>
                <td className="text-2xs text-text-secondary">{k.management == null && k.performance == null ? 'fund terms' :
                  `${k.management == null ? 'fund' : pct(k.management)} mgmt · ${k.performance == null ? 'fund' : pct(k.performance, 0)} perf`}</td>
                <td className="text-right font-mono">{amt(k.min_initial)}</td><td className="text-right font-mono">{amt(k.min_additional)}</td>
                <td className="text-right">{k.investors}</td><td className="text-right font-mono">{amt(k.balance)}</td>
                <td className="text-right"><button type="button" className={button} disabled={busy} onClick={() => void toggleClass(k)}>
                  {k.open ? 'Close to new investors' : 'Reopen'}</button></td></tr>)}</tbody></table>}
          <div className="mt-1 flex flex-wrap gap-1 items-center">
            <input aria-label="Class name" className={cn(input, 'w-32')} placeholder="New class name" value={nc.name} onChange={(e) => setNc({ ...nc, name: e.target.value })} />
            <input aria-label="Class management fee %" inputMode="decimal" className={cn(input, 'w-24')} placeholder="Mgmt %" value={nc.management} onChange={(e) => setNc({ ...nc, management: e.target.value })} />
            <input aria-label="Class performance fee %" inputMode="decimal" className={cn(input, 'w-24')} placeholder="Perf %" value={nc.performance} onChange={(e) => setNc({ ...nc, performance: e.target.value })} />
            <input aria-label="Class minimum first subscription" inputMode="decimal" className={cn(input, 'w-32')} placeholder="Min. first" value={nc.min_initial} onChange={(e) => setNc({ ...nc, min_initial: e.target.value })} />
            <button type="button" className={button} disabled={busy || !nc.name.trim()} onClick={() => void addClass()}>Add class</button>
          </div>
        </div>
        {!d.investors.length ? <div className="text-xs text-text-tertiary">No investors yet.</div> :
          <table className="w-full text-xs"><thead><tr className="text-text-tertiary text-2xs text-left">
            <th>Investor</th><th>Class</th><th>Since</th><th className="text-right">Balance</th><th className="text-right">Share</th>
            <th className="text-right">Net since inception</th><th>Terms</th><th>Portal login</th><th /></tr></thead>
            <tbody>{d.investors.map((i) => <tr key={i.id} className="border-t border-border-subtle">
              <td>{i.name}{i.reference ? <span className="text-text-tertiary"> · {i.reference}</span> : null}</td>
              <td className="text-2xs">{i.since || !d.classes?.length ? (i.class_name ?? '—') + (i.side_letter ? ' · side letter' : '')
                : <select aria-label={`Class for ${i.name}`} className={input} value={i.class_id ?? ''} disabled={busy} onChange={(e) => void setClass(i, e.target.value)}>
                    <option value="">none</option>{d.classes.filter((k) => k.open || k.id === i.class_id).map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}</select>}</td>
              <td>{i.since ?? '—'}</td><td className="text-right font-mono">{amt(i.balance)}</td>
              <td className="text-right">{pct(i.share, 1)}</td><td className="text-right">{pct(i.itd_net_return)}</td>
              <td className="text-2xs text-text-secondary">{termsText(i.terms)}</td>
              <td className="text-2xs">{i.login
                ? <span className="flex items-center gap-1"><span className="font-mono">{i.login}</span>
                    <button type="button" className="text-text-tertiary hover:text-red" disabled={busy} title="Remove portal access" onClick={() => void unlinkLogin(i)}>✕</button></span>
                : <span className="flex items-center gap-1"><input aria-label={`Portal login for ${i.name}`} className={cn(input, 'w-24')} placeholder="login"
                    value={logins[i.id] ?? ''} onChange={(e) => setLogins({ ...logins, [i.id]: e.target.value })} />
                    <button type="button" className={button} disabled={busy || !(logins[i.id] ?? '').trim()} onClick={() => void linkLogin(i)}>Link</button></span>}</td>
              <td className="text-right"><button type="button" className={button} disabled={!i.since} onClick={() => void statement(i)}>Statement</button></td>
            </tr>)}
              <tr className="border-t border-border"><td colSpan={3} className="text-text-tertiary">Total</td><td className="text-right font-mono">{amt(d.total)}</td>
                <td colSpan={5} className="text-2xs text-text-tertiary">fund NAV {amt(d.fund_nav)}{d.gap != null ? ` · gap ${money(d.gap)}` : ''}
                  {d.paper ? ' (not expected to match in the paper phase)' : ''}</td></tr>
            </tbody></table>}
        {!!d.pending.length && <div className="mt-2 space-y-1">
          <div className="text-2xs uppercase tracking-wider text-text-tertiary">Waiting for compliance</div>
          {d.pending.map((f) => <div key={f.id} className="flex flex-wrap gap-2 items-center text-xs">
            <span>{f.investor}</span><span>{f.kind}</span><span>{f.month}</span><span className="font-mono">{f.amount == null ? 'whole account' : amt(f.amount)}</span>
            <span className="text-2xs text-text-tertiary">recorded by {f.recorded_by}{f.note ? ` · ${f.note}` : ''}</span>
            {compliance && <><button type="button" className={cn(button, 'ml-auto')} disabled={busy} onClick={() => void decide(f, true)}>Approve</button>
              <button type="button" className={button} disabled={busy} onClick={() => void decide(f, false)}>Reject</button></>}
          </div>)}
        </div>}
        <div className="mt-3 flex flex-wrap gap-1 items-center">
          <input aria-label="Investor name" className={cn(input, 'w-48')} placeholder="New investor's name" value={inv.name} onChange={(e) => setInv({ ...inv, name: e.target.value })} />
          <input aria-label="Investor reference" className={cn(input, 'w-28')} placeholder="Reference" value={inv.reference} onChange={(e) => setInv({ ...inv, reference: e.target.value })} />
          {!!d.classes?.length && <select aria-label="New investor's class" className={input} value={inv.class_id} onChange={(e) => setInv({ ...inv, class_id: e.target.value })}>
            <option value="">No class</option>{d.classes.filter((k) => k.open).map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}</select>}
          <button type="button" className={button} disabled={busy || inv.name.trim().length < 2} onClick={() => void addInvestor()}>Add investor</button>
        </div>
        {!!d.investors.length && <div className="mt-1 flex flex-wrap gap-1 items-center">
          <select aria-label="Flow investor" className={input} value={fl.investor_id} onChange={(e) => setFl({ ...fl, investor_id: e.target.value })}>
            <option value="">Investor…</option>{d.investors.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
          <select aria-label="Flow kind" className={input} value={fl.kind} onChange={(e) => setFl({ ...fl, kind: e.target.value })}>
            <option value="subscription">Subscription</option><option value="redemption">Redemption</option></select>
          <input aria-label="Dealing month" type="month" className={input} value={fl.month} onChange={(e) => setFl({ ...fl, month: e.target.value })} />
          <input aria-label="Flow amount" inputMode="decimal" className={cn(input, 'w-28')} placeholder={fl.kind === 'redemption' ? 'Amount (blank: all)' : 'Amount'}
            value={fl.amount} onChange={(e) => setFl({ ...fl, amount: e.target.value })} />
          <input aria-label="Flow note" className={cn(input, 'w-40')} placeholder="Note" value={fl.note} onChange={(e) => setFl({ ...fl, note: e.target.value })} />
          <button type="button" className={button} disabled={busy || !fl.investor_id || !fl.month || (fl.kind === 'subscription' && !(Number(fl.amount) > 0))}
            onClick={() => void addFlow()}>Record</button>
        </div>}
      </>}
      <p className="text-2xs text-text-tertiary mt-2">Monthly dealing: a subscription earns its month&apos;s return; a redemption is paid at the month&apos;s
        end. Once compliance issues a month its statements are frozen and no flow can be dealt in it. Each account pays the management fee on its balance and a performance fee above its own high-water mark (paid each December
        and on redemption). Flows count once compliance approves them — never the person who recorded them. An investor sees its own issued
        statements in the investor portal once an administrator creates its login (role: investor) and it is linked here.</p>
    </section>
  );
}
