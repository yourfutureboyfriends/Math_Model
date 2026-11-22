// Brokerage-style instrument overview (DES): chart + order ticket, key statistics with a
// 52-week range bar, analyst consensus gauge, earnings card, similar stocks, news, about.
import { openOrderTicket } from '@/lib/openOrderTicket';
import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, ExternalLink } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Chart } from './TickerView';
import { Chg, Loading } from './shared';
import { fmtBig } from './shared.lib';
import { fmtPct } from './shared.lib';
import { fmtPrice } from './shared.lib';
import { useJSON } from './shared.lib';
import { apiError } from './shared.lib';
import { Gauge } from '@/components/charts/Gauge';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { CompanyNewsResponse, MarketQuote, ProfileResponse, QuoteSnapshot, QuotesResponse } from '@/types/markets/quote';
import type { AnrResponse, ErnResponse, RvResponse } from '@/types/markets/security';
import type { PortfolioPositionsResponse } from '@/types/markets/research';

const enc = encodeURIComponent;

function Card({ title, right, children, className }: { title: string; right?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn('bg-surface-1 border border-border rounded-md', className)}>
      <header className="flex items-center justify-between px-4 pt-3 pb-2">
        <h3 className="text-xs font-semibold text-text-primary">{title}</h3>{right}
      </header>
      <div className="px-4 pb-4">{children}</div>
    </section>
  );
}

function RangeBar({ low, high, value, label, type }: { low?: number | null; high?: number | null; value?: number | null; label: string; type?: string }) {
  if (low == null || high == null || value == null || high <= low) return null;
  const p = Math.max(0, Math.min(100, ((value - low) / (high - low)) * 100));
  return (
    <div className="col-span-2">
      <div className="flex justify-between text-[10px] text-text-tertiary mb-1"><span>{label}</span><span>{fixedDp(p, 0)}% of range</span></div>
      <div className="relative h-1.5 rounded-full bg-surface-3">
        <div className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-red/60 via-amber/60 to-green/60" style={{ width: '100%' }} />
        <div className="absolute -top-1 w-0.5 h-3.5 bg-text-primary" style={{ left: `${p}%` }} />
      </div>
      <div className="flex justify-between text-[11px] font-mono text-text-secondary mt-1"><span>{fmtPrice(low, type)}</span><span>{fmtPrice(high, type)}</span></div>
    </div>
  );
}

export function KeyStats({ q, p }: { q: MarketQuote; p: ProfileResponse | null | undefined }) {
  const v = p?.valuation ?? {};
  const equity = q.type === 'Stock';
  const all: [string, string, boolean][] = [
    ['Open', fmtPrice(q.open, q.type), true], ['Previous close', fmtPrice(q.previous_close, q.type), true],
    ['Day high', fmtPrice(q.day_high, q.type), true], ['Day low', fmtPrice(q.day_low, q.type), true],
    // currencies and some indices report no volume: leave the rows out rather than show 0
    ['Volume', fmtBig(q.volume), !!q.volume], ['Avg volume', fmtBig(q.avg_volume), !!q.avg_volume],
    ['Market cap', fmtBig(q.market_cap, q.currency), equity || q.market_cap != null], ['P/E (TTM)', v.trailing_pe != null ? fixedDp(v.trailing_pe, 1) : '—', equity],
    ['Forward P/E', v.forward_pe != null ? fixedDp(v.forward_pe, 1) : '—', equity], ['Dividend yield', v.dividend_yield != null ? fmtPct(v.dividend_yield, 2).replace('+', '') : '—', equity || v.dividend_yield != null],
    ['Beta', v.beta != null ? fixedDp(v.beta, 2) : '—', equity || v.beta != null], ['Price / book', v.price_to_book != null ? fixedDp(v.price_to_book, 2) : '—', equity],
  ];
  const rows = all.filter(([, , show]) => show).map(([k, val]) => [k, val] as [string, string]);
  return (
    <div className="grid grid-cols-2 gap-x-4 gap-y-2">
      <RangeBar low={q.day_low} high={q.day_high} value={q.price} label="Day range" type={q.type} />
      <RangeBar low={q.week52_low} high={q.week52_high} value={q.price} label="52-week range" type={q.type} />
      {rows.map(([k, val]) => (
        <div key={k} className="flex justify-between gap-2 text-xs border-b border-border-subtle pb-1">
          <span className="text-text-tertiary">{k}</span><span className="font-mono text-text-primary">{val}</span></div>))}
    </div>
  );
}

