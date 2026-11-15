import type { Watchlist } from '@/types/markets/quote';
import { apiError } from './shared.lib';
import { useCallback } from 'react';


export async function call(url: string, method = 'GET', body?: unknown) {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(apiError(j, r.status));
  return j;
}
export function useAddToWatchlist() {
  return useCallback(async (symbol: string) => {
    const j = await call('/api/v1/mkt/watchlists');
    const lists = (j.watchlists as Watchlist[]).filter((l) => !l.read_only);
    const target = lists.length === 1 ? lists[0] : lists.find((l) => l.name === window.prompt(`Add ${symbol} to which list?\n${lists.map((l) => l.name).join(', ')}`, lists[0]?.name));
    if (!target) return null;
    if (target.symbols.includes(symbol)) return target.name;
    await call(`/api/v1/mkt/watchlists/${target.id}`, 'PUT', { symbols: [...target.symbols, symbol] });
    return target.name;
  }, []);
}

/** Calendar days between a quote's last bar (YYYY-MM-DD) and today (YYYY-MM-DD); null when either is missing. */
export function quoteAgeDays(date: string | null | undefined, today: string): number | null {
  if (!date || !today) return null;
  const d = Date.parse(`${date}T00:00:00Z`), t = Date.parse(`${today}T00:00:00Z`);
  return Number.isFinite(d) && Number.isFinite(t) ? Math.round((t - d) / 86_400_000) : null;
}

/** A daily close older than a long weekend plus a holiday (4 calendar days) — 2 days for crypto, which trades daily. */
export function isQuoteStale(symbol: string, date: string | null | undefined, today: string): boolean {
  const age = quoteAgeDays(date, today);
  return age != null && age > (symbol.endsWith('-USD') ? 2 : 4);
}

/** Local HH:MM for an ISO timestamp; '' when it is missing or unparseable (never a made-up time). */
export function fmtLocalTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const t = Date.parse(iso);
  return Number.isFinite(t) ? new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
}
