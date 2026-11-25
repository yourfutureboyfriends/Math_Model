// CSNT — earnings-call sentiment: management tone on each call (prepared remarks and answers), the analysts' tone,
// change against the company's own history, guidance language, the sentences behind the score, words used more than
// before, the share price's move after each call, and a side-by-side for peers. Data: /api/v1/mkt/csnt (call_sentiment.py).
import { useMemo, useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EChart } from '@/components/charts/EChart';
import { axisStyle, color, useChartTheme } from '../charts/EChart.lib';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { type CsntResponse, type Driver, type PeerRow, guidanceText, peerList, quarterLabel, zWords } from './CallSentimentViews.lib';

const t2 = (v: number | null | undefined) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v, 2)}`);
const pc = (v: number | null | undefined) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v * 100, 1)}%`);
const n1 = (v: number | null | undefined) => (v == null ? '—' : fixedDp(v, 1));
const tone = (v: number | null | undefined) => (v == null ? '' : v > 0 ? 'text-up' : v < 0 ? 'text-down' : '');

function Stat({ label, value, sub, cls }: { label: string; value: React.ReactNode; sub?: React.ReactNode; cls?: string }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className={cn('text-lg font-mono text-text-primary', cls)}>{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

function ToneChart({ d }: { d: CsntResponse }) {
  const t = useChartTheme();
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const calls = [...d.calls].reverse();
    const accent = color('rgb(var(--c-bloomberg))', t.accent);
    const line = (name: string, vals: (number | null)[], c: string, dashed = false) => ({ name, type: 'line', data: vals, connectNulls: false, symbolSize: 5,
      lineStyle: { color: c, width: dashed ? 1.3 : 2, type: dashed ? 'dashed' : 'solid' }, itemStyle: { color: c } });
    return {
      legend: { top: 0, left: 0 }, toolbox: { show: false },
      grid: { left: 8, right: 16, top: 28, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', valueFormatter: (v: number | null) => (v == null ? '—' : fixedDp(v, 2)) },
      xAxis: { type: 'category', data: calls.map(quarterLabel), ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, hideOverlap: true } },
      yAxis: { type: 'value', min: -1, max: 1, ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono } },
      series: [
        line('Management', calls.map((c) => c.management.tone), accent),
        line('Prepared remarks', calls.map((c) => c.prepared.tone), color('rgb(var(--c-blue))', '#3987e5'), true),
        line('Answers', calls.map((c) => c.answers.tone), t.series[2] ?? t.mutedText, true),
        line('Analyst questions', calls.map((c) => c.questions.tone), t.mutedText, true),
      ],
    };
  }, [d, t]);
  return <EChart option={option} height={260} ariaLabel={`${d.symbol} earnings-call tone by quarter, −1 to +1`} />;
}

function Drivers({ title, rows }: { title: string; rows: Driver[] }) {
  if (!rows.length) return null;
  return <div><div className="text-[10px] uppercase tracking-wide text-text-tertiary mb-1">{title}</div>
    <ul className="space-y-1">{rows.map((r, i) => <li key={i} className="text-[11px]"><span className="text-text-tertiary">{r.speaker}: </span>
      <span className="text-text-primary">{r.text}</span> <span className={cn('font-mono', tone(r.net))}>({r.net > 0 ? '+' : ''}{r.net})</span></li>)}</ul></div>;
}