/** This symbol's position aggregated across books. */
type Holding = { quantity: number; avg_cost: number | null; market_value: number | null; unrealized_pnl: number | null; books: number };
/** The fund's holding in this symbol (Positions) and the fund's NAV, for the ticket's position line and preview. */
function useHolding(symbol: string) {
  const [pos, setPos] = useState<Holding | null | undefined>(undefined);       // undefined = loading, null = none
  const [nav, setNav] = useState<number | null>(null);
  const loadNav = useCallback(() => {
    fetch('/api/v1/desk/account').then((r) => (r.ok ? r.json() : null)).then((j) => setNav(j?.available ? j.nav : null)).catch(() => {});
  }, []);
  const load = useCallback(() => {
    fetch('/api/v1/portfolio/positions').then((r) => (r.ok ? r.json() : null)).then((j: PortfolioPositionsResponse | null) => {
      const mine = (j?.positions ?? []).filter((p) => String(p.symbol).toUpperCase() === symbol.toUpperCase());
      if (!mine.length) { setPos(null); return; }
      // several books can hold the same line: one aggregate (cost-weighted average)
      const qty = mine.reduce((a: number, p) => a + Number(p.quantity || 0), 0);
      const cost = mine.reduce((a: number, p) => a + Number(p.quantity || 0) * Number(p.avg_cost || 0), 0);
      const sum = (k: 'market_value' | 'unrealized_pnl') => (mine.every((p) => p[k] != null) ? mine.reduce((a: number, p) => a + (p[k] as number), 0) : null);
      setPos({ quantity: qty, avg_cost: qty ? cost / qty : null, market_value: sum('market_value'), unrealized_pnl: sum('unrealized_pnl'), books: mine.length });
    }).catch(() => setPos(null));
    loadNav();
  }, [symbol, loadNav]);
  useEffect(() => { load(); }, [load]);
  return { pos, nav, reload: load, loadNav };
}

export function OrderTicket({ q }: { q: MarketQuote }) {
  return <PortfolioEntry key={q.symbol} q={q} />;
}

