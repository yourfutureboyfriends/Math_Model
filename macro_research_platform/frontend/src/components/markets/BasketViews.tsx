// BSKT — custom baskets: build a basket of any Yahoo-listed instruments (equal, custom or inverse-volatility weights,
// shorts allowed, rebalanced monthly / quarterly or left to drift), run it as a total-return index against a benchmark,
// and see what drove it (contribution and risk by member, correlations). Baskets are saved inside the current fund and
// can be discussed there. API: /api/v1/baskets (api/baskets.py, api/marketdata/basket_index.py).
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Download, Plus, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { EChart } from '@/components/charts/EChart';
import { axisStyle, color, useChartTheme } from '../charts/EChart.lib';
import { call } from './MyTools.lib';
import { goMarkets } from '@/lib/marketsRoute';
import { ErrorBox, Loading, Panel } from './shared';
import { TeamThreads } from './TeamViews';
import { useSort } from './useSort';
import {
  type BasketDefinition, type BasketResult, EMPTY_DEF, type Rebalance, type SavedBasket, type Weighting,
  boundedNumber, corrBg, definitionProblem, formatMembers, parseMembers, seriesCsv, weightSum,
} from './BasketViews.lib';

const inp = 'bg-surface-2 border border-border px-2 py-1 text-xs text-text-primary outline-none focus:border-bloomberg';
const btn = 'px-2 py-1 text-[11px] border border-border text-text-secondary hover:text-text-primary disabled:opacity-40';
const pc = (v: number | null | undefined, dp = 1) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`);
const wt = (v: number | null | undefined) => (v == null ? '—' : `${fixedDp(v * 100, 1)}%`);
const num = (v: number | null | undefined, dp = 2) => (v == null ? '—' : fixedDp(v, dp));
const tone = (v: number | null | undefined) => (v == null ? '' : v > 0 ? 'text-up' : v < 0 ? 'text-down' : '');
const PERIODS = ['1y', '2y', '3y', '5y', '10y'] as const;

interface Form { name: string; text: string; weighting: Weighting; rebalance: Rebalance; currency: 'usd' | 'local'; benchmark: string; note: string; cost: string; wht: string }
const blank: Form = { name: '', text: '', weighting: 'equal', rebalance: 'quarterly', currency: 'usd', benchmark: 'SPY', note: '', cost: '', wht: '' };
const fromSaved = (b: SavedBasket): Form => ({ name: b.name, text: formatMembers(b.definition.members), weighting: b.definition.weighting,
  rebalance: b.definition.rebalance, currency: b.definition.currency, benchmark: b.definition.benchmark, note: b.note,
  cost: b.definition.cost_bps ? String(b.definition.cost_bps) : '', wht: b.definition.withholding ? String(+(b.definition.withholding * 100).toPrecision(6)) : '' });

function Stat({ label, value, sub, cls }: { label: string; value: React.ReactNode; sub?: React.ReactNode; cls?: string }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className={cn('text-lg font-mono text-text-primary', cls)}>{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

function IndexChart({ r }: { r: BasketResult }) {
  const t = useChartTheme();
  const option = useMemo(() => {
    const ax = axisStyle(t);
    const accent = color('rgb(var(--c-bloomberg))', t.accent);
    const hasB = r.series.some((p) => p.benchmark != null);
    return {
      legend: { top: 0, left: 0 }, toolbox: { show: false },
      grid: { left: 8, right: 16, top: 28, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => fixedDp(v, 2) },
      xAxis: { type: 'time', ...ax, splitLine: { show: false }, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, hideOverlap: true } },
      yAxis: { type: 'value', scale: true, ...ax, axisLabel: { ...ax.axisLabel, fontFamily: t.mono } },
      series: [
        { name: r.basket?.name || 'Basket', type: 'line', showSymbol: false, data: r.series.map((p) => [p.date, p.level]), lineStyle: { color: accent, width: 2 }, itemStyle: { color: accent } },
        ...(hasB ? [{ name: r.definition.benchmark, type: 'line', showSymbol: false, data: r.series.map((p) => [p.date, p.benchmark]),
          lineStyle: { color: t.mutedText, width: 1.3, type: 'dashed' }, itemStyle: { color: t.mutedText } }] : []),
      ],
    };
  }, [r, t]);
  return <EChart option={option} height={300} ariaLabel={`Basket index against ${r.definition.benchmark || 'no benchmark'}, both starting at 100`} />;
}

function Results({ r }: { r: BasketResult }) {
  const { rows, th } = useSort(r.members, { key: 'contribution', dir: -1 });
  const s = r.stats;
  const download = () => {
    const url = URL.createObjectURL(new Blob([seriesCsv(r)], { type: 'text/csv' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `${(r.basket?.name || 'basket').replace(/\W+/g, '_')}_${r.period}.csv` });
    a.click(); URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Index level" value={num(r.level)} sub={`base 100 on ${r.start} · as of ${r.as_of}${r.stale ? ' · refreshing' : ''}`} />
        <Stat label="Return" value={pc(s.total_return)} cls={tone(s.total_return)}
          sub={s.benchmark_return != null ? `${r.definition.benchmark} ${pc(s.benchmark_return)} · excess ${pc(s.excess_return)}` : 'no benchmark'} />
        <Stat label="Annual return / vol" value={`${pc(s.annual_return)} / ${wt(s.annual_vol)}`} sub={`return ÷ vol ${num(s.return_to_vol)} · max drawdown ${pc(s.max_drawdown)}`} />
        <Stat label={`Against ${r.definition.benchmark || 'benchmark'}`} value={`β ${num(s.beta)}`} sub={`correlation ${num(s.correlation)} · tracking error ${wt(s.tracking_error)}`} />
      </div>
      <div className="flex flex-wrap gap-3 text-[11px] font-mono">
        {(['1d', '1m', '3m', 'ytd', '1y'] as const).map((k) => <span key={k}><span className="text-text-tertiary uppercase mr-1">{k}</span><span className={tone(r.windows[k])}>{pc(r.windows[k])}</span></span>)}
      </div>
      <Panel title="Index against the benchmark (both from 100)" right={<button type="button" className={btn} onClick={download} title="Download the index as CSV"><Download className="inline w-3 h-3 mr-1" />CSV</button>}>
        <IndexChart r={r} />
        <div className="text-[10px] text-text-tertiary mt-1">{r.method} {r.rebalances.length > 1 ? `${r.rebalances.length - 1} rebalances.` : 'No rebalances.'}{r.fx.length ? ` FX: ${r.fx.join(', ')}.` : ''}
          {r.costs && r.costs.rebalances > 0 && ` Turnover ${wt(r.costs.turnover_per_year)} a year${r.costs.bps ? `; costs took ${pc(-r.costs.drag, 2)} of the start level` : ''}.`}</div>
      </Panel>
      {r.notes.length > 0 && <ul className="text-[11px] text-amber list-disc pl-4">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      <Panel title={`What drove it (${r.members.length} members)`}>
        <div className="overflow-x-auto"><table className="w-full text-[11px] font-mono">
          <thead className="text-text-tertiary"><tr>
            {th('symbol', 'Member', 'text-left', false)}{th('currency', 'Ccy', 'text-left', false)}{th('target_weight', 'Target', 'text-right')}
            {th('current_weight', 'Now', 'text-right')}{th('return', 'Return', 'text-right')}{th('contribution', 'Contribution', 'text-right')}
            {th('contribution_3m', 'Contrib. 3m', 'text-right')}{th('risk_contribution', 'Share of risk', 'text-right')}
          </tr></thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.symbol} className="border-t border-border/50">
                <td className="py-0.5"><a className="text-bloomberg hover:underline" href={`#mkt/des/${encodeURIComponent(m.symbol)}`}>{m.symbol}</a>
                  {m.since > r.start && <span className="text-text-tertiary"> · since {m.since}</span>}</td>
                <td title={m.currency_assumed ? 'Currency not recognised from the symbol; treated as dollars' : undefined}>{m.currency}{m.currency_assumed ? '?' : ''}</td>
                <td className="text-right">{wt(m.target_weight)}</td><td className="text-right">{wt(m.current_weight)}</td>
                <td className={cn('text-right', tone(m.return))}>{pc(m.return)}</td>
                <td className={cn('text-right', tone(m.contribution))}>{pc(m.contribution, 2)}</td>
                <td className={cn('text-right', tone(m.contribution_3m))}>{pc(m.contribution_3m, 2)}</td>
                <td className="text-right">{wt(m.risk_contribution)}</td>
              </tr>))}
            {(Math.abs(r.cash.weight) > 1e-6 || !!r.costs?.points) && <tr className="border-t border-border/50 text-text-tertiary"><td>{r.costs?.points ? 'Cash and costs' : 'Cash'}</td><td /><td /><td className="text-right">{wt(r.cash.weight)}</td><td />
              <td className="text-right">{pc(r.cash.contribution, 2)}</td><td /><td /></tr>}
          </tbody>
        </table></div>
        <div className="text-[10px] text-text-tertiary mt-1">Target = weights set at the latest rebalance; Now = after drift since. Contributions are in points of the starting level and add up to the index return. Share of risk uses today&apos;s weights and a year of daily returns.</div>
      </Panel>
      {r.correlation && r.correlation.symbols.length > 1 && <Panel title="Correlation of daily returns (last year)">
        <div className="overflow-x-auto"><table className="text-[10px] font-mono">
          <thead><tr><th />{r.correlation.symbols.map((s) => <th key={s} className="px-1 font-normal text-text-tertiary">{s}</th>)}</tr></thead>
          <tbody>{r.correlation.matrix.map((row, i) => <tr key={i}><th className="pr-2 text-left font-normal text-text-tertiary">{r.correlation!.symbols[i]}</th>
            {row.map((v, j) => <td key={j} className="px-1 text-center text-text-primary" style={{ background: i === j ? undefined : corrBg(v) }}>{i === j ? '·' : fixedDp(v, 2)}</td>)}</tr>)}</tbody>
        </table></div>
      </Panel>}
    </div>
  );
}