function Peers({ initial }: { initial: string }) {
  const [text, setText] = useState(initial);
  const [q, setQ] = useState<string | null>(null);
  const { data, error, loading } = useJSON<{ rows: PeerRow[] }>(q ? `/api/v1/mkt/csnt/peers?symbols=${encodeURIComponent(q)}` : null);
  const list = peerList(text);
  return (
    <Panel title="Compare the latest calls">
      <form className="flex gap-1 mb-2" onSubmit={(e) => { e.preventDefault(); if (list.length) setQ(list.join(',')); }}>
        <input aria-label="Companies to compare" value={text} onChange={(e) => setText(e.target.value)} placeholder="AAPL, MSFT, GOOGL"
          className="flex-1 bg-surface-2 border border-border px-2 py-1 text-xs font-mono text-text-primary outline-none focus:border-bloomberg" />
        <button type="submit" disabled={!list.length} className="px-2 py-1 text-[11px] border border-bloomberg text-bloomberg disabled:opacity-40">Compare</button>
      </form>
      {loading && <Loading label="Scoring each company's calls (about 5 s a company the first time)…" />}
      {error && <ErrorBox msg={error} />}
      {data && <div className="overflow-x-auto"><table className="w-full text-[11px] font-mono">
        <thead className="text-text-tertiary"><tr><th className="text-left font-normal">Company</th><th className="text-left font-normal">Call</th>
          <th className="text-right font-normal">Tone</th><th className="text-right font-normal">Change</th><th className="text-right font-normal">vs own history</th>
          <th className="text-right font-normal">Uncert. /1k</th><th className="text-right font-normal">Analysts</th><th className="text-right font-normal">Next day vs SPY</th></tr></thead>
        <tbody>{data.rows.map((r) => r.error
          ? <tr key={r.symbol} className="border-t border-border/50"><td>{r.symbol}</td><td colSpan={7} className="text-text-tertiary">{r.error}</td></tr>
          : <tr key={r.symbol} className="border-t border-border/50"><td><a className="text-bloomberg hover:underline" href={`#mkt/csnt/${encodeURIComponent(r.symbol)}`}>{r.symbol}</a></td>
            <td>{r.quarter ?? r.date?.slice(0, 10)}</td><td className="text-right">{t2(r.tone)}</td><td className={cn('text-right', tone(r.tone_change))}>{t2(r.tone_change)}</td>
            <td className={cn('text-right', tone(r.tone_z))}>{r.tone_z == null ? '—' : `z ${t2(r.tone_z)}`}</td><td className="text-right">{n1(r.uncertainty_per_1k)}</td>
            <td className="text-right">{t2(r.analyst_tone)}</td><td className={cn('text-right', tone(r.reaction_day1))}>{pc(r.reaction_day1)}</td></tr>)}</tbody>
      </table></div>}
    </Panel>
  );
}

