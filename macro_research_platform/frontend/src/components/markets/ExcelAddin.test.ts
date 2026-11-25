// The Excel add-in's own helpers (excel-addin/functions.js): dates, symbols, cells, and the call with the key.
import { createRequire } from 'node:module';
import { expect, it, vi } from 'vitest';

const xl = createRequire(import.meta.url)('../../../../excel-addin/functions.js') as {
  toIsoDate: (v: unknown) => string; toSymbols: (v: unknown) => string; toCells: (v: unknown[][], h?: boolean) => unknown[][];
  query: (p: Record<string, unknown>) => string; call: (path: string, p: Record<string, unknown>, f: typeof fetch) => Promise<{ values: unknown[][] }>; KEY_NAME: string;
};

it('dates, symbols, cells and query strings', () => {
  expect(xl.toIsoDate(45658)).toBe('2025-01-01');                        // an Excel date serial
  expect(xl.toIsoDate('2025-03-31')).toBe('2025-03-31');
  expect(xl.toIsoDate('')).toBe('');
  expect(() => xl.toIsoDate('31/03/2025')).toThrow('YYYY-MM-DD');
  expect(xl.toSymbols('aapl, msft;nvda')).toBe('AAPL,MSFT,NVDA');
  expect(xl.toSymbols([['AAPL'], ['MSFT'], [null]])).toBe('AAPL,MSFT');   // a range
  expect(() => xl.toSymbols('')).toThrow('at least one symbol');
  expect(xl.toCells([['symbol', 'pe'], ['AAPL', null]])).toEqual([['symbol', 'pe'], ['AAPL', '']]);
  expect(xl.toCells([['symbol'], ['AAPL']], false)).toEqual([['AAPL']]);
  expect(xl.query({ symbol: 'A B', start: '', end: undefined, n: 2 })).toBe('symbol=A%20B&n=2');
});

it('calls the Excel API with the saved key and passes the platform\'s error on', async () => {
  localStorage.setItem(xl.KEY_NAME, 'mt_test');
  const f = vi.fn(async () => new Response(JSON.stringify({ values: [['symbol', 'price'], ['SPY', 718.8]] }), { status: 200 }));
  const j = await xl.call('field', { symbols: 'SPY', fields: 'price' }, f as unknown as typeof fetch);
  expect(j.values[1]).toEqual(['SPY', 718.8]);
  expect(f).toHaveBeenCalledWith('/api/xl/v1/field?symbols=SPY&fields=price', { headers: { 'X-MT-Key': 'mt_test' } });
  const bad = vi.fn(async () => new Response(JSON.stringify({ detail: 'This API key is not valid (revoked or unknown).' }), { status: 401 }));
  await expect(xl.call('field', { symbols: 'SPY' }, bad as unknown as typeof fetch)).rejects.toThrow('revoked or unknown');
  localStorage.removeItem(xl.KEY_NAME);
  await expect(xl.call('field', { symbols: 'SPY' }, f as unknown as typeof fetch)).rejects.toThrow('Not connected');
});
