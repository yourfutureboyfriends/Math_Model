import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'cco', role } }) }));
const { LiquidityStressSection } = await import('./LiquidityStressSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const B = (p: number[]) => Object.fromEntries(['1 day', '1 week', '1 month', '1 quarter'].map((k, i) => [k, { days: [1, 5, 21, 63][i], value: p[i] * 1e6, pct_nav: p[i] }]));
const R = { nav: 1000000, horizon_days: 21, participation: 0.2, stress_volume: 0.5, overall: 'WARN', investors: 3, paper: true, thresholds: { ok: 1.5, warn: 1 },
  normal: { buckets: B([0.65, 0.66, 0.71, 0.83]), positions: [], unknown_volume: [], shorts: [], cash: 100000 },
  stressed: { buckets: B([0.65, 0.65, 0.68, 0.74]), positions: [{ symbol: 'SMALL.L', market_value: 300000, days_to_sell: 210 }], unknown_volume: ['NOVOL.L'], shorts: [], cash: 100000 },
  scenarios: [{ name: 'Largest investor redeems (Seed LP)', share: 0.6, amount: 600000, coverage_normal: 1.18, coverage_stressed: 1.13, status: 'WARN' },
    { name: '10% of NAV redeemed', share: 0.1, amount: 100000, coverage_normal: 7.1, coverage_stressed: 6.8, status: 'OK' }],
  history: [{ id: 1, run_at: '2026-11-20T10:00:00', recorded_by: 'cco', overall: 'OK', note: 'Fine.' }] };
let status = 200;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk'; status = 200;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    if (status !== 200) return new Response(JSON.stringify({ detail: "Role 'analyst' cannot do this" }), { status });
    return new Response(JSON.stringify(u.endsWith('/record') ? { overall: 'WARN' } : R), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

it('shows the asset profile, scenarios and records a run', async () => {
  await act(async () => root.render(<LiquidityStressSection />));
  await flush();
  expect(host.textContent).toContain('Volume cut to 50%');
  expect(host.textContent).toContain('68%');
  expect(host.textContent).toContain('Largest investor redeems (Seed LP)');
  expect(host.textContent).toContain('1.13×');
  expect(host.textContent).toContain('counted as unsellable: NOVOL.L');
  expect(host.textContent).toContain('SMALL.L 210 days');
  expect(host.textContent).toContain('cco: Fine.');
  const input = host.querySelector('[aria-label="Stress test conclusion"]') as HTMLInputElement;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'Largest investor covered 1.1x: keep cash above 10%.');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { btn('Record this run').click(); });
  await flush();
  expect(calls.find(([u]) => u.endsWith('/record'))?.[2]).toEqual({ note: 'Largest investor covered 1.1x: keep cash above 10%.' });
});

it('explains a refusal and hides recording from the PM', async () => {
  role = 'pm';
  await act(async () => root.render(<LiquidityStressSection />));
  await flush();
  expect(btn('Record this run')).toBeUndefined();
  act(() => root.unmount()); root = createRoot(host);
  status = 403;
  await act(async () => root.render(<LiquidityStressSection />));
  await flush();
  expect(host.textContent).toContain('Only the PM and compliance see the stress test');
});
