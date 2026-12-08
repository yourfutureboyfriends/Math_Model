/**
 * Annual Compliance Report — the compliance officer's yearly account to the governing body, compiled from every
 * compliance register for a calendar year: compliance prepares it with its conclusions, the PM acknowledges it (never
 * the preparer, only after the year), and it opens as a printable page. Backend: /api/v1/compliance/annual-report
 * (api/compliance_report.py). PM and compliance only.
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';
import { type Sections, headlines } from './ComplianceReport.lib';

type Compiled = { year: number; partial: boolean; compiled_at: string; sections: Sections };
type Saved = { year: number; status: 'draft' | 'acknowledged'; prepared_by: string; prepared_at: string; acknowledged_by: string | null };
type Overview = { reports: Saved[]; current: Compiled };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
export function ComplianceReportSection() {
  const { user } = useAuth();
  const compliance = user?.role === 'risk' || user?.role === 'admin';
  const pm = user?.role === 'pm' || user?.role === 'admin';
  const [d, setD] = useState<Overview | null>(null);
  const [year, setYear] = useState(String(new Date().getFullYear() - 1));
  const [concl, setConcl] = useState('');
  const [ack, setAck] = useState<Record<number, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [denied, setDenied] = useState(false);
  const load = useCallback(() => apiCall<Overview>('/api/v1/compliance/annual-report').then((r) => { setD(r); setErr(null); }).catch((e) => {
    const m = errorMessage(e);
    if (/cannot do this|read-only|forbidden/i.test(m)) setDenied(true); else setErr(m);
  }), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const prepare = () => run(async () => {
    await apiCall(`/api/v1/compliance/annual-report/${year}/prepare`, 'POST', { conclusions: concl.trim() }); setConcl('');
    return `The ${year} report is prepared — the PM acknowledges it.`;
  });
  const acknowledge = (y: number) => run(async () => {
    await apiCall(`/api/v1/compliance/annual-report/${y}/acknowledge`, 'POST', { note: (ack[y] ?? '').trim() }); return `${y} acknowledged.`;
  });
  const open = (y: number) => run(async () => {
    const r = await fetch(`/api/v1/compliance/annual-report/${y}/page`);                // the app's fetch adds the token and fund
    if (!r.ok) throw new Error(`The report couldn't be opened (${r.status}).`);
    window.open(URL.createObjectURL(new Blob([await r.text()], { type: 'text/html' })), '_blank', 'noopener');
    return `${y} report opened — print or save it as PDF.`;
  });
  return (
    <section id="compliance-report" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Annual Compliance Report</h2>
        <span className="text-2xs text-text-tertiary ml-2">The year&apos;s compliance record for the governing body</span></div>
      {denied && <div className="text-xs text-text-tertiary">Only the PM and compliance see the annual compliance report.</div>}
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        <div className="text-2xs uppercase tracking-wider text-text-tertiary">{d.current.year} to date</div>
        <table className="w-full text-xs mb-2"><tbody>{headlines(d.current.sections).map(([k, v]) => <tr key={k} className="border-t border-border-subtle">
          <td className="w-48 text-text-secondary">{k}</td><td>{v}</td></tr>)}</tbody></table>
        {!!d.reports.length && <div className="space-y-1 mb-2">{d.reports.map((r) => <div key={r.year} className="flex flex-wrap gap-2 items-center text-xs">
          <b>{r.year}</b><span className={cn('uppercase text-2xs', r.status === 'acknowledged' ? 'text-green' : 'text-amber')}>{r.status}</span>
          <span className="text-2xs text-text-tertiary">prepared by {r.prepared_by}{r.acknowledged_by ? ` · acknowledged by ${r.acknowledged_by}` : ''}</span>
          <button type="button" className={button} onClick={() => void open(r.year)}>Open report</button>
          {r.status === 'draft' && pm && r.prepared_by !== user?.username && r.year < new Date().getFullYear() && <>
            <input aria-label={`Acknowledgement for ${r.year}`} className={cn(input, 'w-64')} placeholder="Note (e.g. reviewed with the board on …)"
              value={ack[r.year] ?? ''} onChange={(e) => setAck({ ...ack, [r.year]: e.target.value })} />
            <button type="button" className={button} disabled={busy} onClick={() => void acknowledge(r.year)}>Acknowledge</button></>}
        </div>)}</div>}
        {compliance && <div className="flex flex-wrap gap-1 items-start">
          <input aria-label="Report year" className={cn(input, 'w-20')} value={year} onChange={(e) => setYear(e.target.value)} />
          <textarea aria-label="Report conclusions" className={cn(input, 'flex-1 min-w-64 h-16')}
            placeholder="Conclusions: how the compliance arrangements worked in the year, what went wrong and what should change"
            value={concl} onChange={(e) => setConcl(e.target.value)} />
          <button type="button" className={button} disabled={busy || !/^\d{4}$/.test(year) || !concl.trim()} onClick={() => void prepare()}>Prepare</button>
        </div>}
        <p className="text-2xs text-text-tertiary mt-2">Compliance prepares the report from every register with its conclusions; the PM acknowledges it for the
          governing body once the year has ended — never the person who prepared it — and it is then frozen.</p>
      </>}
    </section>
  );
}
