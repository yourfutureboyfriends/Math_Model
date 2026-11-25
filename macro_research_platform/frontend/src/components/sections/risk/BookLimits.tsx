// Per-book risk limits editor: gross, |net|, largest name and top-5 for one book, as % of the fund's NAV. Saving needs
// the risk role (audit-logged); the limits are checked with the firm's and in every pre-trade check for that book.
import { useCallback, useEffect, useState } from 'react';
import { actorHeaders } from '@/lib/actor';
import { type BookLimitsResponse, type Draft, fromDraft, toDraft } from './BookLimits.lib';

const inp = 'w-16 bg-surface-2 border border-border px-1.5 py-0.5 text-xs font-mono';

export function BookLimits({ onSaved }: { onSaved: () => void }) {
  const [d, setD] = useState<BookLimitsResponse | null>(null);
  const [book, setBook] = useState('');
  const [draft, setDraft] = useState<Draft>({});
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    const r = await fetch('/api/v1/risk/book-limits', { headers: actorHeaders() });
    if (r.ok) setD(await r.json());
  }, []);
  useEffect(() => { void load(); }, [load]);
  const metrics = d ? Object.keys(d.metrics) : [];
  const books = d ? Array.from(new Set([...d.books, ...Object.keys(d.limits)])).sort() : [];
  const pick = (b: string) => { setBook(b); setMsg(null); setErr(null); if (d) setDraft(toDraft(d.limits[b], Object.keys(d.metrics))); };
  const save = async (clear = false) => {
    setMsg(null); setErr(null);
    const { body, error } = clear ? { body: {}, error: null } : fromDraft(draft);
    if (error) { setErr(error); return; }
    if (!book.trim()) { setErr('Pick or type a book.'); return; }
    const r = await fetch(`/api/v1/risk/book-limits/${encodeURIComponent(book.trim())}`, {
      method: 'PUT', headers: actorHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { setErr(r.status === 403 ? 'Only the risk role can change limits.' : typeof j.detail === 'string' ? j.detail : `HTTP ${r.status}`); return; }
    setMsg(Object.keys(j.limits ?? {}).length ? `Saved limits for ${j.book}.` : `Removed the limits for ${j.book}.`);
    await load(); onSaved();
  };
  if (!d) return null;
  return (
    <div className="p-3 bg-surface-1 border border-border">
      <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2">Limits by book</div>
      <div className="flex flex-wrap items-center gap-2 text-xs mb-2">
        <select aria-label="Book" value={books.includes(book) ? book : ''} onChange={(e) => pick(e.target.value)} className="bg-surface-2 border border-border px-2 py-1 text-xs">
          <option value="">Choose a book…</option>
          {books.map((b) => <option key={b} value={b}>{b}{d.limits[b] ? ' · limited' : ''}</option>)}
        </select>
        <input aria-label="New book name" placeholder="or a new book" value={books.includes(book) ? '' : book} onChange={(e) => { setBook(e.target.value); setDraft(toDraft(undefined, metrics)); }}
          className="w-36 bg-surface-2 border border-border px-2 py-1 text-xs" />
        <span className="text-2xs text-text-tertiary">{d.basis} Leave both boxes empty for no limit.</span>
      </div>
      {book && <table className="text-xs">
        <thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal pr-3">Limit</th><th className="font-normal">Soft % NAV</th><th className="font-normal">Hard % NAV</th></tr></thead>
        <tbody>{metrics.map((m) => <tr key={m}>
          <td className="pr-3 text-text-secondary">{d.metrics[m].label}</td>
          <td className="px-1"><input aria-label={`${d.metrics[m].label} soft`} value={draft[m]?.soft ?? ''} onChange={(e) => setDraft({ ...draft, [m]: { ...draft[m], soft: e.target.value } })} className={inp} /></td>
          <td className="px-1"><input aria-label={`${d.metrics[m].label} hard`} value={draft[m]?.hard ?? ''} onChange={(e) => setDraft({ ...draft, [m]: { ...draft[m], hard: e.target.value } })} className={inp} /></td>
        </tr>)}</tbody>
      </table>}
      {book && <div className="flex items-center gap-2 mt-2">
        <button type="button" onClick={() => void save()} className="px-3 py-1 text-xs border border-bloomberg text-bloomberg hover:bg-bloomberg/10">Save {book}</button>
        {d.limits[book] && <button type="button" onClick={() => void save(true)} className="px-3 py-1 text-xs border border-border text-text-secondary">Remove limits</button>}
        {msg && <span className="text-2xs text-green">{msg}</span>}{err && <span className="text-2xs text-red">{err}</span>}
      </div>}
    </div>
  );
}