export function CallSentimentView({ symbol }: { symbol: string }) {
  const { data: d, error, loading } = useJSON<CsntResponse>(`/api/v1/mkt/csnt/${encodeURIComponent(symbol)}`);
  if (loading && !d) return <Loading label="Reading and scoring up to 12 earnings calls (the first time takes a few seconds)…" />;
  if (error && !d) return <ErrorBox msg={error} />;
  if (!d) return null;
  const L = d.latest;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label={`Management tone · ${quarterLabel(L)}`} value={t2(L.management.tone)} sub={`${L.date.slice(0, 10)} · ${zWords(L.tone_z)}${L.tone_z != null ? ` (z ${t2(L.tone_z)})` : ''}`} />
        <Stat label="Change from the previous call" value={t2(L.tone_change)} cls={tone(L.tone_change)}
          sub={`answers ${t2(L.answers.tone)} vs prepared ${t2(L.prepared.tone)}`} />
        <Stat label="Analyst questions" value={t2(L.questions.tone)} sub={`${L.analysts} analysts · uncertainty ${n1(L.management.uncertainty_per_1k)} per 1,000 words`} />
        <Stat label="Share price after the call" value={pc(L.reaction?.day1)} cls={tone(L.reaction?.day1)} sub={`next day vs SPY · 5 days ${pc(L.reaction?.day5)}`} />
      </div>
      {d.gaps.length > 0 && <div className="text-[11px] text-amber">Calls missing from the dataset: {d.gaps.map((g) => `${g.from} → ${g.to}`).join('; ')}. Changes across a gap compare calls further apart than a quarter.</div>}
      <Panel title="Tone on each call (−1 all negative words … +1 all positive)">
        <ToneChart d={d} />
        <div className="text-[10px] text-text-tertiary mt-1">{d.method}</div>
      </Panel>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="What drove the latest score">
          <div className="space-y-3"><Drivers title="Most positive (management)" rows={L.drivers.positive} /><Drivers title="Most negative (management)" rows={L.drivers.negative} />
            <Drivers title="Most negative (analysts)" rows={L.analyst_drivers.negative} /></div>
        </Panel>
        <div className="space-y-3">
          <Panel title="Said more than on the previous four calls">
            {L.rising.length ? <div className="flex flex-wrap gap-1">{L.rising.map((r) => (
              <a key={r.term} href={`#mkt/tran/${encodeURIComponent(d.symbol)}`} title={`${r.mentions} mentions · ${fixedDp(r.per_10k, 1)} per 10,000 words, was ${fixedDp(r.per_10k_before, 1)} — search it in TRAN`}
                className="px-1.5 py-0.5 border border-border text-[11px] text-text-primary hover:border-bloomberg">{r.term} <span className="text-text-tertiary font-mono">×{fixedDp(r.lift, 1)}</span></a>))}</div>
              : <div className="text-[11px] text-text-tertiary">Not enough earlier calls to compare.</div>}
          </Panel>
          <Panel title={`Guidance language: ${guidanceText(L.guidance_detail.counts)}`}>
            {L.guidance_detail.examples.length ? <ul className="space-y-1">{L.guidance_detail.examples.map((g, i) => <li key={i} className="text-[11px]">
              <span className="text-bloomberg">{g.direction}</span> <span className="text-text-tertiary">{g.speaker}:</span> {g.text}</li>)}</ul>
              : <div className="text-[11px] text-text-tertiary">No sentence pairs guidance or outlook with a direction word.</div>}
          </Panel>
        </div>
      </div>
      <Panel title={`Every call (${d.calls.length})`}>
        <div className="overflow-x-auto"><table className="w-full text-[11px] font-mono">
          <thead className="text-text-tertiary"><tr><th className="text-left font-normal">Call</th><th className="text-left font-normal">Date</th>
            <th className="text-right font-normal">Mgmt tone</th><th className="text-right font-normal">Change</th><th className="text-right font-normal">z</th>
            <th className="text-right font-normal">Prepared</th><th className="text-right font-normal">Answers</th><th className="text-right font-normal">Analysts</th>
            <th className="text-right font-normal">Uncert. /1k</th><th className="text-left font-normal pl-2">Guidance</th><th className="text-right font-normal">Day 1</th><th className="text-right font-normal">Day 5</th></tr></thead>
          <tbody>{d.calls.map((c) => <tr key={c.id} className="border-t border-border/50">
            <td>{quarterLabel(c)}</td><td>{c.date.slice(0, 10)}</td><td className="text-right">{t2(c.management.tone)}</td>
            <td className={cn('text-right', tone(c.tone_change))}>{t2(c.tone_change)}</td><td className="text-right">{t2(c.tone_z)}</td>
            <td className="text-right">{t2(c.prepared.tone)}</td><td className="text-right">{t2(c.answers.tone)}</td><td className="text-right">{t2(c.questions.tone)}</td>
            <td className="text-right">{n1(c.management.uncertainty_per_1k)}</td><td className="pl-2">{guidanceText(c.guidance)}</td>
            <td className={cn('text-right', tone(c.reaction?.day1))}>{pc(c.reaction?.day1)}</td><td className={cn('text-right', tone(c.reaction?.day5))}>{pc(c.reaction?.day5)}</td></tr>)}</tbody>
        </table></div>
        <div className="text-[10px] text-text-tertiary mt-1">{d.tone_vs_reaction.correlation != null ? `Tone change vs next-day move: correlation ${t2(d.tone_vs_reaction.correlation)}. ` : ''}{d.tone_vs_reaction.note} {d.source}</div>
      </Panel>
      <Peers initial={d.symbol} />
    </div>
  );
}
