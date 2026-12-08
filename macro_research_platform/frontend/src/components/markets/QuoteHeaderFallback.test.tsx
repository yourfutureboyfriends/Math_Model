import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { QuoteHeader } from './TickerView';
import type { MarketQuote } from '@/types/markets/quote';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

const base = { symbol: 'AAPL', name: 'Apple Inc.', type: 'Stock', exchange: null, currency: 'USD', price: 354.07, previous_close: 349.08, change: 4.99, change_pct: 0.0143 } as unknown as MarketQuote;

it('says when the price comes from a backup source, and stays quiet otherwise', async () => {
  await act(async () => root.render(<QuoteHeader d={{ ...base, source: 'Massive daily close (end of day, stored)', as_of: '2026-11-24',
    fallback: { source: 'massive', reason: 'Yahoo is rate-limiting this server — try again in a minute.' } } as MarketQuote} />));
  expect(host.textContent).toContain('Backup price: Massive daily close (end of day, stored) (close 2026-11-24) — Yahoo is unavailable');
  expect(host.querySelector('[title^="Yahoo is rate-limiting"]')).not.toBeNull();
  await act(async () => root.render(<QuoteHeader d={{ ...base, source: 'Yahoo Finance' } as MarketQuote} />));
  expect(host.textContent).not.toContain('Backup price');
});
