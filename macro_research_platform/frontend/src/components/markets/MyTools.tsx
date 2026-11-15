// Your tools: W (watchlists), ALRT (alerts), JRNL (trading journal) + the alert toast.
import { useCallback, useEffect, useState } from 'react';
import { Bell, Plus, Trash2, X } from 'lucide-react';
import { cn, localToday } from '@/lib/utils';
import { Chg, ErrorBox, Loading, Panel, Spark } from './shared';
import { symType } from './shared.lib';
import { fmtPct } from './shared.lib';
import { fmtPrice } from './shared.lib';
import { useJSON } from './shared.lib';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { call, fmtLocalTime, isQuoteStale } from '@/components/markets/MyTools.lib';
import type { AlertsResponse, JournalEntry, JournalResponse, MarketQuote, QuoteSnapshot, QuotesResponse, TeamNote, Watchlist } from '@/types/markets/quote';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-xs text-text-primary';

// ── W ────────────────────────────────────────────────────────────────────────
export function WatchlistsView({ onOpen }: { onOpen: (s: string) => void }) {
  const [lists, setLists] = useState<Watchlist[] | null>(null);
  const [active, setActive] = useState<number | null>(null);
  const [add, setAdd] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => call('/api/v1/mkt/watchlists').then((j) => { setErr(null);setLists(j.watchlists); setActive((a) => a ?? j.watchlists[0]?.id ?? null); }).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const list = lists?.find((l) => l.id === active);
  const liveQuotes=useJSON<QuotesResponse>(list?.symbols?.length?`/api/v1/mkt/quotes?symbols=${encodeURIComponent(list.symbols.join(','))}`:null,60_000);
  const today = localToday();
  const quotes:Record<string,QuoteSnapshot>=Object.fromEntries((liveQuotes.data?.quotes??[]).map(q=>[q.symbol,q]));
  const save = async (symbols: string[], name?: string) => {
    if (!list) return;
    try { const u = await call(`/api/v1/mkt/watchlists/${list.id}`, 'PUT', { symbols, name }); setLists((ls) => ls!.map((l) => (l.id === u.id ? u : l))); setErr(null); }
    catch (e) { setErr(errorMessage(e)); }
  };
  const create = async () => {
    const name = window.prompt('Name for the new watchlist?', 'New list');
    if (!name) return;
    try { const w = await call('/api/v1/mkt/watchlists', 'POST', { name, symbols: [] }); setLists((ls) => [...(ls ?? []), w]); setActive(w.id); } catch (e) { setErr(errorMessage(e)); }
  };
  const remove = async () => {
    if (!list || !window.confirm(`Delete the watchlist “${list.name}”?`)) return;
    try { await call(`/api/v1/mkt/watchlists/${list.id}`, 'DELETE'); setActive(null); load(); } catch (e) { setErr(errorMessage(e)); }
  };
  if (!lists) return err ? <ErrorBox msg={err} onRetry={load} /> : <Loading label="Loading watchlists…" />;
  return (
    <div className="space-y-3">
      <div className="mkt-controls flex flex-wrap items-center gap-1">
        {lists.map((l) => (
          <button key={l.id} onClick={() => setActive(l.id)} className={cn('px-3 py-1 text-2xs border', l.id === active ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary hover:text-text-primary')}>
            {l.name}{l.shared_by ? <span className="text-text-tertiary"> · {l.shared_by}</span> : l.shared ? <span className="text-green"> · shared</span> : null} <span className="text-text-tertiary">{l.symbols.length}</span></button>))}
        <button onClick={create} className="px-2 py-1 text-2xs border border-dashed border-border text-text-tertiary hover:text-text-primary inline-flex items-center gap-1"><Plus className="w-3 h-3" />New list</button>
      </div>
      <ErrorBox msg={err} />
      <ErrorBox msg={liveQuotes.error??liveQuotes.refreshError} onRetry={liveQuotes.retry}/>
      {list && (
        <Panel title={list.read_only ? `${list.name} — shared by ${list.shared_by}` : list.name} right={list.read_only ? <span className="text-2xs text-text-tertiary">read-only</span> : <div className="flex items-center gap-2">
          <label className="text-2xs text-text-tertiary inline-flex items-center gap-1 cursor-pointer" title="Colleagues see this list (read-only) in their watchlists">
            <input type="checkbox" checked={!!list.shared} onChange={async (e) => {
              try { const u = await call(`/api/v1/mkt/watchlists/${list.id}`, 'PUT', { shared: e.target.checked }); setLists((ls) => ls!.map((l) => (l.id === u.id ? { ...l, ...u } : l))); } catch (e2) { setErr(errorMessage(e2)); }
            }} />Share with team</label>
          <button onClick={() => { const n = window.prompt('Rename watchlist', list.name); if (n) save(list.symbols, n); }} className="text-2xs text-text-tertiary hover:text-text-primary">Rename</button>
          <button onClick={remove} className="text-2xs text-text-tertiary hover:text-red">Delete</button></div>}>
          {!list.read_only && <form onSubmit={(e) => { e.preventDefault(); const s = add.trim().toUpperCase(); if (s && !list.symbols.includes(s)) save([...list.symbols, s]); setAdd(''); }} className="flex gap-2 mb-3">
            <input value={add} onChange={(e) => setAdd(e.target.value)} placeholder="Add a ticker — e.g. NVDA, 7203.T, EURUSD=X, GC=F, BTC-USD" aria-label="Ticker to add to watchlist" className={cn(inp, 'flex-1 font-mono')} />
            <button className="px-3 py-1 text-xs bg-bloomberg text-text-inverse">Add</button>
          </form>}
          {list.symbols.length === 0 ? <div className="text-2xs text-text-tertiary">Empty — add tickers above, or use “+ Watch” on any instrument page.</div> : (
            <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs" data-export-primary
              data-export-notes={[`Watchlist: ${list.name}${list.read_only ? ` (shared by ${list.shared_by}, read-only)` : ''}; ${list.symbols.length} symbols, all exported in list order`,
                'Last price: the last daily bar in the instrument\'s own quote currency (not converted); during trading hours today\'s bar is a delayed in-progress price, not a close; empty = no quote returned',
                'Price date: date of the last daily bar (for a live crypto row, the UTC date it was fetched); Feed: daily_bar or live_spot; Fetched at: when the server asked the provider (UTC; cached up to 60 s)',
                `Freshness: ${liveQuotes.data?.freshness_rule ?? 'age rule, not an exchange holiday calendar'}`,
                'Day and 1-month changes: percent, unrounded; 1 month = first to last close of the returned window; empty = not available',
                `Source: /api/v1/mkt/quotes (Yahoo Finance daily bars; crypto may be overlaid live); exported ${new Date().toISOString().slice(0, 19)}Z`].join('|')}>
              <thead><tr className="text-2xs text-text-tertiary"><th className="text-left font-normal">Symbol</th><th className="text-right font-normal" data-export-label="Last price (quote currency)">Last</th>
              <th className="text-right font-normal hidden sm:table-cell" data-export-label="Price date" title="Date of the last daily bar the provider returned">As of</th>
              <th className="hidden" data-export-label="Source">Source</th><th className="hidden" data-export-label="Feed">Feed</th><th className="hidden" data-export-label="Fetched at (UTC)">Fetched</th>
              <th className="text-right font-normal" data-export-label="Day change (%)">Day</th><th className="text-right font-normal" data-export-label="1-month change (%)">1 month</th><th className="text-right font-normal hidden sm:table-cell" data-export-skip>Trend</th><th data-export-skip /></tr></thead>
              <tbody>{list.symbols.map((s: string) => { const q = quotes[s]; const stale = q?.price != null && isQuoteStale(s, q?.date, today); const pctv = (v: number | null | undefined) => (v == null || !Number.isFinite(v) ? '' : String(v * 100)); return (
                <tr key={s} className="border-t border-border-subtle hover:bg-surface-3">
                  <td className="py-1.5 font-mono text-text-primary cursor-pointer" onClick={() => onOpen(s)}>{s}</td>
                  <td className="text-right font-mono" data-export-value={q?.price != null ? String(q.price) : ''}>{q ? (q.price != null ? fmtPrice(q.price, symType(s)) : <span title="The provider returned no price for this symbol">—</span>) : (liveQuotes.error || liveQuotes.data) ? <span title="No quote returned for this symbol">—</span> : '…'}{q?.live && <span data-export-skip className="ml-1 text-[9px] text-green" title={q.source}>live</span>}{stale && <span data-export-skip className="sm:hidden ml-1 text-[9px] text-amber" title={`Last bar ${q?.date}; the provider returned nothing newer`}>old</span>}</td>
                  <td className={cn('text-right font-mono text-2xs hidden sm:table-cell', stale ? 'text-amber' : 'text-text-tertiary')} data-export-value={q?.date ?? ''}
                    title={q?.source ? `${q.source}${q?.live && q?.price_time ? ` · fetched ${q.price_time}` : ''}${stale ? ' — this is an old bar; the provider returned nothing newer' : ''}` : undefined}>
                    {q?.live && q?.price_time ? fmtLocalTime(q.price_time) : q?.date ? q.date.slice(5) : ''}{stale && <span data-export-skip className="ml-1">old</span>}</td>
                  <td className="hidden" data-export-value={q?.source ?? ''} /><td className="hidden" data-export-value={q?.feed ?? ''} /><td className="hidden" data-export-value={q?.fetched_at ?? ''} />
                  <td className="text-right" data-export-value={pctv(q?.change_1d)}><Chg v={q?.change_1d} /></td><td className="text-right" data-export-value={pctv(q?.change_1m)}><Chg v={q?.change_1m} d={1} /></td>
                  <td className="text-right hidden sm:table-cell"><Spark values={q?.spark} /></td>
                  <td className="text-right">{!list.read_only && <button onClick={() => save(list.symbols.filter((x: string) => x !== s))} aria-label={`Remove ${s}`} className="p-1 text-text-tertiary hover:text-red"><X className="w-3 h-3" /></button>}</td>
                </tr>); })}</tbody></table></div>
          )}
          <div className="text-[10px] text-text-tertiary mt-2">
            Source: {liveQuotes.data?.source ?? 'Yahoo Finance daily bars'}{liveQuotes.data?.retrieved_at ? ` · response ${new Date(liveQuotes.data.retrieved_at).toLocaleTimeString()} (server cache up to ${liveQuotes.data.cache_seconds ?? 60} s)` : ''}. Refreshes every minute while this tab is open; exchange delays apply. “old”: {liveQuotes.data?.freshness_rule ?? 'a last bar more than 4 calendar days back (2 for crypto); an age rule, not an exchange holiday calendar.'}</div>
        </Panel>
      )}
    </div>
  );
}

// ── ALRT ─────────────────────────────────────────────────────────────────────
export function AlertsView({ seed }: { seed?: string }) {
  const [data, setData] = useState<AlertsResponse | null>(null);
  const [form, setForm] = useState({ symbol: seed ?? '', kind: 'above', value: '', note: '' });
  const [lookup, setLookup] = useState((seed ?? '').toUpperCase());         // symbol whose price is shown (set on blur)
  const last = useJSON<MarketQuote>(lookup ? `/api/v1/mkt/quote/${encodeURIComponent(lookup)}` : null);
  const px: number | null = last.current ? last.data?.price ?? null : null;
  const level = (pct: number) => {
    if (px == null) return;
    const v = px * (1 + pct / 100);
    const d = v >= 100 ? 2 : v >= 1 ? 3 : 6;
    setForm({ ...form, kind: pct > 0 ? 'above' : 'below', value: String(Number(fixedDp(v, d))) });
  };
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => call('/api/v1/mkt/alerts').then(setData).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const create = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const isField = form.kind.startsWith('field_') || form.kind === 'news_mentions';
      await call('/api/v1/mkt/alerts', 'POST', { ...form, symbol: isField ? form.symbol.trim() : form.symbol.toUpperCase(), value: Number(form.value || 0) });
      setForm({ ...form, value: '', note: '' }); load();
      if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission().catch(() => {});
    } catch (e2) { setErr(errorMessage(e2)); } finally { setBusy(false); }
  };
  const del = async (id: number) => { try{await call(`/api/v1/mkt/alerts/${id}`,'DELETE');load();}catch(e){setErr(errorMessage(e));} };
  const check = async () => { setBusy(true); try { await call('/api/v1/mkt/alerts/check', 'POST'); load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); } };
  return (
    <div className="space-y-3">
      <Panel title="New alert">
        <form onSubmit={create} className="grid grid-cols-2 md:grid-cols-6 gap-2 items-end">
          {form.kind.startsWith('field_') ? (
            <label className="text-[10px] uppercase text-text-tertiary">Field
              <input required list="alert-fields" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })}
                className={cn(inp, 'w-full font-mono')} placeholder="macro.composite or fred:UNRATE" />
              <datalist id="alert-fields">{Object.entries(data?.fields.fields ?? {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</datalist></label>
          ) : form.kind === 'news_mentions' ? (
            <label className="text-[10px] uppercase text-text-tertiary">Keyword<input required value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })}
              className={cn(inp, 'w-full')} placeholder="tariff" /></label>
          ) : (
          <label className="text-[10px] uppercase text-text-tertiary">Symbol<input required value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })}
            onBlur={() => setLookup(form.symbol.trim().toUpperCase())} className={cn(inp, 'w-full font-mono')} placeholder="AAPL" /></label>
          )}
          <label className="text-[10px] uppercase text-text-tertiary col-span-2">Condition
            <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} className={cn(inp, 'w-full')}>
              {Object.entries(data?.kinds ?? { above: 'Price rises above', below: 'Price falls below', change_up: "Day's gain exceeds %", change_down: "Day's loss exceeds %" })
                .map(([k, l]) => <option key={k} value={k}>{l as string}</option>)}</select></label>
          {form.kind === 'field_changes' || form.kind === 'news_mentions' ? <div /> : (
          <label className="text-[10px] uppercase text-text-tertiary">{form.kind.startsWith('change') ? 'Percent' : form.kind.startsWith('field_') ? 'Level' : 'Price'}<input required type="number" step="any" min={form.kind.startsWith('field_') ? undefined : '0'} value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} className={cn(inp, 'w-full font-mono')} /></label>
          )}
          <label className="text-[10px] uppercase text-text-tertiary">Note<input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} className={cn(inp, 'w-full')} placeholder="optional" /></label>
          <button disabled={busy} className="px-3 py-1.5 text-xs bg-bloomberg text-text-inverse inline-flex items-center justify-center gap-1 disabled:opacity-50"><Bell className="w-3 h-3" />Create</button>
        </form>
        {px != null && <div className="mkt-controls flex flex-wrap items-center gap-1 mt-2 text-[11px]">
          <span className="text-text-tertiary">Last <span className="font-mono text-text-primary">{fmtPrice(px, symType(lookup))}</span> · quick level:</span>
          {[-10, -5, 5, 10].map((p) => <button key={p} type="button" onClick={() => level(p)}
            className={cn('px-1.5 border border-border font-mono hover:border-bloomberg', p > 0 ? 'text-green' : 'text-red')}>{p > 0 ? '+' : ''}{p}%</button>)}</div>}
        <div className="text-[10px] text-text-tertiary mt-2">Checked every 5 minutes. Prices, model fields (composite, regime, recession probability, signals), sentiment, nowcasts, valuation, any FRED series (fred:ID) or news keywords.
          A triggered alert pops up in the terminal (and as a browser notification if you allow it){data?.delivery?.webhook ? ', is posted to the configured webhook' : ''}{data?.delivery?.email ? ', is emailed' : ''} and stays in the list below.
          {!data?.delivery?.webhook && !data?.delivery?.email && ' Email / chat delivery: set ALERT_WEBHOOK_URL or ALERT_SMTP_* in .env.'}</div>
      </Panel>
      <ErrorBox msg={err} />
      <Panel title="Your alerts" right={<button onClick={check} disabled={busy} className="text-2xs text-text-tertiary hover:text-text-primary disabled:opacity-40">Check now</button>}>
        {!data ? (err ? null : <Loading />) : data.alerts.length === 0 ? <div className="text-2xs text-text-tertiary">No alerts yet.</div> : (
          <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-xs"><tbody>{data.alerts.map((a) => (
            <tr key={a.id} className="border-t border-border-subtle">
              <td className="py-1.5 font-mono text-text-primary">{a.field_label ?? a.symbol}</td>
              <td className="text-text-secondary">{a.label} {a.kind === 'field_changes' ? <span className="text-text-tertiary">from {a.baseline}</span>
                : a.kind === 'news_mentions' ? null
                : <span className="font-mono text-text-primary">{a.kind.startsWith('change') ? `${a.value}%` : a.kind.startsWith('field_') ? a.value : fmtPrice(a.value, symType(a.symbol))}</span>}{a.note && <span className="text-text-tertiary"> · {a.note}</span>}</td>
              <td className="text-2xs">{a.active ? <span className="text-green">● watching</span> : <span className="text-amber" title={a.triggered_text ?? undefined}>triggered {localStamp(a.triggered_at)}{a.triggered_text ? ` — ${a.triggered_text}` : ` at ${fmtPrice(a.triggered_price, symType(a.symbol))}`}</span>}</td>
              <td className="text-right"><button onClick={() => del(a.id)} aria-label="Delete alert" className="p-1 text-text-tertiary hover:text-red"><Trash2 className="w-3 h-3" /></button></td>
            </tr>))}</tbody></table></div>)}
      </Panel>
    </div>
  );
}

