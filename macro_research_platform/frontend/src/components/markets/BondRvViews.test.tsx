import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { BrvResponse, BrvSecurity } from '@/types/markets/research';
import { BrvView } from './BondRvViews';
import { bondLabel, matchesQuery, passesFilter } from './BondRvViews.lib';

const sec = (o: Partial<BrvSecurity>): BrvSecurity => ({ cusip: '91282CAA1', type: 'Note', coupon: 0.0425, maturity: '2035-05-15', price: 99.5,
  years: 8.5, ytm: 0.0478, on_the_run: false, ...o });
const DATA: BrvResponse = {
  price_date: '2026-11-23', settle: '2026-11-24', funding: { rate: 0.043, basis: '3-month bill' }, history_days: 19, debt_statement_date: '2026-10-31',
  reasons: [], on_the_run: ['91282CRX1'], method: 'NSS fit.', caveats: 'Indicative.', source: 'TreasuryDirect', as_of: 'x',
  fits: { nominal: { params: [], n: 281, dropped: 11, rmse_bp: 2.23, range: [1.02, 29.72] }, real: { params: [], n: 46, dropped: 2, rmse_bp: 4.0, range: [1.1, 29.2] } },
  curve: { nominal: [{ years: 1, ytm: 0.045 }, { years: 30, ytm: 0.053 }], real: [] },
  securities: [
    sec({ cusip: '912810FT0', type: 'Bond', coupon: 0.045, maturity: '2036-02-15', years: 9.2, rich_cheap_bp: -25.3, z: -2.7, change_5d_bp: -1.1, carry_roll_3m_pct: 0.202, breakeven_bp: 2.7, outstanding_bn: 26.4, age_years: 20.8 }),
    sec({ cusip: '91282CRX1', coupon: 0.05, maturity: '2036-11-15', years: 10, on_the_run: true, term: 10, rich_cheap_bp: -7.5, z: null, history_n: 3 }),
    sec({ cusip: '912810FF0', type: 'Bond', coupon: 0.0525, maturity: '2028-11-15', years: 2, rich_cheap_bp: 7.6, z: 2.0 }),
    sec({ cusip: '91282CNB3', type: 'Tips', coupon: 0.01625, maturity: '2030-04-15', years: 3.4, rich_cheap_bp: 7.8 }),
    sec({ cusip: '912797AA1', type: 'Bill', coupon: 0, maturity: '2027-01-14', years: 0.14, rich_cheap_bp: null }),
  ],
};
vi.mock('./shared.lib', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./shared.lib')>()),
  useJSON: () => ({ data: DATA, error: null, loading: false }),
}));
vi.mock('@/components/charts/EChart', () => ({ EChart: ({ ariaLabel }: { ariaLabel: string }) => <div data-chart>{ariaLabel}</div> }));

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const rows = () => Array.from(host.querySelectorAll('tbody tr')).map((r) => r.textContent ?? '');
const click = (text: string) => act(() => { Array.from(host.querySelectorAll('button')).find((b) => b.textContent === text)!.click(); });

it('shows the fit quality and lists notes and bonds cheapest first, with the on-the-run flag', async () => {
  await act(async () => root.render(<BrvView />));
  expect(host.textContent).toContain('2.2 bp');
  expect(host.textContent).toContain('281 bonds');
  expect(rows()).toHaveLength(3);                                     // notes & bonds only by default
  expect(rows()[0]).toContain('T 5.250 11/15/28');                    // the cheapest first
  expect(rows()[0]).toContain('+7.6');
  expect(rows().find((r) => r.includes('91282CRX1'))).toContain('OTR 10y');
});

it('switches to TIPS (with the real-curve fit) and to bills', async () => {
  await act(async () => root.render(<BrvView />));
  click('TIPS');
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toContain('TII 1.625 04/15/30');
  expect(host.textContent).toContain('Real curve fit');
  click('Bills');
  expect(rows()[0]).toContain('B 01/14/27');
  expect(rows()[0]).toContain('—');                                  // bills are listed, not scored
});

it('search, filter and labels', () => {
  const s = DATA.securities[0];
  expect(bondLabel(s)).toBe('T 4.500 02/15/36');
  expect(matchesQuery(s, '912810F')).toBe(true);
  expect(matchesQuery(s, '4.5')).toBe(true);
  expect(matchesQuery(s, '4.25')).toBe(false);
  expect(matchesQuery(s, '2036')).toBe(true);
  expect(matchesQuery(s, '02/36')).toBe(true);
  expect(matchesQuery(s, '05/36')).toBe(false);
  expect(passesFilter(s, { kind: 'nominal', minYears: 5, maxYears: 10, otrOnly: false })).toBe(true);
  expect(passesFilter(s, { kind: 'nominal', minYears: 10, maxYears: 31, otrOnly: false })).toBe(false);
  expect(passesFilter(s, { kind: 'nominal', minYears: 0, maxYears: 31, otrOnly: true })).toBe(false);
});
