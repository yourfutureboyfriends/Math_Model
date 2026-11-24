// CBW — world central-bank watch: recent speeches, decisions and minutes from the Fed, ECB, BoE, BoJ, BoC and RBA,
// each scored hawkish or dovish with one phrase list, and each bank's 30-day tone against the prior 60 days.
// Data: /api/v1/mkt/cbwatch (api/marketdata/cbwatch.py).
import { useMemo, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import type { CbwBank, CbwResponse } from '@/types/markets/research';
import { phraseTitle } from './CentralBankViews.lib';

const TONE = { hawkish: 'text-amber', dovish: 'text-blue', balanced: 'text-text-secondary' } as const;
const ACTION = { hike: 'border-amber text-amber', cut: 'border-blue text-blue', hold: 'border-border text-text-secondary' } as const;
const KIND = { speech: 'Speech', decision: 'Decision', minutes: 'Minutes' } as const;
const signed = (v: number | null | undefined, dp = 2) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v, dp)}`);

function BankCard({ b, active, onPick }: { b: CbwBank; active: boolean; onPick: () => void }) {
  const s = b.summary, d = b.latest_decision;
  return (
    <button type="button" onClick={onPick} aria-pressed={active}
      className={cn('text-left border bg-surface-1 px-3 py-2 space-y-1 hover:border-bloomberg', active ? 'border-bloomberg' : 'border-border')}>
      <div className="flex items-baseline gap-2">
        <span className="text-xs font-semibold text-text-primary">{b.name}</span>
        <span className="text-[10px] text-text-tertiary">{b.currency}</span>
        {b.status !== 'ok' && <span className={cn('ml-auto text-[10px]', b.status === 'unavailable' ? 'text-red' : 'text-amber')}>{b.status}</span>}
      </div>
      <div className="flex items-baseline gap-2">
        <span className={cn('text-lg font-mono', s.label ? TONE[s.label] : 'text-text-tertiary')}>{signed(s.mean_30d)}</span>
        <span className={cn('text-[10px]', s.label ? TONE[s.label] : 'text-text-tertiary')}>{s.label ?? 'no scored items'}</span>
      </div>
      <div className="text-[10px] text-text-tertiary">
        30 days, {s.n_30d} item{s.n_30d === 1 ? '' : 's'} · vs prior 60 days {s.mean_prior_60d == null ? '— (none kept yet)' : `${signed(s.mean_prior_60d)} (${signed(s.change)})`}
      </div>
      <div className="text-[10px] text-text-tertiary">
        Last decision:{' '}
        {d ? <>{d.date ?? '—'} <span className={cn('px-1 border font-mono', d.action ? ACTION[d.action] : 'border-border')}
          title={d.action ? undefined : 'The release does not say hike / hold / cut in a form that can be read reliably'}>{d.action ?? '—'}</span></> : 'none in the feed or history yet'}
      </div>
      {b.reasons.length > 0 && <div className="text-[10px] text-amber break-words">{b.reasons.join('; ')}</div>}
    </button>
  );
}

export function CbwView() {
  const { data: d, error, loading } = useJSON<CbwResponse>('/api/v1/mkt/cbwatch', 3_600_000);
  const [bank, setBank] = useState<string | null>(null);
  const [kind, setKind] = useState<'all' | 'speech' | 'policy'>('all');
  const rows = useMemo(() => (d?.banks ?? [])
    .flatMap((b) => b.items.map((r) => ({ ...r, bank: b.id, bankName: b.name })))
    .filter((r) => (!bank || r.bank === bank) && (kind === 'all' || (kind === 'speech' ? r.kind === 'speech' : r.kind !== 'speech')))
    .sort((a, b) => (b.date ?? '').localeCompare(a.date ?? '')), [d, bank, kind]);

  if (loading && !d) return <Loading label="Reading the latest speeches and decisions from six central banks (first load reads every text, up to a minute)…" />;
  if (error && !d) return <ErrorBox msg={error} />;
  if (!d) return null;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
        {d.banks.map((b) => <BankCard key={b.id} b={b} active={bank === b.id} onPick={() => setBank(bank === b.id ? null : b.id)} />)}
      </div>
      <Panel title={`Speeches, decisions and minutes${bank ? ` — ${d.banks.find((b) => b.id === bank)?.name}` : ''}`}
        right={<div className="flex gap-1 text-[10px]" role="group" aria-label="Item type">
          {([['all', 'All'], ['speech', 'Speeches'], ['policy', 'Decisions & minutes']] as const).map(([k, l]) => (
            <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}
              className={cn('px-2 py-0.5 border', kind === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{l}</button>))}
          {bank && <button type="button" onClick={() => setBank(null)} className="px-2 py-0.5 border border-border text-text-secondary">All banks</button>}
        </div>}>
        <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable central-bank items table"><table className="w-full text-xs">
          <thead><tr className="text-[10px] uppercase text-text-tertiary">
            <th className="text-left font-normal">Date</th><th className="text-left font-normal">Bank</th><th className="text-left font-normal">Type</th>
            <th className="text-left font-normal">Speaker</th><th className="text-left font-normal">Title</th>
            <th className="text-right font-normal">Tone</th><th className="text-left font-normal pl-2">Reads</th></tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={7} className="py-2 text-text-tertiary">Nothing in the feeds for this filter.</td></tr>}
            {rows.map((r) => (
              <tr key={r.link} className="border-t border-border-subtle align-top">
                <td className="py-1 font-mono whitespace-nowrap">{r.date ?? '—'}</td>
                <td className="whitespace-nowrap">{r.bank.toUpperCase()}</td>
                <td className="whitespace-nowrap">{KIND[r.kind]}{r.action && <span className={cn('ml-1 px-1 border font-mono text-[10px]', ACTION[r.action])}>{r.action}</span>}</td>
                <td className="text-text-secondary">{r.speaker ?? '—'}</td>
                <td><a href={r.link} target="_blank" rel="noopener noreferrer" className="hover:text-bloomberg inline-flex items-start gap-1">
                  {r.title}<ExternalLink className="w-3 h-3 mt-0.5 shrink-0 opacity-60" aria-hidden="true" /></a></td>
                <td className="text-right font-mono whitespace-nowrap" title={r.score == null ? r.error : phraseTitle(r)}>{r.score == null ? '—' : signed(r.score)}</td>
                <td className={cn('pl-2 whitespace-nowrap', r.score == null ? 'text-text-tertiary' : r.label ? TONE[r.label] : '')}>
                  {r.score == null ? 'not scored' : r.label}</td>
              </tr>))}
          </tbody>
        </table></div>
      </Panel>
      <div className="text-[10px] text-text-tertiary">
        {d.method} Hover a score for every phrase behind it. Source: {d.source}. As of {d.as_of}{d.stale ? ' (refreshing)' : ''}.
      </div>
    </div>
  );
}
