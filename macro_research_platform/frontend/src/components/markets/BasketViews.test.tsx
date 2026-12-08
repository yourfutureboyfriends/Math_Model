import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { BasketView } from './BasketViews';
import { EMPTY_DEF, boundedNumber, definitionProblem, formatMembers, parseMembers, seriesCsv, weightSum } from './BasketViews.lib';
import type { BasketResult } from './BasketViews.lib';
import { targetHash, targetLabel } from './TeamViews.lib';

vi.mock('@/components/charts/EChart', () => ({ EChart: ({ ariaLabel }: { ariaLabel: string }) => <div data-chart={ariaLabel} /> }));

const saved = { id: 7, name: 'Asia tech', owner: 'pm', note: 'idea book', created_at: '2026-11-20T10:00:00+00:00', updated_at: '2026-11-24T10:00:00+00:00', mine: false,
  definition: { members: [{ symbol: '0700.HK', weight: null }, { symbol: '005930.KS', weight: null }], weighting: 'equal', rebalance: 'quarterly', currency: 'usd', benchmark: 'AAXJ' } };
const result: BasketResult = {
  definition: saved.definition as BasketResult['definition'], start: '2023-11-24', as_of: '2026-11-24', level: 131.5, period: '3y',
  stats: { total_return: 0.315, annual_return: 0.096, annual_vol: 0.24, max_drawdown: -0.21, return_to_vol: 0.4, beta: 1.1, correlation: 0.8, tracking_error: 0.12, benchmark_return: 0.2, excess_return: 0.115 },
  windows: { '1d': 0.004, '1m': -0.02, '3m': 0.05, ytd: 0.1, '1y': 0.12, period: 0.315 },
  members: [
    { symbol: '0700.HK', currency: 'HKD', currency_assumed: false, target_weight: 0.5, current_weight: 0.45, return: 0.2, contribution: 0.1, contribution_3m: 0.01, risk_contribution: 0.4, last_price: 341.6, since: '2023-11-24' },
    { symbol: '005930.KS', currency: 'KRW', currency_assumed: false, target_weight: 0.5, current_weight: 0.55, return: 0.43, contribution: 0.215, contribution_3m: 0.04, risk_contribution: 0.6, last_price: 70000, since: '2023-11-24' }],
  cash: { weight: 0, contribution: 0 }, rebalances: [{ date: '2023-11-24' }, { date: '2024-01-02' }],
  series: [{ date: '2023-11-24', level: 100, benchmark: 100 }, { date: '2026-11-24', level: 131.5, benchmark: 120 }],
  correlation: { symbols: ['0700.HK', '005930.KS'], matrix: [[1, 0.41], [0.41, 1]] }, fx: ['HKD=X', 'KRW=X'], notes: ['One-day moves over 40% — check'], method: 'Total-return index.', source: 'Yahoo Finance',
  basket: { id: 7, name: 'Asia tech', owner: 'pm', mine: false, updated_at: '', note: '' },
};
const calls: { url: string; method: string; body?: unknown }[] = [];
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent === label) as HTMLButtonElement;
const type = async (el: HTMLTextAreaElement | HTMLInputElement, v: string) => act(async () => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value')!.set!.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
});

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push({ url, method, body: init?.body ? JSON.parse(init.body as string) : undefined });
    const json = url === '/api/v1/baskets' && method === 'GET' ? { baskets: [saved] }
      : url.startsWith('/api/v1/baskets/7/index') || url === '/api/v1/baskets/preview' ? result
        : url.startsWith('/api/v1/team') ? { threads: [], members: [] }
          : url === '/api/v1/baskets' ? { ...saved, id: 8, name: 'Mine', owner: 'analyst', mine: true } : {};
    return { ok: true, status: 200, json: async () => json };
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('reads members with optional percent weights and shorts, and writes them back', () => {
  const p = parseMembers('aapl 30\nMSFT: 25%\n0700.HK, TSLA -10\n\n???');
  expect(p.members).toEqual([{ symbol: 'AAPL', weight: 0.3 }, { symbol: 'MSFT', weight: 0.25 }, { symbol: '0700.HK', weight: null }, { symbol: 'TSLA', weight: -0.1 }]);
  expect(p.errors).toEqual(['???']);
  expect(formatMembers(p.members)).toBe('AAPL 30\nMSFT 25\n0700.HK\nTSLA -10');
  expect(weightSum(p.members)).toBe(45);
  expect(definitionProblem({ ...EMPTY_DEF, weighting: 'custom', members: p.members })).toMatch('every member');
  expect(definitionProblem({ ...EMPTY_DEF, members: [{ symbol: 'A', weight: null }, { symbol: 'A', weight: null }] })).toMatch('twice');
  expect(seriesCsv(result).split('\n')).toEqual(['date,basket,AAXJ', '2023-11-24,100,100', '2026-11-24,131.5,120']);
  expect(targetHash('basket:7')).toBe('#mkt/bskt');
  expect(targetLabel('basket:7')).toBe('Basket #7');
  expect([boundedNumber('', 0, 5), boundedNumber('x', 0, 5), boundedNumber('6', 0, 5), boundedNumber('2.5', 0, 5)]).toEqual([null, null, null, 2.5]);
});

