/**
 * Investor portal — what an investor (LP) login sees instead of the terminal: its fund, its own issued capital
 * statements and a printable copy of each. Nothing else of the fund is loaded: the server refuses every other path
 * for investor logins. Backend: /api/v1/investor/* (api/investor_portal.py).
 */
import { useEffect, useState } from 'react';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Period = { opening: number; subscriptions: number; redemptions: number; gross_pnl: number; management_fee: number;
  performance_fee: number; closing: number; net_return: number | null };
type Home = { fund: string; investor: string | null; months: { month: string; issued_at: string }[];
  latest: { month: string; currency: string; month_figures: Period | null; ytd: Period | null; itd: Period; label?: string } | null };

const amt = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const pct = (v: number | null | undefined) => (v == null ? '—' : `${(v * 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`);
const ROWS: [keyof Period, string][] = [['opening', 'Opening balance'], ['subscriptions', 'Subscriptions'], ['redemptions', 'Redemptions'],
  ['gross_pnl', 'Investment result'], ['management_fee', 'Management fee'], ['performance_fee', 'Performance fee'], ['closing', 'Closing balance']];

export function InvestorPortal() {
  const { user, logout } = useAuth();
  const [d, setD] = useState<Home | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { apiCall<Home>('/api/v1/investor/me').then(setD).catch((e) => setErr(errorMessage(e))); }, []);
  const open = async (month: string) => {
    try {
      const r = await fetch(`/api/v1/investor/statement/page?month=${month}`);              // the app's fetch adds the token
      if (!r.ok) throw new Error(`The statement couldn't be opened (${r.status}).`);
      window.open(URL.createObjectURL(new Blob([await r.text()], { type: 'text/html' })), '_blank', 'noopener');
    } catch (e) { setErr(errorMessage(e)); }
  };
  const l = d?.latest;
  return (
    <div className="min-h-screen bg-surface-0 text-text-primary">
      <header className="flex items-center gap-3 px-6 py-3 border-b border-border">
        <span className="font-semibold">{d?.fund ?? 'Investor portal'}</span>
        <span className="text-xs text-text-tertiary">Investor portal</span>
        <span className="ml-auto text-xs text-text-tertiary">{d?.investor ?? user?.display_name ?? user?.username}</span>
        <button type="button" className="px-2 py-1 text-xs border border-border" onClick={() => void logout()}>Sign out</button>
      </header>
      <main className="max-w-3xl mx-auto p-6 space-y-6">
        {err && <div className="text-sm text-red">{err}</div>}
        {d && !d.months.length && <div className="text-sm text-text-secondary">No capital statement has been issued to you yet. Statements appear
          here once the fund issues each month.</div>}
        {l && <section>
          <h1 className="text-lg font-semibold">Your account at {l.month}</h1>
          {l.label && <div className="text-xs text-amber mt-1">{l.label}</div>}
          <table className="w-full text-sm mt-2"><thead><tr className="text-xs text-text-tertiary text-left">
            <th /><th className="text-right">{l.month}</th><th className="text-right">Year to date</th><th className="text-right">Since inception</th></tr></thead>
            <tbody>{ROWS.map(([k, label]) => <tr key={k} className="border-t border-border-subtle"><td>{label}</td>
              <td className="text-right font-mono">{amt(l.month_figures?.[k] as number | undefined)}</td>
              <td className="text-right font-mono">{amt(l.ytd?.[k] as number | undefined)}</td>
              <td className="text-right font-mono">{amt(l.itd[k] as number)}</td></tr>)}
              <tr className="border-t border-border"><td>Net return</td><td className="text-right">{pct(l.month_figures?.net_return)}</td>
                <td className="text-right">{pct(l.ytd?.net_return)}</td><td className="text-right">{pct(l.itd.net_return)}</td></tr></tbody></table>
          <div className="text-xs text-text-tertiary mt-1">Amounts in {l.currency}, after fees.</div>
        </section>}
        {!!d?.months.length && <section>
          <h2 className="text-sm font-semibold mb-2">Capital statements</h2>
          <ul className="space-y-1">{d.months.map((m) => <li key={m.month} className="flex items-center gap-3 text-sm">
            <span className="font-mono">{m.month}</span><span className="text-xs text-text-tertiary">issued {m.issued_at.slice(0, 10)}</span>
            <button type="button" className="px-2 py-0.5 text-xs border border-border" onClick={() => void open(m.month)}>Open statement</button>
          </li>)}</ul>
        </section>}
        <p className="text-xs text-text-tertiary">Statements are issued by the fund&apos;s compliance once each month closes and do not change afterwards.
          For questions about your account, contact the fund.</p>
      </main>
    </div>
  );
}
