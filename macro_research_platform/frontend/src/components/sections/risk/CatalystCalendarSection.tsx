/**
 * Catalyst Calendar — everything dated that could move the book over the coming weeks: each holding's earnings with
 * the move options price for the report and the money at stake, ex-dividend dates (shorts pay), the dated catalysts in
 * the fund's pitches, and this week's US releases and FOMC decisions. Backend: /api/v1/fund/catalysts.
 */
import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { money } from './PnlExplain.lib';
import { type CatalystResponse, KIND_LABEL, byWeek } from './Catalysts.lib';

const KIND_TONE: Record<string, string> = { earnings: 'text-bloomberg border-bloomberg/50', macro: 'text-amber border-amber/50', ex_dividend: 'text-text-secondary border-border',
  dividend_paid: 'text-text-tertiary border-border', pitch_catalyst: 'text-green border-green/50', other: 'text-text-tertiary border-border' };
const day = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });

export function CatalystCalendarSection() {
  const [days, setDays] = useState(45);
  const [d, setD] = useState<CatalystResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setD(null); apiCall<CatalystResponse>(`/api/v1/fund/catalysts?days=${days}`).then(setD).catch((e) => setErr(errorMessage(e))); }, [days]);
  return (
    <section id="catalysts" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Catalyst Calendar</h2>
        <span className="text-2xs text-text-tertiary ml-2">What could move the book, and how much is at stake</span>
        <div className="ml-auto flex gap-1 text-2xs">{[14, 45, 90].map((n) => <button key={n} type="button" aria-pressed={days === n} onClick={() => setDays(n)}
          className={cn('px-2 py-0.5 border', days === n ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{n} days</button>)}</div></div>
      {err && <div className="text-xs text-red">{err}</div>}
      {!d && !err && <div className="text-xs text-text-tertiary">Reading each holding&apos;s calendar and option prices…</div>}
      {d && !d.holdings && <div className="text-xs text-text-tertiary border border-border p-3">No positions in this fund — the calendar follows the holdings.</div>}
      {d && d.holdings > 0 && <div className="space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-[240px_1fr] gap-3">
          <div className="bg-surface-1 border border-border px-3 py-2">
            <div className="text-2xs uppercase tracking-wider text-text-tertiary">Earnings at stake, next {d.days} days</div>
            <div className="text-2xl font-mono text-text-primary">{money(d.at_stake_total).replace('+', '')}</div>
            <div className="text-2xs text-text-tertiary">{d.nav ? `${fixedDp((d.at_stake_total / d.nav) * 100, 2)}% of NAV · ` : ''}one-σ moves options price</div>
          </div>
          <div className="bg-surface-1 border border-border p-2 text-xs">
            <div className="text-2xs uppercase tracking-wider text-text-tertiary mb-1">Biggest</div>
            {d.biggest.length ? d.biggest.map((e) => <div key={e.title + e.date} className="flex gap-2"><span className="w-24 text-text-tertiary">{day(e.date)}</span>
              <span className="flex-1">{e.title}</span><span className="font-mono">{e.implied_move != null ? `±${fixedDp(e.implied_move * 100, 1)}%` : ''}</span>
              <span className="w-24 text-right font-mono">{money(e.at_stake).replace('+', '')}</span></div>) : <div className="text-text-tertiary">No earnings for the holdings in this window.</div>}
            {!!d.no_earnings_date.length && <div className="text-2xs text-text-tertiary mt-1">No upcoming report date published yet: {d.no_earnings_date.join(', ')}</div>}
          </div>
        </div>
        {byWeek(d.events).map(([wk, evs]) => <div key={wk} className="bg-surface-1 border border-border">
          <div className="px-2 py-1 text-2xs uppercase tracking-wider text-text-tertiary border-b border-border-subtle">Week of {day(wk)}</div>
          {evs.map((e, i) => <div key={i} className="flex flex-wrap items-baseline gap-x-3 px-2 py-1 text-xs border-b border-border-subtle last:border-0">
            <span className="w-24 text-text-tertiary">{day(e.date)}{e.time ? ` ${e.time}` : ''}</span>
            <span className={cn('px-1 text-2xs border', KIND_TONE[e.kind])}>{KIND_LABEL[e.kind]}</span>
            <span className="text-text-primary">{e.title}</span>
            {e.detail && <span className="text-2xs text-text-tertiary">{e.detail}</span>}
            <span className="ml-auto flex gap-3 font-mono text-2xs">
              {e.position?.weight != null && <span className="text-text-secondary">{fixedDp(e.position.weight * 100, 1)}% NAV</span>}
              {e.implied_move != null && <span title={e.move_basis}>±{fixedDp(e.implied_move * 100, 1)}%</span>}
              {e.at_stake != null && <span className="text-text-primary">{money(e.at_stake).replace('+', '')} at stake</span>}
              {e.cash != null && <span className={e.cash < 0 ? 'text-red' : 'text-green'}>{money(e.cash)} {e.cash_currency ?? ''} dividend</span>}
              {e.kind === 'macro' && <span className="text-text-tertiary">whole book</span>}
            </span>
          </div>)}
        </div>)}
        <div className="text-2xs text-text-tertiary">{d.note}</div>
      </div>}
    </section>
  );
}
