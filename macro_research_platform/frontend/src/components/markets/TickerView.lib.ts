import { useJSON } from './shared.lib';


export function useQuote(symbol: string) {
  return useJSON<any>(`/api/v1/mkt/quote/${encodeURIComponent(symbol)}`, 60000);
}
