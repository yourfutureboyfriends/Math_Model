/**
 * LP Factsheet — the one-page monthly summary for investors, built from the fund's own NAV record, the benchmark over
 * the same days and the month-end positions, with the fund profile and the month's commentary. The page shown here is
 * the printable page itself (open it to print or save as PDF). Compliance approves the commentary, which issues the
 * factsheet and freezes its figures; before that it is a draft and says so. The paper / simulated label is always printed.
 * Backend: /api/v1/factsheet/* (api/factsheet.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { signedPct } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { useTheme } from '@/lib/theme';
import { type Factsheet, PROFILE_FIELDS, type Profile, recentMonths, withTheme } from './Factsheet.lib';

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const label = 'text-2xs uppercase tracking-wider text-text-tertiary';

async function pageHtml(month: string): Promise<string> {
  const r = await fetch(`/api/v1/factsheet/page?month=${month}`);
  if (!r.ok) throw new Error(`The page couldn't be built (${r.status}).`);
  return r.text();
}

export function FactsheetSection() {
  const months = recentMonths(new Date());
  const [month, setMonth] = useState(months[0]);
  const [d, setD] = useState<Factsheet | null>(null);
  const [page, setPage] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [prof, setProf] = useState<Profile | null>(null);
  const [showProfile, setShowProfile] = useState(false);
  const [busy, setBusy] = useState(false);
  const { theme } = useTheme();                      // the embedded page follows the app's light / dark theme

  const load = useCallback(async (m: string) => {
    setErr(null); setD(null); setPage(null);
    try {
      const [j, h] = await Promise.all([apiCall<Factsheet>(`/api/v1/factsheet?month=${m}`), pageHtml(m)]);
      setD(j); setPage(h); setText(j.commentary?.text ?? '');
    } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(month); }, [month, load]);

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setErr(null); setMsg(null);
    try { await fn(); await load(month); setMsg(done); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const openToPrint = () => {
    if (!page) return;
    const url = URL.createObjectURL(new Blob([withTheme(page, 'light')], { type: 'text/html' }));   // paper: always light
    window.open(url, '_blank', 'noopener');
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };
  const editProfile = async () => {
    setShowProfile((v) => !v);
    if (!prof) setProf(await apiCall<Profile>('/api/v1/factsheet/profile'));
  };

  const issued = d?.status === 'issued';
  const p = d?.performance;
  return (
    <section id="factsheet" className="terminal-section">
      <div className="section-header"><h2 className="section-title">LP Factsheet</h2>
        <span className="text-2xs text-text-tertiary ml-2">The monthly one-pager for investors — approved by compliance before it goes out</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <select aria-label="Month" className={input} value={month} onChange={(e) => setMonth(e.target.value)}>
          {months.map((m) => <option key={m} value={m}>{m}{d?.issued_months?.includes(m) ? ' · issued' : ''}</option>)}</select>
        {d && <span className={cn('text-xs', issued ? 'text-green' : 'text-amber')}>
          {issued ? `Issued ${d.issued_at?.slice(0, 10)} by ${d.issued_by}` : 'Draft — not approved, not for distribution'}</span>}
        <button type="button" className={cn(button, 'ml-auto')} disabled={!page} onClick={openToPrint}>Open to print / save PDF</button>
        <button type="button" className={button} onClick={() => void editProfile()}>{showProfile ? 'Hide profile' : 'Fund profile'}</button>
      </div>
      {!d && !err && <div className="text-xs text-text-tertiary">Building the factsheet from the NAV record and the benchmark…</div>}

      {d && p && <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-2">
        {([['Month', p.month], ['Year to date', p.ytd], ['12 months', p.one_year], ['Since inception', p.since_inception]] as const).map(([k, v]) =>
          <div key={k} className="bg-surface-1 border border-border px-2 py-1">
            <div className={label}>{k}</div>
            <div className="font-mono text-lg">{signedPct(v.fund, 2)}</div>
            {d.net && <div className="text-2xs text-text-secondary">net of fees {signedPct(d.net.performance[k === 'Month' ? 'month' : k === 'Year to date' ? 'ytd' : k === '12 months' ? 'one_year' : 'since_inception'], 2)}</div>}
            <div className="text-2xs text-text-tertiary">{d.benchmark.code} {signedPct(v.benchmark, 2)}</div></div>)}
      </div>}

      {showProfile && prof && <div className="bg-surface-1 border border-border p-2 mb-2 space-y-1">
        <div className={label}>Fund profile (PM) — printed on every factsheet</div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-1">
          {PROFILE_FIELDS.map(([k, l]) => <label key={k} className="text-2xs flex flex-col">{l}
            <input aria-label={l} className={input} value={String(prof[k] ?? '')} onChange={(e) => setProf({ ...prof, [k]: e.target.value })} /></label>)}
        </div>
        <label className="text-xs flex items-center gap-2"><input type="checkbox" checked={Boolean(prof.show_holdings)}
          onChange={(e) => setProf({ ...prof, show_holdings: e.target.checked })} />Name the largest holdings
          <input aria-label="How many holdings" type="number" min={1} max={15} className={cn(input, 'w-16')} value={Number(prof.holdings_count ?? 5)}
            onChange={(e) => setProf({ ...prof, holdings_count: Number(e.target.value) })} /></label>
        <button type="button" className={button} disabled={busy} onClick={() => void run(async () => { setProf(await apiCall<Profile>('/api/v1/factsheet/profile', 'PUT', prof)); }, 'Profile saved.')}>Save profile</button>
      </div>}

      {d && <div className="grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-3">
        <iframe title={`Factsheet ${month}`} srcDoc={page ? withTheme(page, theme) : ''} sandbox="" className="w-full border border-border" style={{ height: 900 }} />
        <div className="space-y-2">
          <div className={label}>Commentary for {month}</div>
          <textarea aria-label="Commentary" className={cn(input, 'w-full')} rows={12} disabled={issued || busy} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="What drove the month, what changed in the book, the outlook — plain language for investors." />
          {!issued && <button type="button" className={button} disabled={busy || text.trim().length < 40}
            onClick={() => void run(() => apiCall('/api/v1/factsheet/commentary', 'POST', { month, text }), 'Commentary saved; it needs compliance approval again.')}>Save commentary</button>}
          {d.commentary && <p className="text-2xs text-text-tertiary">Written by {d.commentary.author} {d.commentary.updated_at.slice(0, 10)}
            {d.commentary.approved_by ? ` · approved by ${d.commentary.approved_by}` : ' · not approved'}</p>}
          {!issued && <div className="border-t border-border pt-2 space-y-1">
            <div className={label}>Compliance</div>
            <button type="button" className={button} disabled={busy || !d.commentary || !d.month_complete}
              onClick={() => void run(() => apiCall('/api/v1/factsheet/issue', 'POST', { month }), `The ${month} factsheet is issued; its figures are frozen.`)}>Approve and issue</button>
            <p className="text-2xs text-text-tertiary">{!d.month_complete ? 'The month hasn\'t ended yet. ' : ''}{!d.commentary ? 'Needs a commentary first. ' : ''}
              Someone other than the commentary&apos;s author, with the risk role. Once issued, nothing on it changes.</p>
          </div>}
          <p className="text-2xs text-amber">{d.label} — printed on every factsheet.</p>
        </div>
      </div>}
    </section>
  );
}