// ── JRNL ─────────────────────────────────────────────────────────────────────
const blank = () => ({ date: localToday(), symbol: '', side: 'long', quantity: '', entry: '', exit: '', thesis: '', outcome: '', tags: '', premortem: '', stop: '', target: '', confidence: '', review_date: '' });
/** The journal form: every editable field as typed (strings), plus the stored entry's other fields when editing. */
type JournalForm = Record<keyof ReturnType<typeof blank>, string | number> & Partial<Omit<JournalEntry, keyof ReturnType<typeof blank>>>;
const num = (v: string | number | null | undefined) => (v === '' || v == null ? null : Number(v));
// alert times are stored in UTC: show them in local time
const localStamp = (t: string | null | undefined) => {
  const d = t ? new Date(t) : null;
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—';
};

export function JournalView({ seed, onOpen }: { seed?: string; onOpen: (s: string) => void }) {
  const [data, setData] = useState<JournalResponse | null>(null);
  const [form, setForm] = useState<JournalForm>({ ...blank(), symbol: seed ?? '' });
  const [editing, setEditing] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => call('/api/v1/mkt/journal').then(setData).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(null);
    const body = { ...form, tags: String(form.tags || '').split(',').map((t: string) => t.trim()).filter(Boolean),
      quantity: num(form.quantity), entry: num(form.entry), exit: num(form.exit), stop: num(form.stop), target: num(form.target), confidence: num(form.confidence),
      review_date: form.review_date || null };
    try {
      if (editing) await call(`/api/v1/mkt/journal/${editing}`, 'PUT', body); else await call('/api/v1/mkt/journal', 'POST', body);
      setForm(blank()); setEditing(null); load();
    } catch (e2) { setErr(errorMessage(e2)); }
  };
  const edit = (r: JournalEntry) => { setEditing(r.id); setForm({ ...r, quantity: r.quantity ?? '', entry: r.entry ?? '', exit: r.exit ?? '', tags: (r.tags ?? []).join(', '), thesis: r.thesis ?? '', outcome: r.outcome ?? '',
    premortem: r.premortem ?? '', stop: r.stop ?? '', target: r.target ?? '', confidence: r.confidence ?? '', review_date: r.review_date ?? '' } as JournalForm); window.scrollTo({ top: 0, behavior: 'smooth' }); };
  const del = async (id: number) => { if (window.confirm('Delete this journal entry?')) { try{await call(`/api/v1/mkt/journal/${id}`,'DELETE');load();}catch(e){setErr(errorMessage(e));} } };
  const st = data?.stats;
  return (
    <div className="space-y-3">
      <a href="#mkt/rdesk" className="text-xs text-bloomberg">Research desk: track thesis invalidation, catalysts and review dates →</a>
      {st && <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        {[['Entries', st.entries], ['Open', st.open], ['Win rate', st.win_rate != null ? fmtPct(st.win_rate, 0).replace('+', '') : '—'],
          ['Average result', st.avg_return != null ? fmtPct(st.avg_return, 1) : '—'], ['Avg win / loss', st.avg_win != null ? `${fmtPct(st.avg_win, 1)} / ${st.avg_loss != null ? fmtPct(st.avg_loss, 1) : '—'}` : '—']]
          .map(([k, v]) => <div key={k as string} className="px-3 py-2 bg-surface-1 border border-border"><div className="text-[10px] uppercase text-text-tertiary">{k}</div><div className="font-mono text-sm">{v as React.ReactNode}</div></div>)}
      </div>}
      {st && (st.reviews_due > 0 || st.calibration?.length > 0) && <div className="flex flex-wrap gap-x-6 gap-y-1 text-2xs px-3 py-2 bg-surface-1 border border-border">
        {st.reviews_due > 0 && <span className="text-amber">{st.reviews_due} open trade{st.reviews_due > 1 ? 's' : ''} past the review date — is the thesis still intact?</span>}
        {st.calibration?.length > 0 && <span className="text-text-secondary">Calibration (win rate by your confidence):{' '}
          {st.calibration.map((c) => <span key={c.confidence} className="font-mono mr-2">{c.confidence}★ {fmtPct(c.win_rate, 0).replace('+', '')} <span className="text-text-tertiary">({c.trades})</span></span>)}
          {st.calibration.length > 1 && st.calibration[st.calibration.length - 1].win_rate <= st.calibration[0].win_rate && <span className="text-amber">— your high-confidence trades are not winning more often</span>}</span>}
      </div>}
      <Panel title={editing ? 'Edit entry' : 'New entry'}>
        <form onSubmit={submit} className="space-y-2">
          <div className="grid grid-cols-2 md:grid-cols-7 gap-2">
            <input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} className={inp} aria-label="Date" />
            <input value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase() })} placeholder="Symbol" className={cn(inp, 'font-mono')} aria-label="Symbol" />
            <select value={form.side} onChange={(e) => setForm({ ...form, side: e.target.value })} className={inp} aria-label="Side"><option value="long">Long</option><option value="short">Short</option><option value="idea">Idea only</option></select>
            <input type="number" step="any" min="0" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} placeholder="Quantity" className={cn(inp, 'font-mono')} aria-label="Quantity" />
            <input type="number" step="any" min="0" value={form.entry} onChange={(e) => setForm({ ...form, entry: e.target.value })} placeholder="Entry price" className={cn(inp, 'font-mono')} aria-label="Entry price" />
            <input type="number" step="any" min="0" value={form.exit} onChange={(e) => setForm({ ...form, exit: e.target.value })} placeholder="Exit price (closes it)" className={cn(inp, 'font-mono')} aria-label="Exit price" />
            <input value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} placeholder="Tags, e.g. momentum, earnings" className={inp} aria-label="Tags" />
          </div>
          <textarea value={form.thesis} onChange={(e) => setForm({ ...form, thesis: e.target.value })} rows={2} placeholder="Thesis — why this trade? What would prove you wrong?" className={cn(inp, 'w-full')} aria-label="Thesis" />
          <textarea value={form.premortem} onChange={(e) => setForm({ ...form, premortem: e.target.value })} rows={2} placeholder="Pre-mortem — it is six months on and this trade lost money. What went wrong?" className={cn(inp, 'w-full')} aria-label="Pre-mortem" />
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            <input type="number" step="any" min="0" value={form.stop} onChange={(e) => setForm({ ...form, stop: e.target.value })} placeholder="Stop / invalidation price" className={cn(inp, 'font-mono')} aria-label="Stop price" />
            <input type="number" step="any" min="0" value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} placeholder="Target price" className={cn(inp, 'font-mono')} aria-label="Target price" />
            <select value={form.confidence} onChange={(e) => setForm({ ...form, confidence: e.target.value })} className={inp} aria-label="Confidence"><option value="">Confidence…</option>{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} — {['low', 'some', 'moderate', 'high', 'very high'][n - 1]}</option>)}</select>
            <label className="flex items-center gap-1 text-2xs text-text-tertiary">Review on<input type="date" value={form.review_date} onChange={(e) => setForm({ ...form, review_date: e.target.value })} className={cn(inp, 'flex-1')} aria-label="Review date" /></label>
          </div>
          <textarea value={form.outcome} onChange={(e) => setForm({ ...form, outcome: e.target.value })} rows={2} placeholder="Outcome & lessons (after closing)" className={cn(inp, 'w-full')} aria-label="Outcome" />
          <div className="flex gap-2"><button className="px-3 py-1.5 text-xs bg-bloomberg text-text-inverse">{editing ? 'Save changes' : 'Add to journal'}</button>
            {editing && <button type="button" onClick={() => { setEditing(null); setForm(blank()); }} className="px-3 py-1.5 text-xs border border-border">Cancel</button>}</div>
        </form>
      </Panel>
      <ErrorBox msg={err} />
      {!data ? (err ? null : <Loading />) : data.entries.length === 0 ? <Panel><div className="text-2xs text-text-tertiary">No entries yet. Writing down why you take a trade — and reviewing it later — is one of the most reliable ways to improve.</div></Panel> : (
        <div className="space-y-2">{data.entries.map((r) => (
          <div key={r.id} className="p-3 bg-surface-1 border border-border">
            <div className="mkt-controls flex flex-wrap items-center gap-2 text-2xs">
              <span className="font-mono text-text-tertiary">{r.date}</span>
              {r.symbol && <button onClick={() => onOpen(r.symbol ?? '')} className="font-mono text-text-primary hover:text-bloomberg">{r.symbol}</button>}
              <span className={cn('px-1.5 border uppercase text-[10px]', r.side === 'long' ? 'border-green/50 text-green' : r.side === 'short' ? 'border-red/50 text-red' : 'border-border text-text-tertiary')}>{r.side}</span>
              {r.entry != null && <span className="text-text-secondary font-mono">{r.quantity ? `${r.quantity} @ ` : '@ '}{fmtPrice(r.entry)}{r.exit != null && <> → {fmtPrice(r.exit)}</>}</span>}
              {r.return_pct != null && <Chg v={r.return_pct} d={1} />}
              {r.pnl != null && <span className={cn('font-mono', r.pnl >= 0 ? 'text-green' : 'text-red')}>{r.pnl >= 0 ? '+' : ''}{r.pnl.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>}
              <span className={cn('text-[10px]', r.status === 'open' ? 'text-amber' : 'text-text-tertiary')}>{r.status}</span>
              {r.reward_risk != null && <span className="font-mono text-text-tertiary" title="Reward to risk: distance to target ÷ distance to stop">R:R {fixedDp(r.reward_risk, 1)}</span>}
              {r.confidence != null && <span className="text-text-tertiary" title="Confidence when entered (1–5)">{r.confidence}★</span>}
              {r.review_due ? <span className="text-amber">review due</span> : r.review_date && r.status === 'open' ? <span className="text-text-tertiary">review {r.review_date}</span> : null}
              {r.tags.map((t: string) => <span key={t} className="px-1.5 bg-surface-3 text-text-secondary text-[10px]">{t}</span>)}
              <span className="ml-auto flex gap-2"><button onClick={() => edit(r)} className="text-text-tertiary hover:text-text-primary">Edit</button><button onClick={() => del(r.id)} className="text-text-tertiary hover:text-red">Delete</button></span>
            </div>
            {r.thesis && <p className="mt-1.5 text-xs text-text-primary whitespace-pre-line">{r.thesis}</p>}
            {r.premortem && <p className="mt-1 text-xs text-text-secondary whitespace-pre-line"><span className="text-text-tertiary">Pre-mortem: </span>{r.premortem}</p>}
            {r.outcome && <p className="mt-1 text-xs text-text-secondary whitespace-pre-line"><span className="text-text-tertiary">Outcome: </span>{r.outcome}</p>}
          </div>))}</div>
      )}
    </div>
  );
}


