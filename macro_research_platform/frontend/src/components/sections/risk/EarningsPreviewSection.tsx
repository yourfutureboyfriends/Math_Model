/**
 * Earnings Preview — before a company reports: the bar (consensus EPS and revenue, how it has been revised, how often the
 * company beats and how the stock took it), the move the options market prices against the usual reaction, and the
 * fund's position and pitch. The fund writes its call (beat / in line / miss, its own numbers, what to watch, the plan
 * for the position); saving freezes the consensus, the call locks on the report date and is scored after it.
 * Backend: /api/v1/earnings-preview/* (api/earnings_preview.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { num, pct, signedPct } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { money } from './PnlExplain.lib';
import { type BookResponse, type CallsResponse, PLAN_LABEL, type Plan, type Preview, VIEW_LABEL, type View, big, callFor,
  parseWatch } from './EarningsPreview.lib';

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const box = 'bg-surface-1 border border-border p-2';
const label = 'text-2xs uppercase tracking-wider text-text-tertiary';
const BAR_TONE = { high: 'text-red', normal: 'text-text-primary', low: 'text-green' } as const;
const BAR_TEXT = { high: 'High bar', normal: 'Normal bar', low: 'Low bar' } as const;
const EMPTY = { view: 'inline' as View, plan: 'hold' as Plan, our_eps: '', our_revenue: '', watch: '', plan_note: '' };

export function EarningsPreviewSection() {
  const [days, setDays] = useState(45);
  const [bk, setBk] = useState<BookResponse | null>(null);
  const [bkErr, setBkErr] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [p, setP] = useState<Preview | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [calls, setCalls] = useState<CallsResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [bookTick, setBookTick] = useState(0);              // reload the reporting list after a save

  const loadCalls = useCallback(() => apiCall<CallsResponse>('/api/v1/earnings-preview/calls').then(setCalls).catch(() => undefined), []);
  useEffect(() => { void loadCalls(); }, [loadCalls]);
  useEffect(() => {
    setBk(null); setBkErr(null);
    apiCall<BookResponse>(`/api/v1/earnings-preview/book?days=${days}`).then(setBk).catch((e) => setBkErr(errorMessage(e)));
  }, [days, bookTick]);

  const open = async (sym: string) => {
    const s = sym.trim().toUpperCase();
    if (!s) return;
    setQ(s); setLoading(true); setErr(null); setMsg(null); setP(null);
    try {
      const r = await apiCall<Preview>(`/api/v1/earnings-preview/${encodeURIComponent(s)}`);
      setP(r);
      const c = callFor(r);
      setForm(c ? { view: c.view, plan: c.plan, our_eps: c.our_eps?.toString() ?? '', our_revenue: c.our_revenue != null ? String(c.our_revenue / 1e9) : '',
        watch: c.watch.join('\n'), plan_note: c.plan_note } : { ...EMPTY, plan: r.position ? 'hold' : 'no_position' });
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  };

  const save = async () => {
    if (!p?.report_date) return;
    setBusy(true); setErr(null); setMsg(null);
    try {
      await apiCall('/api/v1/earnings-preview', 'POST', { symbol: p.symbol, report_date: p.report_date, view: form.view, plan: form.plan,
        our_eps: form.our_eps.trim() ? Number(form.our_eps) : null, our_revenue: form.our_revenue.trim() ? Number(form.our_revenue) * 1e9 : null,
        watch: parseWatch(form.watch), plan_note: form.plan_note });
      await open(p.symbol); setMsg(`Call saved for ${p.symbol} on ${p.report_date}; consensus EPS ${num(p.consensus.eps)} frozen with it.`);
      void loadCalls(); setBookTick((n) => n + 1);
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };

  const score = async (id: number) => {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await apiCall<{ symbol: string; outcome: View; call_right: boolean }>(`/api/v1/earnings-preview/${id}/score`, 'POST', {});
      setMsg(`${r.symbol} reported ${r.outcome === 'inline' ? 'in line with' : `${r.outcome}`} consensus — the call was ${r.call_right ? 'right' : 'wrong'}.`);
      void loadCalls();
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };

  const c = p?.consensus;
  const t = p?.track_record;
  const mine = p ? callFor(p) : null;
  const needsEps = form.view !== 'inline' && !form.our_eps.trim();
  return (
    <section id="earnings-preview" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Earnings Preview</h2>
        <span className="text-2xs text-text-tertiary ml-2">What the market expects from the next report, and the fund&apos;s call on it</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}

      <div className="space-y-3">
        <div className={box}>
          <div className="flex items-center gap-2 mb-1"><span className={label}>Holdings reporting soon</span>
            {bk && bk.missing > 0 && <span className="text-2xs text-amber">{bk.missing} without a preview</span>}
            <div className="ml-auto flex gap-1 text-2xs">{[14, 45, 90].map((n) => <button key={n} type="button" aria-pressed={days === n} onClick={() => setDays(n)}
              className={cn('px-2 py-0.5 border', days === n ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{n} days</button>)}</div></div>
          {bkErr && <div className="text-xs text-red">{bkErr}</div>}
          {!bk && !bkErr && <div className="text-xs text-text-tertiary">Reading each holding&apos;s calendar and option prices…</div>}
          {bk && !bk.rows.length && <div className="text-xs text-text-tertiary">No holding reports in the next {bk.days} days.{bk.no_date.length ? ` No date yet for ${bk.no_date.join(', ')}.` : ''}</div>}
          {bk?.rows.map((r) => <button key={`${r.symbol}${r.date}`} type="button" onClick={() => void open(r.symbol)}
            className="w-full flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs text-left border-t border-border-subtle hover:bg-surface-2">
            <span className="w-24 text-text-tertiary">{r.date}</span><span className="w-16 font-mono text-bloomberg">{r.symbol}</span>
            <span className="w-28">options ±{pct(r.implied_move)}</span>
            <span className="w-36">at stake {r.at_stake != null ? `${money(r.at_stake).replace('+', '')} ${bk.base_currency}` : '—'}</span>
            {r.preview ? <span className="text-text-secondary">call: {VIEW_LABEL[r.preview.view]} · {PLAN_LABEL[r.preview.plan]} · {r.preview.author}</span>
              : <span className="text-amber">no preview written</span>}
          </button>)}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Company symbol" className={input} placeholder="Symbol, e.g. MSFT" value={q} onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') void open(q); }} />
          <button type="button" className={button} disabled={loading || !q.trim()} onClick={() => void open(q)}>Preview</button>
          {loading && <span className="text-xs text-text-tertiary">Reading consensus, past reports and option prices…</span>}
        </div>

        {p && c && t && <div className="space-y-3">
          <div className="flex flex-wrap items-baseline gap-3">
            <span className="text-lg font-mono text-text-primary">{p.symbol}</span>
            {p.report_date ? <span className="text-xs">reports {p.report_date} · in {p.days_to_report} days</span> : <span className="text-xs text-amber">No report date published yet</span>}
            {p.restricted && <span className="text-2xs px-1 border border-red/60 text-red">restricted — no trading</span>}
            <a className="text-2xs text-bloomberg ml-auto" href={`?mode=markets#mkt/ern/${encodeURIComponent(p.symbol)}`}>Full estimates (ERN)</a>
            <a className="text-2xs text-bloomberg" href={`?mode=markets#mkt/csnt/${encodeURIComponent(p.symbol)}`}>Last call&apos;s tone (CSNT)</a>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className={box}>
              <div className={label}>The bar</div>
              <div className={cn('text-xl font-mono', BAR_TONE[p.bar.level])}>{BAR_TEXT[p.bar.level]}</div>
              <ul className="text-2xs text-text-secondary list-disc ml-4">{p.bar.why.map((w) => <li key={w}>{w}</li>)}
                {!p.bar.why.length && <li>Nothing unusual in revisions or the beat history.</li>}</ul>
            </div>
            <div className={box}>
              <div className={label}>Consensus EPS (this quarter)</div>
              <div className="text-xl font-mono">{num(c.eps)} <span className="text-2xs text-text-tertiary">{c.currency ?? p.currency ?? ''}</span></div>
              <div className="text-2xs text-text-secondary">range {num(c.eps_low)}–{num(c.eps_high)} · {c.eps_analysts ?? '—'} analysts · {signedPct(c.eps_growth)} y/y</div>
              <div className="text-2xs text-text-secondary">revised {signedPct(c.drift_30d)} in 30 days, {signedPct(c.drift_90d)} in 90 · {c.revisions_up_30d ?? '—'} up / {c.revisions_down_30d ?? '—'} down</div>
            </div>
            <div className={box}>
              <div className={label}>Consensus revenue</div>
              <div className="text-xl font-mono">{big(c.revenue)}</div>
              <div className="text-2xs text-text-secondary">range {big(c.revenue_low)}–{big(c.revenue_high)} · {c.revenue_analysts ?? '—'} analysts · {signedPct(c.revenue_growth)} y/y</div>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className={box}>
              <div className={label}>Track record (last {t.sample} reports)</div>
              <div className="text-xs">beat {pct(t.beat_rate, 0)} of the time · average surprise {signedPct(t.avg_surprise_pct != null ? t.avg_surprise_pct / 100 : null)} · streak {t.beat_streak}</div>
              <div className="text-xs">typical move on the report ±{pct(t.avg_abs_reaction)} · fell after {t.fell_on_beat} of {t.beats_with_reaction} beats</div>
              <table className="w-full text-2xs mt-1"><thead><tr className="text-text-tertiary"><th className="text-left">report</th><th className="text-right">estimate</th>
                <th className="text-right">reported</th><th className="text-right">surprise</th><th className="text-right">2-day move</th></tr></thead>
                <tbody>{t.quarters.slice(0, 8).map((x) => <tr key={x.date}><td>{x.date}</td><td className="text-right">{num(x.eps_estimate)}</td>
                  <td className="text-right">{num(x.eps_reported)}</td>
                  <td className={cn('text-right', (x.surprise_pct ?? 0) > 0 ? 'text-green' : 'text-red')}>{signedPct(x.surprise_pct != null ? x.surprise_pct / 100 : null)}</td>
                  <td className={cn('text-right', (x.reaction ?? 0) >= 0 ? 'text-green' : 'text-red')}>{signedPct(x.reaction)}</td></tr>)}</tbody></table>
            </div>
            <div className="space-y-3">
              <div className={box}>
                <div className={label}>Options vs history</div>
                <div className="text-xs">options price ±{pct(p.options.implied_move)} · the stock usually moves ±{pct(p.options.typical_move)}
                  {p.options.ratio != null && <> · <span className={p.options.ratio > 1.2 ? 'text-amber' : ''}>{num(p.options.ratio)}× usual</span></>}</div>
                <div className="text-2xs text-text-tertiary">{p.options.basis}{p.options.expiries.length ? ` · expiries ${p.options.expiries.join(' / ')}` : ''}</div>
                {p.options.rough && <div className="text-2xs text-amber">Rough: {p.options.rough}.</div>}
              </div>
              <div className={box}>
                <div className={label}>The fund</div>
                {p.position ? <div className="text-xs">holds {p.position.quantity.toLocaleString('en-US')} · value {money(p.position.market_value)} · {pct(p.position.weight, 2)} of NAV
                  · at stake {money(p.position.at_stake).replace('+', '')}</div> : <div className="text-xs text-text-tertiary">No position.</div>}
                {p.pitch ? <div className="text-2xs text-text-secondary mt-1">Pitch #{p.pitch.id} ({p.pitch.status}): {p.pitch.thesis}</div>
                  : <div className="text-2xs text-text-tertiary">No pitch on the name.</div>}
              </div>
            </div>
          </div>

          {p.report_date && <div className={cn(box, 'space-y-2')}>
            <div className="flex items-baseline gap-2"><span className={label}>The fund&apos;s call</span>
              {mine && <span className="text-2xs text-text-tertiary">last saved by {mine.author} {mine.updated_at.slice(0, 10)} · consensus EPS frozen at {num(mine.consensus.eps ?? null)}</span>}</div>
            <div className="flex flex-wrap gap-2">
              <select aria-label="Our view" className={input} value={form.view} onChange={(e) => setForm({ ...form, view: e.target.value as View })}>
                {(Object.keys(VIEW_LABEL) as View[]).map((v) => <option key={v} value={v}>{VIEW_LABEL[v]}</option>)}</select>
              <input aria-label="Our EPS" className={cn(input, 'w-24')} inputMode="decimal" placeholder="Our EPS" value={form.our_eps} onChange={(e) => setForm({ ...form, our_eps: e.target.value })} />
              <input aria-label="Our revenue (billions)" className={cn(input, 'w-36')} inputMode="decimal" placeholder="Our revenue, bn" value={form.our_revenue} onChange={(e) => setForm({ ...form, our_revenue: e.target.value })} />
              <select aria-label="Plan" className={input} value={form.plan} onChange={(e) => setForm({ ...form, plan: e.target.value as Plan })}>
                {(Object.keys(PLAN_LABEL) as Plan[]).map((v) => <option key={v} value={v}>{PLAN_LABEL[v]}</option>)}</select>
            </div>
            <textarea aria-label="What to watch" className={cn(input, 'w-full')} rows={3} placeholder="What to watch, one per line (e.g. cloud growth, gross margin, guidance)" value={form.watch}
              onChange={(e) => setForm({ ...form, watch: e.target.value })} />
            <textarea aria-label="Plan note" className={cn(input, 'w-full')} rows={2} placeholder="The plan: what you'd do on a beat, a miss, a guide-down" value={form.plan_note}
              onChange={(e) => setForm({ ...form, plan_note: e.target.value })} />
            <div className="flex items-center gap-2">
              <button type="button" className={button} disabled={busy || needsEps} onClick={() => void save()}>{mine ? 'Update the call' : 'Save the call'}</button>
              <span className="text-2xs text-text-tertiary">{needsEps ? 'Give your EPS number for a beat or a miss. ' : ''}Saving freezes today&apos;s consensus; the call locks on the report date.</span>
            </div>
          </div>}
          <p className="text-2xs text-text-tertiary">{p.source} · {p.coverage_note} Reactions are the last close before the report date to the first close after it.</p>
        </div>}

        {calls && <div className={box}>
          <div className="flex items-baseline gap-2 mb-1"><span className={label}>The fund&apos;s calls</span>
            <span className="text-2xs text-text-secondary">{calls.record.calls ? `${calls.record.right} of ${calls.record.calls} right (${pct(calls.record.hit_rate, 0)})` : 'none scored yet'}
              {calls.record.by_author.map((a) => ` · ${a.author} ${a.right}/${a.calls}`).join('')}</span>
            {calls.due > 0 && <span className="text-2xs text-amber">{calls.due} to score</span>}</div>
          {!calls.previews.length && <div className="text-xs text-text-tertiary">No previews written yet.</div>}
          {calls.previews.map((x) => <div key={x.id} className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-xs border-t border-border-subtle">
            <span className="w-24 text-text-tertiary">{x.report_date}</span>
            <button type="button" className="w-16 font-mono text-bloomberg text-left" onClick={() => void open(x.symbol)}>{x.symbol}</button>
            <span>{VIEW_LABEL[x.view]} vs {num(x.consensus.eps ?? null)}{x.our_eps != null ? ` (ours ${num(x.our_eps)})` : ''} · {PLAN_LABEL[x.plan]} · {x.author}</span>
            {x.scored_at ? <span className={x.call_right ? 'text-green' : 'text-red'}>reported {num(x.reported_eps)} ({signedPct(x.surprise_pct != null ? x.surprise_pct / 100 : null)}) · {x.call_right ? 'right' : 'wrong'} · stock {signedPct(x.reaction)}</span>
              : x.locked ? <button type="button" className={cn(button, 'ml-auto')} disabled={busy} onClick={() => void score(x.id)}>Score</button>
                : <span className="text-text-tertiary">open until the report</span>}
          </div>)}
        </div>}
      </div>
    </section>
  );
}
