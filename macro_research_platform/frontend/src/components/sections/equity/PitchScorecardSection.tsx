/**
 * Pitch scorecard — were the fund's calls right after the committee decided? Each decided pitch's return against the
 * fund's benchmark since the decision (signed by direction), the fair-value targets it reached, calibration of its
 * scenario probabilities, per-analyst summaries, and the committee's approved-versus-rejected record.
 * Backend: /api/v1/pitches/scorecard (api/pitch_scorecard.py).
 */
import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { type ScorecardResponse, type Stats, brierWords, committeeWords } from './PitchScorecard.lib';

const pc = (v?: number | null, dp = 1) => (v == null || !Number.isFinite(v) ? '—' : `${v >= 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`);
const rate = (v?: number | null) => (v == null ? '—' : `${Math.round(v * 100)}%`);
const tone = (v?: number | null) => (v == null ? '' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : '');

function Tile({ label, value, sub, cls }: { label: string; value: React.ReactNode; sub?: React.ReactNode; cls?: string }) {
  return <div className="bg-surface-1 border border-border px-3 py-2"><div className="text-2xs uppercase tracking-wider text-text-tertiary">{label}</div>
    <div className={cn('text-lg font-mono text-text-primary', cls)}>{value}</div>{sub && <div className="text-2xs text-text-tertiary">{sub}</div>}</div>;
}

function StatLine({ s }: { s: Stats }) {
  return <span className="font-mono">{s.measured} measured · hit {rate(s.hit_rate)} · avg <span className={tone(s.avg_signed_excess)}>{pc(s.avg_signed_excess)}</span></span>;
}

