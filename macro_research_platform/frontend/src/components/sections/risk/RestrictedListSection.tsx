/**
 * Restricted List — the fund's restricted list and watch list (compliance). Everyone in the fund sees the restricted
 * names (never the reasons) and can check a symbol before writing a ticket; orders in a restricted name are blocked at
 * the pre-trade check. Compliance (the risk role) also keeps the confidential watch list, sees the reasons, the change
 * log, and the watch-list orders to review. Backend: /api/v1/compliance/* (api/restricted_list.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { type ListEvent, type ListsResponse, type WatchItem, isCompliance, splitSymbols } from './RestrictedList.lib';
import { SanctionsBox } from './SanctionsBox';

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const when = (s?: string | null) => (s ? s.slice(0, 10) : '');

export function RestrictedListSection() {
  const [d, setD] = useState<ListsResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [hit, setHit] = useState<{ symbol: string; restricted: boolean; watch?: boolean; version: number } | null>(null);
  const [form, setForm] = useState({ list: 'restricted', symbol: '', aliases: '', reason: '', expires_on: '' });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [reviews, setReviews] = useState<WatchItem[]>([]);
  const [hist, setHist] = useState<ListEvent[] | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setErr(null);
    try {
      const r = await apiCall<ListsResponse>('/api/v1/compliance/lists');
      setD(r);
      if (isCompliance(r)) setReviews((await apiCall<{ items: WatchItem[] }>('/api/v1/compliance/watch-reviews')).items);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const run = async (fn: () => Promise<string | void>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { const m = await fn(); if (m) setMsg(m); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const check = () => run(async () => {
    setHit(await apiCall(`/api/v1/compliance/check?symbol=${encodeURIComponent(q.trim())}`));
  });
  const add = () => run(async () => {
    const e = await apiCall<{ symbol: string; list: string; version: number; held?: number }>('/api/v1/compliance/lists', 'POST', {
      list: form.list, symbol: form.symbol.trim(), reason: form.reason, aliases: splitSymbols(form.aliases),
      expires_on: form.expires_on || null });
    setForm({ ...form, symbol: '', aliases: '', reason: '', expires_on: '' });
    return `${e.symbol} added to the ${e.list} list (version ${e.version})` + (e.held ? ` — the fund holds ${e.held}; that position is now frozen.` : '.');
  });
  const remove = (id: number) => run(async () => {
    await apiCall(`/api/v1/compliance/lists/${id}/remove`, 'POST', { note: notes[`e${id}`] ?? '' });
    return 'Removed; the change is in the log.';
  });
  const review = (id: number) => run(async () => {
    await apiCall(`/api/v1/compliance/watch-reviews/${id}`, 'POST', { note: notes[`w${id}`] ?? '' });
    return 'Reviewed.';
  });
  const showHistory = () => run(async () => { setHist((await apiCall<{ events: ListEvent[] }>('/api/v1/compliance/lists/history')).events); });

  const comp = d && isCompliance(d) ? d : null;
  const restricted = comp ? comp.entries.filter((e) => e.list === 'restricted') : d && !isCompliance(d) ? d.restricted : [];
  const watch = comp ? comp.entries.filter((e) => e.list === 'watch') : [];
  return (
    <section id="restricted-list" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Restricted List</h2>
        <span className="text-2xs text-text-tertiary ml-2">Names the fund may not trade — checked on every order{d ? ` · list version ${d.version}` : ''}</span></div>
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {!d && !err && <div className="text-xs text-text-tertiary">Loading the lists…</div>}
      {d && <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Symbol to check" className={input} placeholder="Check a symbol" value={q} onChange={(e) => { setQ(e.target.value); setHit(null); }}
            onKeyDown={(e) => { if (e.key === 'Enter' && q.trim()) void check(); }} />
          <button type="button" className={button} disabled={busy || !q.trim()} onClick={() => void check()}>Check</button>
          {hit && <span className={cn('text-xs', hit.restricted ? 'text-red' : 'text-green')}>
            {hit.restricted ? `${hit.symbol} is restricted — no trading. Ask compliance.` : `${hit.symbol} is not restricted.`}
            {hit.watch ? ' On the watch list (orders go to review).' : ''}</span>}
        </div>

        <div className="bg-surface-1 border border-border">
          <div className="px-2 py-1 text-2xs uppercase tracking-wider text-text-tertiary border-b border-border-subtle">Restricted ({restricted.length})</div>
          {!restricted.length && <div className="px-2 py-2 text-xs text-text-tertiary">No restricted names.</div>}
          {restricted.map((e) => <div key={'id' in e ? e.id : e.symbol} className="flex flex-wrap items-baseline gap-x-3 px-2 py-1 text-xs border-b border-border-subtle last:border-0">
            <span className="font-mono text-red w-20">{e.symbol}</span>
            {!!e.aliases.length && <span className="text-2xs text-text-tertiary">also {e.aliases.join(', ')}</span>}
            <span className="text-2xs text-text-tertiary">since {when('added_at' in e ? e.added_at : e.since)}{e.expires_on ? ` · until ${e.expires_on}` : ''}</span>
            {'reason' in e && <span className="text-2xs text-text-secondary">{e.reason}</span>}
            {'held' in e && !!e.held && <span className="text-2xs text-amber">held {e.held} (frozen)</span>}
            {'id' in e && <span className="ml-auto flex gap-1">
              <input aria-label={`Why ${e.symbol} comes off`} className={input} placeholder="Why it comes off" value={notes[`e${e.id}`] ?? ''}
                onChange={(ev) => setNotes({ ...notes, [`e${e.id}`]: ev.target.value })} />
              <button type="button" className={button} disabled={busy || !(notes[`e${e.id}`] ?? '').trim()} onClick={() => void remove(e.id)}>Remove</button></span>}
          </div>)}
        </div>
        <SanctionsBox compliance={!!comp} />
        {!comp && <p className="text-2xs text-text-tertiary">Reasons stay with compliance. An order in a restricted name is blocked when it is written, approved and sent — buys and sells alike, options on it included.</p>}

        {comp && <>
          <div className="bg-surface-1 border border-border">
            <div className="px-2 py-1 text-2xs uppercase tracking-wider text-text-tertiary border-b border-border-subtle">Watch list — confidential ({watch.length})</div>
            {!watch.length && <div className="px-2 py-2 text-xs text-text-tertiary">No names on the watch list.</div>}
            {watch.map((e) => <div key={e.id} className="flex flex-wrap items-baseline gap-x-3 px-2 py-1 text-xs border-b border-border-subtle last:border-0">
              <span className="font-mono text-amber w-20">{e.symbol}</span>
              {!!e.aliases.length && <span className="text-2xs text-text-tertiary">also {e.aliases.join(', ')}</span>}
              <span className="text-2xs text-text-tertiary">since {when(e.added_at)}{e.expires_on ? ` · until ${e.expires_on}` : ''} · {e.added_by}</span>
              <span className="text-2xs text-text-secondary">{e.reason}</span>
              <span className="ml-auto flex gap-1">
                <input aria-label={`Why ${e.symbol} comes off`} className={input} placeholder="Why it comes off" value={notes[`e${e.id}`] ?? ''}
                  onChange={(ev) => setNotes({ ...notes, [`e${e.id}`]: ev.target.value })} />
                <button type="button" className={button} disabled={busy || !(notes[`e${e.id}`] ?? '').trim()} onClick={() => void remove(e.id)}>Remove</button></span>
            </div>)}
          </div>

          <div className="bg-surface-1 border border-border p-2 space-y-2">
            <div className="text-2xs uppercase tracking-wider text-text-tertiary">Add a name</div>
            <div className="flex flex-wrap gap-2">
              <select aria-label="List" className={input} value={form.list} onChange={(e) => setForm({ ...form, list: e.target.value })}>
                <option value="restricted">Restricted (no trading)</option><option value="watch">Watch (trades reviewed)</option></select>
              <input aria-label="Symbol" className={input} placeholder="Symbol" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} />
              <input aria-label="Other symbols for the issuer" className={input} placeholder="Other symbols (GOOG, BRK.A …)" value={form.aliases} onChange={(e) => setForm({ ...form, aliases: e.target.value })} />
              <input aria-label="Expires on" type="date" className={input} value={form.expires_on} onChange={(e) => setForm({ ...form, expires_on: e.target.value })} />
            </div>
            <textarea aria-label="Reason" className={cn(input, 'w-full')} rows={2} placeholder="Reason (kept with compliance, never shown to the desk)" value={form.reason}
              onChange={(e) => setForm({ ...form, reason: e.target.value })} />
            <button type="button" className={button} disabled={busy || !form.symbol.trim() || !form.reason.trim()} onClick={() => void add()}>Add to the {form.list} list</button>
          </div>

          <div className="bg-surface-1 border border-border">
            <div className="px-2 py-1 text-2xs uppercase tracking-wider text-text-tertiary border-b border-border-subtle">Watch-list orders to review ({reviews.length})</div>
            {!reviews.length && <div className="px-2 py-2 text-xs text-text-tertiary">Nothing to review.</div>}
            {reviews.map((w) => <div key={w.id} className="flex flex-wrap items-baseline gap-x-3 px-2 py-1 text-xs border-b border-border-subtle last:border-0">
              <span className="text-text-tertiary">{when(w.at)}</span><span className="font-mono">{w.symbol}</span>
              <span>order #{w.order_id} {w.stage}{w.quantity != null ? ` · ${w.quantity > 0 ? 'buy' : 'sell'} ${Math.abs(w.quantity)}` : ''} · {w.user}</span>
              <span className="text-2xs text-text-tertiary">list v{w.list_version}</span>
              {w.note && <span className="text-2xs text-text-secondary">approver: {w.note}</span>}
              <span className="ml-auto flex gap-1">
                <input aria-label={`Review note for order ${w.order_id}`} className={input} placeholder="Review note" value={notes[`w${w.id}`] ?? ''}
                  onChange={(ev) => setNotes({ ...notes, [`w${w.id}`]: ev.target.value })} />
                <button type="button" className={button} disabled={busy || !(notes[`w${w.id}`] ?? '').trim()} onClick={() => void review(w.id)}>Sign off</button></span>
            </div>)}
            <p className="px-2 py-1 text-2xs text-text-tertiary">The person who placed the order can&apos;t sign it off.</p>
          </div>

          <div>
            <button type="button" className={button} disabled={busy} onClick={() => void showHistory()}>Change log</button>
            {hist && <div className="mt-2 bg-surface-1 border border-border text-xs">
              {hist.map((h) => <div key={h.version} className="flex gap-3 px-2 py-1 border-b border-border-subtle last:border-0">
                <span className="w-10 font-mono text-text-tertiary">v{h.version}</span><span className="w-24 text-text-tertiary">{when(h.at)}</span>
                <span>{h.symbol} {h.action === 'added' ? 'added to' : 'removed from'} the {h.list} list by {h.by}</span>
                {h.note && <span className="text-2xs text-text-tertiary">{h.note}</span>}</div>)}
            </div>}
          </div>
        </>}
      </div>}
    </section>
  );
}
