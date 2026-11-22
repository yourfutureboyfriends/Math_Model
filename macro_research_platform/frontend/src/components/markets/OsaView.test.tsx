import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

// Labelled fixture: a two-strike option chain, not market data.
const state = vi.hoisted(() => ({ data: null as unknown }));
vi.mock('./shared.lib', async () => ({ ...(await vi.importActual<typeof import('./shared.lib')>('./shared.lib')), useJSON: () => ({ data: state.data, loading: false, error: null, retry: vi.fn() }) }));
vi.mock('@/components/charts/EChart', () => ({ EChart: () => <div data-chart /> }));
import { OsaView } from './AnalyticsViews';

const row = (strike: number, bid: number, ask: number, last: number | null = null) => ({ strike, bid, ask, last, iv: null, delta: 0.5, gamma: 0.01, theta: -0.02, vega: 0.1 });
const chain = (atm_iv: number | null, quotedUpper = true) => ({ underlying: 100, days: 30, sessions: 21, rate: 0.045, dividend_yield: 0.01, atm_iv, expiry: '2026-12-18',
  expirations: ['2026-12-18'], calls: [row(100, 3, 3.2), quotedUpper ? row(105, 1, 1.2) : row(105, 0, 0, null)], puts: [row(100, 2.8, 3), row(95, 1, 1.2)] });

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('prices a quoted spread and states its assumptions', async () => {
  state.data = chain(0.25);
  await act(async () => root.render(<OsaView symbol="TEST" />));
  expect(host.textContent).toContain('Net debit');
  expect(host.textContent).toContain('risk-free rate 4.50%');
  expect(host.textContent).not.toContain('no quote');
});

it('never prices an unquoted leg at zero', async () => {
  state.data = chain(0.25, false);
  await act(async () => root.render(<OsaView symbol="TEST" />));
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('No price for call 105');
  expect(host.textContent).not.toContain('Net debit');
  expect(host.textContent).toContain('no quote');
});

it('does not invent a volatility when none is reported', async () => {
  state.data = chain(null);
  await act(async () => root.render(<OsaView symbol="TEST" />));
  expect(host.textContent).toContain('— (no implied vol)');
  expect(host.textContent).toContain('unavailable — not computed');
});

it('names the kind of data failure', async () => {
  const { classifyFailure } = await vi.importActual<typeof import('./shared.lib')>('./shared.lib');
  expect(classifyFailure(403, 'x')).toMatch(/^Not permitted/);
  expect(classifyFailure(429, 'x')).toMatch(/^Rate limited/);
  expect(classifyFailure(503, 'x')).toMatch(/^Source unavailable \(HTTP 503\)/);
  expect(classifyFailure(undefined, 'Failed to fetch', true)).toMatch(/^Source unreachable/);
  expect(classifyFailure(404, 'No options listed')).toBe('No options listed');      // not applicable stays neutral
});

it('hands the priced legs and their expiry to Quant Lab', async () => {
  const data = chain(0.25);
  state.data = { ...data, calls: data.calls.map(r => ({ ...r, contract: 'TEST-C' + r.strike })) };
  const review = vi.fn();
  await act(async () => root.render(<OsaView symbol="TEST" onReview={review} />));
  const button = Array.from(host.querySelectorAll('button')).find(b => b.textContent === 'Review spread in Quant Lab')!;
  act(() => button.click());
  expect(review).toHaveBeenCalledWith(expect.objectContaining({
    symbol: 'TEST', expiry: data.expiry, debit: 200,
    legs: [
      { contract: 'TEST-C100', side: 1, qty: 1, premium: 3.1 },
      { contract: 'TEST-C105', side: -1, qty: 1, premium: 1.1 },
    ],
  }));
});

it('keeps expiry selection usable when an expiry has no contracts', async () => {
  state.data = { ...chain(null), calls: [], puts: [] };
  await act(async () => root.render(<OsaView symbol="TEST" />));
  expect(host.querySelector('[role="status"]')?.textContent).toContain('No contracts');
  expect(host.querySelector('select[aria-label="Expiry"]')).toBeTruthy();
});

it('offers only listed call strikes and drops an edited entry when its quote disappears', async () => {
  state.data = chain(0.25);
  await act(async () => root.render(<OsaView symbol="TEST" />));
  const select = host.querySelector<HTMLSelectElement>('[aria-label="Leg 1 strike"]')!;
  expect(Array.from(select.options, option => option.value)).toEqual(['100', '105']);
  act(() => select.dispatchEvent(new Event('change', { bubbles: true })));
  state.data = chain(0.25, false);
  await act(async () => root.render(<OsaView symbol="TEST" />));
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('No price for call 105');
  expect(host.textContent).not.toContain('Net debit');
});