/** Team notes on a symbol or a panel: visible to every signed-in colleague, deletable by the author. */
export function TeamNotes({ target, title = 'Team notes' }: { target: string; title?: string }) {
  const [notes, setNotes] = useState<TeamNote[] | null>(null);
  const [text, setText] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => call(`/api/v1/mkt/notes?target=${encodeURIComponent(target)}`).then((j) => setNotes(j.notes)).catch((e) => setErr(e.message)), [target]);
  useEffect(() => { load(); }, [load]);
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    try { await call('/api/v1/mkt/notes', 'POST', { target, text }); setText(''); load(); } catch (e2) { setErr(errorMessage(e2)); }
  };
  const del = async (id: number) => { try { await call(`/api/v1/mkt/notes/${id}`, 'DELETE'); load(); } catch (e2) { setErr(errorMessage(e2)); } };
  return (
    <Panel title={`${title} · ${target}`}>
      <form onSubmit={add} className="flex gap-2 mb-2">
        <input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} placeholder="Add a note for the team…" className={cn(inp, 'flex-1')} />
        <button className="px-3 py-1 text-xs bg-bloomberg text-text-inverse">Post</button>
      </form>
      <ErrorBox msg={err} />
      {!notes ? null : notes.length === 0 ? <div className="text-2xs text-text-tertiary">No notes yet.</div> : (
        <ul className="space-y-1.5">{notes.map((n) => (
          <li key={n.id} className="text-xs">
            <div className="flex items-center gap-2 text-2xs text-text-tertiary"><span className="text-text-secondary">{n.author}</span>{localStamp(n.created_at)}
              <button onClick={() => del(n.id)} className="ml-auto hover:text-red" aria-label="Delete note" title="Only the author can delete"><Trash2 className="w-3 h-3" /></button></div>
            <div className="text-text-primary whitespace-pre-wrap">{n.text}</div>
          </li>))}</ul>)}
    </Panel>
  );
}