/** Chart a saved basket like any symbol (GP, HP) and set an alert on it. */
function BasketTools({ b }: { b: SavedBasket }) {
  const [metric, setMetric] = useState<'day' | '1m' | 'dd'>('dd');
  const [kind, setKind] = useState<'field_below' | 'field_above'>('field_below');
  const [level, setLevel] = useState('-10');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const sym = `BSKT-${b.id}`;
  const add = async () => {
    setMsg(null); setErr(null);
    const v = Number(level);
    if (!Number.isFinite(v)) { setErr('Enter a level in %.'); return; }
    try { await call(`/api/v1/baskets/${b.id}/alert`, 'POST', { metric, kind, value: v }); setMsg('Alert set — see ALRT.'); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <Panel title={`Use ${b.name} elsewhere`}>
      <div className="flex flex-wrap items-center gap-1 text-[11px]">
        <span className="text-text-tertiary">Symbol <span className="font-mono text-text-primary">{sym}</span> in this fund:</span>
        <button type="button" className={btn} onClick={() => goMarkets('GP', sym)}>Chart</button>
        <button type="button" className={btn} onClick={() => goMarkets('HP', sym)}>Price table</button>
        <span className="text-text-tertiary ml-2">Alert when</span>
        <select aria-label="Alert measure" value={metric} onChange={(e) => setMetric(e.target.value as typeof metric)} className={inp}>
          <option value="dd">drawdown from 1-year high</option><option value="day">day change</option><option value="1m">1-month return</option></select>
        <select aria-label="Alert direction" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} className={inp}>
          <option value="field_below">falls to</option><option value="field_above">rises to</option></select>
        <input aria-label="Alert level in percent" value={level} onChange={(e) => setLevel(e.target.value)} className={cn(inp, 'w-16 font-mono')} />%
        <button type="button" className={btn} onClick={() => void add()}>Set alert</button>
        {msg && <span className="text-up">{msg}</span>}{err && <span className="text-down">{err}</span>}
      </div>
    </Panel>
  );
}