function PortfolioEntry({ q }: { q: MarketQuote }) {
  const [side, setSide] = useState<'buy' | 'sell'>('buy');
  const [mode, setMode] = useState<'shares' | 'amount'>('shares');
  const [qty, setQty] = useState('');
  const [limit, setLimit] = useState('');
  const [type, setType] = useState<'market' | 'limit'>('market');
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{ price: number; quantity: number } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const { pos, nav, reload, loadNav } = useHolding(q.symbol);
  const px = preview?.price ?? (type === 'limit' ? (limit.trim() ? Number(limit) : null) : q.price);
  const enteredUnits = mode === 'shares' ? Number(qty) : px ? Number(qty) / px : 0;
  const shares = preview?.quantity ?? Number(fixedDp(enteredUnits, 6));
  const cost = shares && px ? shares * px : null;
  const held = pos?.quantity ?? 0;
  const after = held + (side === 'buy' ? 1 : -1) * (shares || 0);
  const navPct = (units: number) => (nav && px ? (units * px) / nav : null);
  const review = () => {
    if (px == null || !Number.isFinite(px) || px <= 0) {
      setMsg({ ok: false, text: 'A positive entry price is required.' }); return;
    }
    if (!Number.isFinite(shares) || shares <= 0) {
      setMsg({ ok: false, text: 'Enter a quantity of at least 0.000001 units.' }); return;
    }
    if (nav == null) loadNav();                         // the account may not have answered yet
    setMsg(null); setPreview({ price: px, quantity: shares });
  };
  const submit = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await fetch('/api/v1/portfolio/positions', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ symbol: q.symbol, quantity: (side === 'buy' ? 1 : -1) * shares, avg_cost: px,
          asset_class: q.type === 'Stock' ? 'Equity' : q.type, book: 'Discretionary' }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(apiError(j, r.status));
      setMsg({ ok: true, text: `Paper ${side} of ${shares} ${q.symbol} at ${fmtPrice(px, q.type)} recorded in My Portfolio.` });
      setQty(''); setPreview(null); reload();
    } catch (e) { setMsg({ ok: false, text: errorMessage(e) }); } finally { setBusy(false); }
  };
  const positionLine = (
    <div className="text-[11px] border border-border-subtle rounded px-2 py-1.5" aria-label="Your position">
      {pos === undefined ? <span className="text-text-tertiary">Position…</span>
        : pos === null ? <span className="text-text-tertiary">No position in {q.symbol}</span>
        : <div className="grid grid-cols-2 gap-x-3 gap-y-0.5 font-mono tabular-nums">
            <span className="font-sans text-text-tertiary">Position</span><span className={cn('text-right', held < 0 && 'text-red')}>{+fixedDp(held, 4)}{held < 0 ? ' short' : ''}</span>
            <span className="font-sans text-text-tertiary">Avg cost</span><span className="text-right">{fmtPrice(pos.avg_cost, q.type)}</span>
            <span className="font-sans text-text-tertiary">Unrealized</span>
            <span className={cn('text-right', pos.unrealized_pnl == null ? 'text-text-tertiary' : pos.unrealized_pnl >= 0 ? 'text-green' : 'text-red')}>
              {pos.unrealized_pnl == null ? '—' : `${pos.unrealized_pnl >= 0 ? '+' : ''}${fmtBig(pos.unrealized_pnl)}`}</span>
            <span className="font-sans text-text-tertiary">% of NAV</span><span className="text-right">{navPct(held) != null ? `${fixedDp((navPct(held)! * 100), 1)}%` : '—'}</span>
          </div>}
    </div>
  );
  if (preview) {
    const rows: [string, React.ReactNode][] = [
      ['Action', <span className={side === 'buy' ? 'text-green' : 'text-red'}>{side.toUpperCase()} {shares} {q.symbol}</span>],
      ['Entry price', fmtPrice(px, q.type)],
      [side === 'buy' ? 'Est. cost' : 'Est. proceeds', `${fmtPrice(cost, q.type)} ${q.currency ?? ''}`],
      ['Order size', navPct(shares) != null ? `${fixedDp((navPct(shares)! * 100), 1)}% of NAV` : '—'],
      ['Position after', `${+fixedDp(after, 4)}${after < 0 ? ' (short)' : ''}`],
      ['After, % of NAV', navPct(after) != null ? `${fixedDp((navPct(after)! * 100), 1)}%` : '—'],
    ];
    return (
      <div className="space-y-3" role="group" aria-label="Order preview">
        <div className="text-[11px] uppercase tracking-wide text-text-tertiary">Review portfolio entry</div>
        <dl className="text-xs space-y-1">
          {rows.map(([k, v]) => <div key={k} className="flex justify-between gap-2"><dt className="text-text-tertiary">{k}</dt><dd className="font-mono tabular-nums text-right">{v}</dd></div>)}
        </dl>
        {side === 'sell' && after < 0 && <p className="text-[11px] text-amber">This sells more than the fund holds and opens a short.</p>}
        {navPct(after) != null && Math.abs(navPct(after)!) > 0.1 && <p className="text-[11px] text-amber">The position would be over 10% of NAV — check the single-name limit.</p>}
        <div className="grid grid-cols-2 gap-2">
          <button onClick={() => setPreview(null)} disabled={busy} className="py-2 rounded-md text-sm border border-border text-text-secondary hover:bg-surface-3">Back</button>
          <button onClick={submit} disabled={busy} className={cn('py-2 rounded-md text-sm font-semibold text-white disabled:opacity-50', side === 'buy' ? 'bg-green hover:bg-green/90' : 'bg-red hover:bg-red/90')}>
            {busy ? 'Recording…' : `Confirm ${side}`}</button>
        </div>
        {msg && <div className={cn('text-xs', msg.ok ? 'text-green' : 'text-red')}>{msg.text}</div>}
        <p className="text-[10px] text-text-tertiary leading-relaxed">Paper trade only — nothing is sent to a broker.</p>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      {positionLine}
      {['Stock', 'ETF', 'Crypto'].includes(q.type) && <button type="button" className="text-xs text-bloomberg underline"
        onClick={() => openOrderTicket(q.symbol)}>Open order in Trading Workstation</button>}
      <div className="grid grid-cols-2 rounded-md overflow-hidden border border-border">
        {(['buy', 'sell'] as const).map((s) => (
          <button key={s} onClick={() => setSide(s)} className={cn('py-2 text-sm font-semibold capitalize transition-colors',
            side === s ? (s === 'buy' ? 'bg-green text-white' : 'bg-red text-white') : 'text-text-secondary hover:bg-surface-3')}>{s}</button>))}
      </div>
      <div className="grid grid-cols-2 gap-2 text-xs">
        <label className="text-text-tertiary">Entry price
          <select value={type} onChange={(e) => setType(e.target.value as typeof type)} className="mt-1 w-full bg-surface-2 border border-border rounded px-2 py-1.5 text-text-primary">
            <option value="market">Quoted price</option><option value="limit">Manual price</option></select></label>
        <label className="text-text-tertiary">Size by
          <select value={mode} onChange={(e) => setMode(e.target.value as typeof mode)} className="mt-1 w-full bg-surface-2 border border-border rounded px-2 py-1.5 text-text-primary">
            <option value="shares">Units</option><option value="amount">{q.currency ?? 'Amount'}</option></select></label>
      </div>
      {type === 'limit' && <label className="block text-xs text-text-tertiary">Manual price
        <input type="number" min="0" step="any" value={limit} onChange={(e) => setLimit(e.target.value)} placeholder={fmtPrice(q.price, q.type)}
          className="mt-1 w-full bg-surface-2 border border-border rounded px-2 py-1.5 font-mono text-text-primary" /></label>}
      <label className="block text-xs text-text-tertiary">{mode === 'shares' ? 'Quantity' : `Amount (${q.currency ?? 'quote currency'})`}
        <input type="number" min="0" step="any" value={qty} onChange={(e) => setQty(e.target.value)} placeholder="0"
          className="mt-1 w-full bg-surface-2 border border-border rounded px-2 py-2 text-base font-mono text-text-primary" /></label>
      <div className="text-xs space-y-1 border-t border-border-subtle pt-2">
        <div className="flex justify-between"><span className="text-text-tertiary">{type === 'market' ? 'Market price' : 'Manual price'}</span><span className="font-mono">{fmtPrice(px, q.type)}</span></div>
        {mode === 'amount' && <div className="flex justify-between"><span className="text-text-tertiary">Units</span><span className="font-mono">{shares ? shares : '—'}</span></div>}
        <div className="flex justify-between font-semibold"><span className="text-text-secondary">Estimated {side === 'buy' ? 'cost' : 'proceeds'}</span>
          <span className="font-mono">{cost != null ? `${fmtPrice(cost, q.type)} ${q.currency ?? ''}` : '—'}</span></div>
      </div>
      <button onClick={review} disabled={busy} className={cn('w-full py-2.5 rounded-md text-sm font-semibold text-white disabled:opacity-50', side === 'buy' ? 'bg-green hover:bg-green/90' : 'bg-red hover:bg-red/90')}>
        {`Review ${side} (paper)`}</button>
      {msg && <div className={cn('text-xs flex gap-1.5', msg.ok ? 'text-green' : 'text-red')}>{msg.ok && <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5" />}{msg.text}</div>}
      <p className="text-[10px] text-text-tertiary leading-relaxed">Paper trading: records the position in Portfolios → My Portfolio at the shown price. No real order is sent. Prices may be delayed.</p>
    </div>
  );
}

export function AnalystGauge({ symbol, price }: { symbol: string; price?: number | null }) {
  const { data, loading } = useJSON<AnrResponse>(`/api/v1/mkt/anr/${enc(symbol)}`);
  if (loading && !data) return <Loading />;
  const s = data?.summary?.[0];
  const rm = data?.recommendation_mean;                 // Yahoo: 1 = strong buy … 5 = strong sell
  if (!s && rm == null) return <p className="text-xs text-text-tertiary">No analyst coverage.</p>;
  const counts = s ? [s.strongSell ?? 0, s.sell ?? 0, s.hold ?? 0, s.buy ?? 0, s.strongBuy ?? 0] : [0, 0, 0, 0, 0];
  const total = counts.reduce((a, b) => a + b, 0);
  // an empty latest-month breakdown falls back to Yahoo's mean rating
  const useCounts = total > 0 || rm == null;
  if (useCounts && total === 0) return <p className="text-xs text-text-tertiary">No analyst coverage.</p>;
  const n = useCounts ? total : data?.analysts ?? 0;
  const score = useCounts ? (counts[0] * 1 + counts[1] * 2 + counts[2] * 3 + counts[3] * 4 + counts[4] * 5) / total : 6 - rm;   // 1 = strong sell … 5 = strong buy
  const label = score >= 4.5 ? 'Strong buy' : score >= 3.5 ? 'Buy' : score >= 2.5 ? 'Hold' : score >= 1.5 ? 'Sell' : 'Strong sell';
  const t: Partial<NonNullable<AnrResponse['targets']>> = data?.targets ?? {};
  return (
    <div className="flex items-center gap-4">
      <div className="w-40 shrink-0"><Gauge value={score} min={1} max={5} height={92} ariaLabel={`Analyst consensus ${label}`}
        bands={[[1.8, 'rgb(var(--c-red))'], [2.6, 'rgb(var(--c-red) / 0.5)'], [3.4, 'var(--text-tertiary)'], [4.2, 'rgb(var(--c-green) / 0.55)'], [5, 'rgb(var(--c-green))']]} /></div>
      <div className="min-w-0 text-xs space-y-1">
        <div className="text-base font-semibold text-text-primary">{label}</div>
        <div className="text-text-tertiary">{useCounts ? `${n} analysts · ${counts[4] + counts[3]} buy · ${counts[2]} hold · ${counts[1] + counts[0]} sell` : `${n || '—'} analysts · mean rating ${fixedDp(rm, 2)} (1 = strong buy)`}</div>
        {t.mean != null && <div>Target <span className="font-mono text-text-primary">{fmtPrice(t.mean)}</span>
          {price ? <> (<Chg v={t.mean / price - 1} d={1} />)</> : null}<div className="text-text-tertiary">range {fmtPrice(t.low)} – {fmtPrice(t.high)}</div></div>}
      </div>
    </div>
  );
}

export function EarningsCard({ symbol }: { symbol: string }) {
  const { data, loading } = useJSON<ErnResponse>(`/api/v1/mkt/ern/${enc(symbol)}`);
  if (loading && !data) return <Loading />;
  if (!data) return <p className="text-xs text-text-tertiary">No earnings data.</p>;
  const up = data.upcoming?.[0], last = data.history?.[0];
  // report dates are calendar days: read them in local time (new Date('YYYY-MM-DD') is UTC midnight)
  const upDate = up ? new Date(String(up.date).length === 10 ? `${up.date}T00:00:00` : up.date) : null;
  const today0 = new Date(); today0.setHours(0, 0, 0, 0);
  const days = upDate ? Math.round((new Date(upDate).setHours(0, 0, 0, 0) - today0.getTime()) / 86400000) : null;
  return (
    <div className="grid grid-cols-2 gap-3 text-xs">
      <div><div className="text-text-tertiary">Next report</div><div className="text-sm font-semibold text-text-primary">{upDate ? upDate.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—'}</div>
        {days != null && <div className="text-text-tertiary">{days > 1 ? `in ${days} days` : days === 1 ? 'tomorrow' : days === 0 ? 'today' : 'recently'}{up?.eps_estimate != null ? ` · est. EPS ${fixedDp(up.eps_estimate, 2)}` : ''}</div>}</div>
      <div><div className="text-text-tertiary">Last quarter</div>{last ? <><div className="text-sm font-semibold font-mono">{fixedDp(last.eps_reported, 2)} <span className="text-text-tertiary text-xs font-sans">vs {fixedDp(last.eps_estimate, 2)}</span></div>
        {last.surprise_pct != null && (Math.abs(last.surprise_pct) < 1   /* surprise_pct is in percent: within ±1% counts as in line */
          ? <div className="text-text-secondary">In line with estimates</div>
          : <div className={cn(last.surprise_pct > 0 ? 'text-green' : 'text-red')}>{last.surprise_pct > 0 ? 'Beat' : 'Missed'} by {fixedDp(Math.abs(last.surprise_pct), 1)}%</div>)}</> : '—'}</div>
      {data.beat_rate != null && <div className="col-span-2 text-text-tertiary">Beat estimates in <span className="text-text-primary">{Math.round(data.beat_rate * 100)}%</span> of {data.surprise_sample ?? data.history.filter((h) => h.surprise_pct != null).length} reports with surprise data.</div>}
    </div>
  );
}

export function SimilarStocks({ symbol, onOpen }: { symbol: string; onOpen: (s: string) => void }) {
  const { data, loading } = useJSON<RvResponse>(`/api/v1/mkt/rv/${enc(symbol)}`);
  const peers = (data?.rows ?? []).filter((r) => !r.subject).slice(0, 8);
  const quotes = useJSON<QuotesResponse>(peers.length ? `/api/v1/mkt/quotes?symbols=${enc(peers.map((p) => p.symbol).join(','))}` : null);
  const qm: Record<string, QuoteSnapshot> = Object.fromEntries((quotes.data?.quotes ?? []).map((x) => [x.symbol, x]));
  if (loading && !data) return <Loading label="Finding similar companies…" />;
  if (!peers.length) return <p className="text-xs text-text-tertiary">No peers found.</p>;
  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
      {peers.map((p) => (
        <button key={p.symbol} onClick={() => onOpen(p.symbol)} className="text-left p-2.5 rounded-md border border-border hover:border-bloomberg/60 hover:bg-surface-2 transition-colors">
          <div className="font-mono text-xs font-semibold text-text-primary">{p.symbol}</div>
          <div className="text-[10px] text-text-tertiary truncate">{p.name}</div>
          <div className="mt-1 flex items-baseline justify-between gap-1"><span className="font-mono text-xs">{fmtPrice(qm[p.symbol]?.price)}</span><Chg v={qm[p.symbol]?.change_1d} d={1} className="text-[11px]" /></div>
        </button>))}
    </div>
  );
}

export function NewsList({ symbol }: { symbol: string }) {
  const { data, loading } = useJSON<CompanyNewsResponse>(`/api/v1/mkt/news/${enc(symbol)}`, 900_000);
  if (loading && !data) return <Loading />;
  const items = data?.news ?? [];
  if (!items.length) return <p className="text-xs text-text-tertiary">No recent headlines.</p>;
  return (
    <ul className="divide-y divide-border-subtle">{items.slice(0, 6).map((n, i) => (
      <li key={i} className="py-2"><a href={n.url} target="_blank" rel="noreferrer noopener" className="group block">
        <div className="text-xs text-text-primary group-hover:text-bloomberg leading-snug">{n.title} <ExternalLink className="inline w-3 h-3 text-text-tertiary" /></div>
        <div className="text-[10px] text-text-tertiary mt-0.5">{n.publisher}{n.time ? ` · ${new Date(n.time).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}` : ''}</div>
      </a></li>))}</ul>
  );
}

export function InstrumentOverview({ q, onOpen, onGo }: { q: MarketQuote; onOpen: (s: string) => void; onGo: (fn: string, s?: string) => void }) {
  const p = useJSON<ProfileResponse>(`/api/v1/mkt/profile/${enc(q.symbol)}`);
  const isEquity = q.type === 'Stock';
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 2xl:grid-cols-[minmax(0,1fr)_340px] gap-3">
        <div className="bg-surface-1 border border-border rounded-md overflow-hidden"><Chart symbol={q.symbol} height={420} /></div>
        <div className="space-y-3">
          <Card title="Record portfolio entry"><OrderTicket q={q} /></Card>
        </div>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-3">
        <Card title="Key statistics"><KeyStats q={q} p={p.data} /></Card>
        {isEquity && <Card title="Analyst consensus" right={<button onClick={() => onGo('ANR', q.symbol)} className="text-[10px] text-bloomberg hover:underline">Details</button>}>
          <AnalystGauge symbol={q.symbol} price={q.price} /></Card>}
        {isEquity && <Card title="Earnings" right={<button onClick={() => onGo('ERN', q.symbol)} className="text-[10px] text-bloomberg hover:underline">Details</button>}>
          <EarningsCard symbol={q.symbol} /></Card>}
        {!isEquity && p.data && <Card title="Facts"><dl className="grid grid-cols-2 gap-2 text-xs">
          {[['Category', p.data.category], ['Fund family', p.data.fund_family], ['Expense ratio', p.data.expense_ratio != null ? `${fixedDp((p.data.expense_ratio > 0.2 ? p.data.expense_ratio : p.data.expense_ratio * 100), 2)}%` : null],
            ['Assets', p.data.total_assets != null ? fmtBig(p.data.total_assets) : null], ['Underlying', p.data.underlying], ['Exchange', q.exchange], ['Currency', q.currency]]
            .filter(([, v]) => v).map(([k, v]) => <div key={k as string}><dt className="text-text-tertiary">{k}</dt><dd className="text-text-primary">{v as string}</dd></div>)}</dl></Card>}
      </div>
      {isEquity && <Card title="Similar companies" right={<button onClick={() => onGo('RV', q.symbol)} className="text-[10px] text-bloomberg hover:underline">Compare all</button>}>
        <SimilarStocks symbol={q.symbol} onOpen={onOpen} /></Card>}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Card title="Latest news" right={<button onClick={() => onGo('CN', q.symbol)} className="text-[10px] text-bloomberg hover:underline">All news & filings</button>}><NewsList symbol={q.symbol} /></Card>
        <Card title="About">{p.data?.description ? <p className="text-xs text-text-secondary leading-relaxed line-clamp-[10]">{p.data.description}</p> : <p className="text-xs text-text-tertiary">No description.</p>}
          {p.data && <dl className="grid grid-cols-2 gap-2 mt-3 text-xs">
            {[['Sector', p.data.sector], ['Industry', p.data.industry], ['Country', p.data.country], ['Employees', p.data.employees?.toLocaleString()]]
              .filter(([, v]) => v).map(([k, v]) => <div key={k as string}><dt className="text-text-tertiary">{k}</dt><dd className="text-text-primary">{v as string}</dd></div>)}</dl>}</Card>
      </div>
    </div>
  );
}
