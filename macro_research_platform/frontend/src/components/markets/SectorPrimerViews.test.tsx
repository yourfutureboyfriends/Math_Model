import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SectorPrimerView } from './SectorPrimerViews';
import { sensWords, sparkPath } from './SectorPrimerViews.lib';

const base = (id: string, etf: string, name: string) => ({
  id, etf, name, notes_date: '2026-11-25', sectors: [{ id: 'tech', etf: 'XLK', name: 'Information technology' }, { id: 'energy', etf: 'XLE', name: 'Energy' }],
  notes: { summary: `${name} summary.`, drivers: ['Crude oil and natural gas prices'], watch: ['Rig counts'], risks: ['Oversupply'], industries: ['Refining'], valuation_note: id === 'tech' ? 'Judge on FFO.' : null },
  performance: { sector: { '1m': -0.128, '3m': -0.036, ytd: 0.379, '1y': 0.394 }, spy: { '1m': -0.054, '3m': -0.056, ytd: 0.062, '1y': 0.086 } },
  sensitivities: { rows: [{ factor: 'oil', label: 'oil, +10%', effect: 0.033, t: 8.2, significant: true },
    { factor: 'dollar', label: 'dollar, +1%', effect: 0.0012, t: 0.4, significant: false }], r2: 0.38, weeks: 155, market_beta: 0.35, reading: 'r' },
  valuation: { sector_pe: 15.1, spy_pe: 22.9, top10_forward_pe_median: 12.6 },
  holdings: { top: [{ symbol: 'XOM', name: 'Exxonmobil Holdings Corp', weight: 0.239, forward_pe: 12.7, op_margin: 11.2, rev_growth: -3.1, market_cap: 5.1e11, change_pct: -0.4 }], count: 22, top10_weight: 0.77 },
  series: [{ id: 'DCOILWTICO', label: 'WTI crude oil price', as_of: '2026-11-17', value: 89.53, change_1y: 0.476, change_kind: 'pct', spark: [60, 70, 89.5] },
    { id: 'DHHNGSP', label: 'Henry Hub', error: 'FRED down' }],
  regime: { available: true, regime: 'Reflation', stance: 'overweight', rationale: 'Inflation beneficiaries', note: 'playbook' },
  news: [{ title: 'OPEC holds output', source: 'Reuters', url: 'https://x', time: '2026-11-24T10:00:00' }],
  errors: {}, source: 'Notes: written for this platform.',
});
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const urls: string[] = [];
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    urls.push(url);
    if (url === '/api/v1/mkt/prmr') return new Response(JSON.stringify({ sectors: base('tech', 'XLK', '').sectors }), { status: 200 });
    const body = url.endsWith('/energy') ? base('energy', 'XLE', 'Energy') : { ...base('tech', 'XLK', 'Information technology'), holdings: undefined, errors: { holdings: 'No full holdings file for XLK.' } };
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('helpers', () => {
  expect(sparkPath([1, 2, 3], 10, 10)).toBe('M0,10 L5,5 L10,0');
  expect(sparkPath([1])).toBeNull();
  expect(sensWords({ factor: 'oil', label: 'oil, +10%', effect: 0.033, t: 8, significant: true })).toBe('When oil moves +10%, the sector beats the market by 3.3% that week.');
  expect(sensWords({ factor: 'rates', label: '10-year yield, +10 bp', effect: -0.004, t: 1, significant: false })).toMatch('lags the market by 0.4% that week (weak');
});

it('switches sector, shows notes beside live data, and reports a missing part', async () => {
  await act(async () => root.render(<SectorPrimerView />));
  await flush(); await flush();
  expect(urls).toContain('/api/v1/mkt/prmr/tech');
  expect(urls).toContain('/api/v1/mkt/prmr');
  expect(host.textContent).toContain('Unavailable now: holdings (No full holdings file for XLK.)');
  expect(host.textContent).toContain('Judge on FFO.');
  await act(async () => { (Array.from(host.querySelectorAll('button[role="tab"]')).find((b) => b.textContent === 'Energy') as HTMLButtonElement).click(); });
  await flush(); await flush();
  const t = host.textContent ?? '';
  expect(urls.at(-1)).toBe('/api/v1/mkt/prmr/energy');
  expect(t).toContain('How the sector works (notes written 2026-11-25)');
  expect(t).toContain('+39.4%');
  expect(t).toContain('overweight');
  expect(t).toContain('oil, +10%+3.30%8.2');
  expect(t).toContain('unavailable: FRED down');
  expect(t).toContain('XOM Exxonmobil Holdings Corp23.9%');
  expect(t).toContain('OPEC holds output');
});