export function PitchScorecardSection() {
  const [d, setD] = useState<ScorecardResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [who, setWho] = useState<string>('');
  useEffect(() => { apiCall<ScorecardResponse>('/api/v1/pitches/scorecard').then(setD).catch((e) => setErr(errorMessage(e))); }, []);
  const rows = (d?.rows ?? []).filter((r) => !who || r.analyst === who);
  return (
    <section id="pitch-scorecard" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Pitch Scorecard</h2>
        <span className="text-2xs text-text-tertiary">Were the calls right after the committee decided?</span></div>
      {err && <div className="text-xs text-red">{err}</div>}
      {!d && !err && <div className="text-xs text-text-tertiary">Pricing every decided pitch since its decision…</div>}
      {d && (d.rows.length === 0 ? <div className="text-xs text-text-tertiary border border-border p-3">No pitch has been approved or rejected yet in this fund. The scorecard starts with the first committee decision.</div> : <div className="space-y-3">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Tile label="Hit rate (approved)" value={rate(d.firm.hit_rate)} sub={`${d.firm.measured} pitches beat or lost to ${d.fund_benchmark}${d.firm.small_sample ? ' · small sample' : ''}`} />
          <Tile label="Average vs benchmark" value={pc(d.firm.avg_signed_excess)} cls={tone(d.firm.avg_signed_excess)} sub={`median ${pc(d.firm.median_signed_excess)} · signed by direction`} />
          <Tile label="Reached base fair value" value={rate(d.firm.reached_base_rate)} sub={`worst case broken ${rate(d.firm.broke_worst_rate)}`} />
          <Tile label="Scenario calibration" value={d.firm.brier == null ? '—' : fixedDp(d.firm.brier, 2)} sub={`Brier: ${brierWords(d.firm.brier, d.firm.matured)}`} />
        </div>
        <div className="bg-surface-1 border border-border p-3 text-xs">
          <div className="text-2xs uppercase tracking-wider text-text-tertiary mb-1">The committee</div>
          <div>Approved: <StatLine s={d.committee.approved} /> · Passed on: <StatLine s={d.committee.rejected} /></div>
          <div className="mt-1 text-text-primary">{committeeWords(d.committee.approved, d.committee.rejected)}</div>
          <div className="text-2xs text-text-tertiary mt-1">{d.committee.reading}</div>
        </div>
        <div className="bg-surface-1 border border-border overflow-x-auto">
          <table className="w-full text-xs font-mono">
            <thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal px-2 py-1">Analyst</th><th className="text-right font-normal">Pitches</th>
              <th className="text-right font-normal">Approved</th><th className="text-right font-normal">Measured</th><th className="text-right font-normal">Hit rate</th>
              <th className="text-right font-normal">Avg vs bench</th><th className="text-right font-normal">Median</th><th className="text-right font-normal">Base reached</th>
              <th className="text-right font-normal pr-2">Brier</th></tr></thead>
            <tbody>{d.analysts.map((a) => <tr key={a.analyst} className={cn('border-t border-border-subtle cursor-pointer hover:bg-surface-2', who === a.analyst && 'bg-surface-2')}
              onClick={() => setWho(who === a.analyst ? '' : a.analyst)} title="Show only this analyst's pitches">
              <td className="px-2 py-1 font-sans">{a.analyst}{a.small_sample && a.measured > 0 && <span className="text-2xs text-amber ml-1">small sample</span>}</td>
              <td className="text-right">{a.pitches}</td><td className="text-right">{a.approved} ({rate(a.approval_rate)})</td><td className="text-right">{a.measured}</td>
              <td className="text-right">{rate(a.hit_rate)}</td><td className={cn('text-right', tone(a.avg_signed_excess))}>{pc(a.avg_signed_excess)}</td>
              <td className={cn('text-right', tone(a.median_signed_excess))}>{pc(a.median_signed_excess)}</td><td className="text-right">{rate(a.reached_base_rate)}</td>
              <td className="text-right pr-2">{a.brier == null ? '—' : fixedDp(a.brier, 2)}</td></tr>)}</tbody>
          </table>
        </div>
        <div className="bg-surface-1 border border-border overflow-x-auto">
          <div className="px-2 pt-2 text-2xs uppercase tracking-wider text-text-tertiary">Every decided pitch{who ? ` — ${who}` : ''}</div>
          <table className="w-full text-xs font-mono">
            <thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal px-2 py-1">Pitch</th><th className="text-left font-normal">Decision</th>
              <th className="text-left font-normal">Call</th><th className="text-right font-normal">Return</th><th className="text-right font-normal">Bench</th>
              <th className="text-right font-normal">Signed excess</th><th className="text-left font-normal pl-2">Fair values</th><th className="text-left font-normal pr-2">Outcome</th></tr></thead>
            <tbody>{rows.map((r) => <tr key={r.id} className="border-t border-border-subtle">
              <td className="px-2 py-1"><span className="text-bloomberg">{r.symbol}</span> <span className="font-sans text-text-tertiary">#{r.id} {r.analyst}</span></td>
              <td className={cn('font-sans', r.status === 'rejected' ? 'text-red' : r.open ? 'text-green' : 'text-text-tertiary')}>{r.status} {r.decided_at}{r.status === 'closed' && r.end ? ` → ${r.end}` : ''}</td>
              {r.measurable ? <>
                <td className="font-sans">{r.direction}{r.days != null ? ` · ${r.days}d` : ''}</td>
                <td className={cn('text-right', tone(r.return))}>{pc(r.return)}</td><td className="text-right">{pc(r.benchmark_return)}</td>
                <td className={cn('text-right', tone(r.signed_excess))}>{pc(r.signed_excess)}</td>
                <td className="pl-2 font-sans text-2xs">{r.reached_base ? `base ${r.reached_base}` : 'base not reached'}{r.reached_best ? ` · best ${r.reached_best}` : ''}{r.broke_worst ? <span className="text-red"> · worst broken {r.broke_worst}</span> : ''}</td>
                <td className="pr-2 font-sans text-2xs">{r.matured ? `nearest ${r.outcome}${r.brier != null ? ` · Brier ${fixedDp(r.brier, 2)}` : ''}` : 'horizon not reached'}</td>
              </> : <td colSpan={6} className="font-sans text-text-tertiary">{r.reason}</td>}
            </tr>)}</tbody>
          </table>
        </div>
        {Object.keys(d.errors).length > 0 && <div className="text-2xs text-amber">Unavailable: {Object.entries(d.errors).map(([k, e]) => `${k} (${e})`).join('; ')}</div>}
        <div className="text-2xs text-text-tertiary">{d.benchmark_label ? `Benchmark: ${d.benchmark_label}, in ${d.base_currency}. ` : ''}{d.method}</div>
      </div>)}
    </section>
  );
}
