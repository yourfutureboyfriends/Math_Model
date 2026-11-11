import type { MarketQuote } from '@/types/markets/quote';
import { useJSON } from './shared.lib';


export function useQuote(symbol: string) {
  return useJSON<MarketQuote>(`/api/v1/mkt/quote/${encodeURIComponent(symbol)}`, 60000);
}
