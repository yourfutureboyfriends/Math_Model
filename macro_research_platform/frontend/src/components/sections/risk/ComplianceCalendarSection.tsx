/**
 * Compliance Calendar — every recurring obligation and open compliance item across the fund's registers in one list:
 * overdue, due soon, or up to date, each opening the screen where it is dealt with. PM and compliance only.
 * Backend: /api/v1/compliance/calendar (api/compliance_calendar.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { openPanel } from '@/lib/commands';

type Item = { area: string; title: string; status: 'overdue' | 'due' | 'ok' | 'error'; panel: string; detail: string; due: string | null; count: number | null };
type Calendar = { items: Item[]; counts: Record<string, number>; paper: boolean; as_of: string;
  reminders?: { recipients: string[]; last_sent: string | null; schedule: string } };

const STYLE: Record<string, string> = { overdue: 'text-red border-red/50', error: 'text-red border-red/50', due: 'text-amber border-amber/50', ok: 'text-green border-green/40' };
const LABEL: Record<string, string> = { overdue: 'Overdue', error: 'Error', due: 'Due', ok: 'Up to date' };

export function ComplianceCalendarSection() {
  const [d, setD] = useState<Calendar | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [denied, setDenied] = useState(false);
  const [showOk, setShowOk] = useState(false);
  const load = useCallback(() => apiCall<Calendar>('/api/v1/compliance/calendar').then((r) => { setD(r); setErr(null); }).catch((e) => {
    const m = errorMessage(e);
    if (/cannot do this|read-only|forbidden/i.test(m)) setDenied(true); else setErr(m);
  }), []);
  useEffect(() => { void load(); }, [load]);
  const shown = d ? d.items.filter((i) => showOk || i.status !== 'ok') : [];
  return (
    <section id="compliance-calendar" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Compliance Calendar</h2>
        <span className="text-2xs text-text-tertiary ml-2">What is overdue or due across the fund&apos;s compliance records</span>
        <button type="button" className="ml-auto text-2xs text-text-tertiary hover:text-bloomberg" onClick={() => void load()}>refresh</button></div>
      {denied && <div className="text-xs text-text-tertiary">Only the PM and compliance see the compliance calendar.</div>}
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {!d && !err && !denied && <div className="text-xs text-text-tertiary">Checking the registers…</div>}
      {d && <>
        {d.paper && <div className="text-2xs text-amber mb-2">Paper phase: these deadlines are a rehearsal until the fund is authorised and live.</div>}
        <div className="flex flex-wrap gap-3 text-xs mb-2 items-center">
          {(['overdue', 'due', 'ok', 'error'] as const).filter((s) => s !== 'error' || d.counts.error).map((s) =>
            <span key={s} className={cn('px-2 py-0.5 border font-mono', STYLE[s])}>{d.counts[s] ?? 0} {LABEL[s].toLowerCase()}</span>)}
          <label className="ml-auto flex items-center gap-1 text-2xs text-text-tertiary"><input type="checkbox" checked={showOk} onChange={(e) => setShowOk(e.target.checked)} />
            show items up to date</label>
        </div>
        {!shown.length ? <div className="text-xs text-green">Nothing is overdue or due.</div> :
          <table className="w-full text-xs"><tbody>{shown.map((i, n) => <tr key={`${i.area}:${n}`} className="border-t border-border-subtle">
            <td className="w-24"><span className={cn('px-1 border text-2xs font-mono', STYLE[i.status])}>{LABEL[i.status]}</span></td>
            <td className="w-40 text-text-secondary">{i.area}</td>
            <td>{i.title}{i.detail ? <span className="text-2xs text-text-tertiary"> — {i.detail}</span> : null}</td>
            <td className="w-28 text-right font-mono text-2xs">{i.due ? `by ${i.due}` : ''}</td>
            <td className="w-16 text-right"><button type="button" className="text-2xs text-bloomberg hover:underline" onClick={() => openPanel(i.panel)}>Open →</button></td>
          </tr>)}</tbody></table>}
        <div className="text-2xs text-text-tertiary mt-2">As of {d.as_of}. Each line opens the screen where it is dealt with.
          {d.reminders && (d.reminders.recipients.length
            ? ` Reminders go to ${d.reminders.recipients.join(', ')} ${d.reminders.schedule} — once when an item falls due, once when it is overdue, then weekly`
              + (d.reminders.last_sent ? `; last sent ${d.reminders.last_sent}.` : '; none sent yet.')
            : ' No compliance or PM member in this fund to send reminders to.')}</div>
      </>}
    </section>
  );
}