export function BasketView() {
  const [list, setList] = useState<SavedBasket[] | null>(null);
  const [listErr, setListErr] = useState<string | null>(null);
  const [sel, setSel] = useState<SavedBasket | null>(null);
  const [f, setF] = useState<Form>(blank);
  const [period, setPeriod] = useState<string>('3y');
  const [res, setRes] = useState<BasketResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(() => call('/api/v1/baskets').then((j) => { setList(j.baskets); setListErr(null); return j.baskets as SavedBasket[]; })
    .catch((e: Error) => { setListErr(e.message); return [] as SavedBasket[]; }), []);
  useEffect(() => { void load(); }, [load]);

  const parsed = useMemo(() => parseMembers(f.text), [f.text]);
  const cost = boundedNumber(f.cost, 0, 200), wht = boundedNumber(f.wht, 0, 50);
  const defn: BasketDefinition = { ...EMPTY_DEF, members: parsed.members, weighting: f.weighting, rebalance: f.rebalance, currency: f.currency, benchmark: f.benchmark.trim().toUpperCase(),
    ...(cost ? { cost_bps: cost } : {}), ...(wht ? { withholding: wht / 100 } : {}) };
  const problem = parsed.errors.length ? `Can't read: ${parsed.errors.join(', ')}` : f.cost.trim() && cost == null ? 'Trading cost is 0–200 bp.'
    : f.wht.trim() && wht == null ? 'Dividend withholding is 0–50%.' : definitionProblem(defn);
  const dirty = !sel || JSON.stringify(fromSaved(sel)) !== JSON.stringify(f);
  const total = weightSum(parsed.members);

  const run = async (b: SavedBasket | null, p: string, d: BasketDefinition, unsaved: boolean) => {
    setBusy(true); setErr(null);
    try {
      const r = (unsaved || !b ? await call('/api/v1/baskets/preview', 'POST', { definition: d, period: p })
        : await call(`/api/v1/baskets/${b.id}/index?period=${p}`)) as BasketResult;
      setRes(r);
    } catch (e) { setErr((e as Error).message); setRes(null); } finally { setBusy(false); }
  };

  const open = (b: SavedBasket) => { setSel(b); setF(fromSaved(b)); setMsg(null); void run(b, period, b.definition, false); };
  const fresh = () => { setSel(null); setF(blank); setRes(null); setErr(null); setMsg(null); };

  const save = async (asCopy: boolean) => {
    setErr(null); setMsg(null);
    const body = { name: f.name.trim(), definition: defn, note: f.note };
    try {
      const b = (sel && sel.mine && !asCopy ? await call(`/api/v1/baskets/${sel.id}`, 'PUT', body) : await call('/api/v1/baskets', 'POST', body)) as SavedBasket;
      await load(); setSel(b); setF(fromSaved(b)); setMsg(`Saved ${b.name} in this fund.`);
    } catch (e) { setErr((e as Error).message); }
  };
  const remove = async () => {
    if (!sel || !window.confirm(`Delete the basket ${sel.name} for everyone in this fund?`)) return;
    try { await call(`/api/v1/baskets/${sel.id}`, 'DELETE'); await load(); fresh(); setMsg('Deleted.'); } catch (e) { setErr((e as Error).message); }
  };
  const setP = (p: string) => { setPeriod(p); if (res ?? sel) void run(sel, p, defn, dirty); };
  const sel_ = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[260px_1fr] gap-3">
      <div className="space-y-3">
        <Panel title="This fund's baskets" right={<button type="button" className={btn} onClick={fresh}><Plus className="inline w-3 h-3 mr-0.5" />New</button>}>
          {listErr && <ErrorBox msg={listErr} />}
          {!list && !listErr && <Loading label="Loading baskets…" />}
          {list && list.length === 0 && <div className="text-[11px] text-text-tertiary">No baskets yet. Type some members and save one — everyone in this fund will see it.</div>}
          <ul className="text-[11px]">{list?.map((b) => (
            <li key={b.id}><button type="button" onClick={() => open(b)} aria-current={sel?.id === b.id}
              className={cn('w-full text-left px-1 py-0.5 hover:bg-surface-2', sel?.id === b.id && 'text-bloomberg')}>
              {b.name} <span className="text-text-tertiary">· {b.definition.members.length} · {b.mine ? 'yours' : b.owner}</span></button></li>))}</ul>
        </Panel>
        <Panel title={sel ? (dirty ? `${sel.name} (edited)` : sel.name) : 'New basket'}>
          <div className="space-y-2 text-[11px]">
            <input aria-label="Basket name" placeholder="Name" value={f.name} onChange={sel_('name')} className={cn(inp, 'w-full')} maxLength={60} />
            <textarea aria-label="Members" value={f.text} onChange={sel_('text')} rows={8} className={cn(inp, 'w-full font-mono')}
              placeholder={'One per line, weight in % optional:\nAAPL 30\nMSFT 30\n0700.HK 20\nASML.AS 20\nTSLA -10   (a short)'} />
            <div className="text-[10px] text-text-tertiary">{parsed.members.length} members{total != null ? ` · weights sum to ${total}%` : ''}</div>
            <div className="grid grid-cols-2 gap-1">
              <label className="text-text-tertiary">Weights<select aria-label="Weighting" value={f.weighting} onChange={sel_('weighting')} className={cn(inp, 'w-full')}>
                <option value="equal">Equal</option><option value="custom">As entered</option><option value="inverse_vol">Inverse volatility</option><option value="market_cap">Market value</option></select></label>
              <label className="text-text-tertiary">Rebalance<select aria-label="Rebalance" value={f.rebalance} onChange={sel_('rebalance')} className={cn(inp, 'w-full')}>
                <option value="quarterly">Quarterly</option><option value="monthly">Monthly</option><option value="none">Never (drift)</option></select></label>
              <label className="text-text-tertiary">Currency<select aria-label="Currency" value={f.currency} onChange={sel_('currency')} className={cn(inp, 'w-full')}>
                <option value="usd">US dollars</option><option value="local">Local (hedged)</option></select></label>
              <label className="text-text-tertiary">Benchmark<input aria-label="Benchmark" value={f.benchmark} onChange={sel_('benchmark')} className={cn(inp, 'w-full font-mono')} placeholder="SPY" /></label>
              <label className="text-text-tertiary" title="Charged on what each rebalance buys and sells (not the first purchase)">Trading cost, bp<input aria-label="Trading cost in basis points" inputMode="decimal" value={f.cost} onChange={sel_('cost')} className={cn(inp, 'w-full font-mono')} placeholder="0" /></label>
              <label className="text-text-tertiary" title="Share of every dividend lost to tax before it is reinvested">Dividend withholding, %<input aria-label="Dividend withholding in percent" inputMode="decimal" value={f.wht} onChange={sel_('wht')} className={cn(inp, 'w-full font-mono')} placeholder="0" /></label>
            </div>
            <input aria-label="Note" placeholder="Note (optional): what the basket is for" value={f.note} onChange={sel_('note')} className={cn(inp, 'w-full')} maxLength={1000} />
            {problem && parsed.members.length > 0 && <div className="text-amber">{problem}</div>}
            <div className="flex flex-wrap gap-1">
              <button type="button" className={cn(btn, 'border-bloomberg text-bloomberg')} disabled={!!problem || busy} onClick={() => void run(sel, period, defn, dirty)}>{busy ? 'Running…' : 'Run'}</button>
              <button type="button" className={btn} disabled={!!problem || !f.name.trim() || (sel ? (sel.mine ? !dirty : f.name.trim().toLowerCase() === sel.name.toLowerCase()) : false)}
                onClick={() => void save(false)} title={sel && !sel.mine ? `Only ${sel.owner} can change this basket — rename it to save your own copy` : undefined}>{sel?.mine ? 'Save changes' : sel ? 'Save a copy' : 'Save'}</button>
              {sel?.mine && <button type="button" className={btn} disabled={!!problem || !f.name.trim() || f.name.trim().toLowerCase() === sel.name.toLowerCase()} onClick={() => void save(true)}
                title="Give it a new name first">Save as new</button>}
              {sel?.mine && <button type="button" className={btn} onClick={() => void remove()} aria-label="Delete basket"><Trash2 className="inline w-3 h-3" /></button>}
            </div>
            {msg && <div className="text-up">{msg}</div>}
            {sel && <div className="text-[10px] text-text-tertiary">by {sel.owner} · updated {sel.updated_at.slice(0, 10)}{sel.note ? ` · ${sel.note}` : ''}</div>}
          </div>
        </Panel>
      </div>
      <div className="space-y-3 min-w-0">
        <div className="flex gap-1 items-center text-[11px]"><span className="text-text-tertiary mr-1">Period</span>
          {PERIODS.map((p) => <button key={p} type="button" aria-pressed={period === p} onClick={() => setP(p)}
            className={cn('px-2 py-0.5 border', period === p ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{p}</button>)}</div>
        {err && <ErrorBox msg={err} />}
        {busy && !res && <Loading label="Reading prices and running the index…" />}
        {res && <Results r={res} />}
        {!res && !busy && !err && <div className="text-[11px] text-text-tertiary border border-border p-3">Pick a basket on the left, or type members and press Run. Any Yahoo symbol works:
          US stocks and ETFs, other listings with their suffix (0700.HK, 7203.T, ASML.AS), futures (CL=F), currencies (EURUSD=X), crypto (BTC-USD).</div>}
        {sel && <BasketTools b={sel} />}
        {sel && <TeamThreads target={`basket:${sel.id}`} title={`Discussion of ${sel.name}`} />}
      </div>
    </div>
  );
}