it("opens a fund basket, runs it, shows attribution and correlations; someone else's basket can only be copied", async () => {
  await act(async () => root.render(<BasketView />));
  await flush();
  await act(async () => { (Array.from(host.querySelectorAll('li button')).find((b) => b.textContent?.startsWith('Asia tech')) as HTMLButtonElement).click(); });
  await flush();
  expect(calls.some((c) => c.url === '/api/v1/baskets/7/index?period=3y')).toBe(true);
  expect(host.textContent).toContain('131.50');
  expect(host.textContent).toContain('AAXJ +20.0% · excess +11.5%');
  expect(host.textContent).toContain('005930.KS');
  expect(host.textContent).toContain('0.41');                                              // correlation matrix
  expect(host.textContent).toContain('One-day moves over 40%');
  expect(host.textContent).toContain('Discussion of Asia tech');
  expect(host.querySelector('button[aria-label="Delete basket"]')).toBeNull();               // not mine
  expect(btn('Save a copy').disabled).toBe(true);                                            // same name: rename first
  await type(host.querySelector('input[aria-label="Basket name"]') as HTMLInputElement, 'Mine');
  expect(btn('Save a copy').disabled).toBe(false);
  await act(async () => { btn('Save a copy').click(); });
  await flush();
  expect(calls.find((c) => c.method === 'POST' && c.url === '/api/v1/baskets')?.body).toMatchObject({ name: 'Mine', definition: { members: saved.definition.members, benchmark: 'AAXJ' } });
  expect(host.textContent).toContain('Saved Mine in this fund.');
});

it('an edited definition runs as a preview with the chosen period', async () => {
  await act(async () => root.render(<BasketView />));
  await flush();
  await type(host.querySelector('textarea[aria-label="Members"]') as HTMLTextAreaElement, 'SPY 60\nTLT 40');
  await act(async () => { btn('Run').click(); });
  await flush();
  await act(async () => { btn('5y').click(); });
  await flush();
  const pv = calls.filter((c) => c.url === '/api/v1/baskets/preview');
  expect(pv.at(-1)?.body).toEqual({ period: '5y', definition: { members: [{ symbol: 'SPY', weight: 0.6 }, { symbol: 'TLT', weight: 0.4 }], weighting: 'equal', rebalance: 'quarterly', currency: 'usd', benchmark: 'SPY' } });
  expect(host.textContent).toContain('weights sum to 100%');
});

it('costs, withholding and market-value weights go into the definition; a saved basket can be charted and alerted', async () => {
  await act(async () => root.render(<BasketView />));
  await flush();
  await type(host.querySelector('textarea[aria-label="Members"]') as HTMLTextAreaElement, 'AAPL\nMSFT');
  await type(host.querySelector('input[aria-label="Trading cost in basis points"]') as HTMLInputElement, '10');
  await type(host.querySelector('input[aria-label="Dividend withholding in percent"]') as HTMLInputElement, '15');
  const w = host.querySelector('select[aria-label="Weighting"]') as HTMLSelectElement;
  await act(async () => { w.value = 'market_cap'; w.dispatchEvent(new Event('change', { bubbles: true })); });
  await act(async () => { btn('Run').click(); });
  await flush();
  expect(calls.filter((c) => c.url === '/api/v1/baskets/preview').at(-1)?.body).toMatchObject({ definition: { weighting: 'market_cap', cost_bps: 10, withholding: 0.15 } });
  await type(host.querySelector('input[aria-label="Trading cost in basis points"]') as HTMLInputElement, '900');
  expect(host.textContent).toContain('Trading cost is 0–200 bp.');
  expect(btn('Run').disabled).toBe(true);
  await act(async () => { (Array.from(host.querySelectorAll('li button')).find((b) => b.textContent?.startsWith('Asia tech')) as HTMLButtonElement).click(); });
  await flush();
  expect(host.textContent).toContain('BSKT-7');
  await act(async () => { btn('Set alert').click(); });
  await flush();
  expect(calls.find((c) => c.url === '/api/v1/baskets/7/alert')?.body).toEqual({ metric: 'dd', kind: 'field_below', value: -10 });
  expect(host.textContent).toContain('Alert set');
});
