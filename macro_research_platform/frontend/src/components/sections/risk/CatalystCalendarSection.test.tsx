import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CatalystCalendarSection } from './CatalystCalendarSection';
import { byWeek, weekOf } from './Catalysts.lib';

const ev = (o: object) => ({ date: '2026-12-09', kind: 'earnings', title: 'NVDA earnings', position: { symbol: 'NVDA', market_value: 360000, weight: 0.036, books: ['Equity'] }, ...o });
const resp = { from: '2026-11-25', to: '2027-01-09', days: 45, nav: 10_000_000, holdings: 3, gross: 734000, at_stake_total: 28800, no_earnings_date: ['INTC'],
  note: 'Money at stake = …', biggest: [ev({ implied_move: 0.08, at_stake: 28800 })],
  events: [ev({ date: '2026-12-02', kind: 'ex_dividend', title: 'INTC ex-dividend', detail: 'last dividend 0.125 per share', cash: -625, cash_currency: 'USD' }),
    ev({ kind: 'macro', title: 'FOMC decision', position: null, time: '14:00' }), ev({ implied_move: 0.08, at_stake: 28800, detail: 'EPS est. 1.10' }),
    ev({ date: '2026-12-15', kind: 'pitch_catalyst', title: 'NVDA: GTC keynote', detail: 'pitch #7 (approved) · scheduled' })] };
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const urls: string[] = [];
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string) => { urls.push(u); return new Response(JSON.stringify(resp), { status: 200 }); }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('weeks start on Monday and events group by week', () => {
  expect([weekOf('2026-11-25'), weekOf('2026-11-30'), weekOf('2026-12-06')]).toEqual(['2026-11-23', '2026-11-30', '2026-11-30']);
  expect(byWeek(resp.events as never).map(([w, e]) => [w, e.length])).toEqual([['2026-11-30', 1], ['2026-12-07', 2], ['2026-12-14', 1]]);
});

it('shows money at stake, each week, dividends a short pays, and changes the window', async () => {
  await act(async () => root.render(<CatalystCalendarSection />));
  await flush();
  const t = host.textContent ?? '';
  expect(urls[0]).toBe('/api/v1/fund/catalysts?days=45');
  expect(t).toContain('28,800');
  expect(t).toContain('0.29% of NAV');
  expect(t).toContain('±8.0%');
  expect(t).toContain('−625 USD dividend');
  expect(t).toContain('whole book');
  expect(t).toContain('No upcoming report date published yet: INTC');
  await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent === '90 days') as HTMLButtonElement).click(); });
  await flush();
  expect(urls.at(-1)).toBe('/api/v1/fund/catalysts?days=90');
});
