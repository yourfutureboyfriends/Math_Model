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
