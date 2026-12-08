import { StrictMode, act } from 'react'; import { createRoot } from 'react-dom/client'; import { afterEach, beforeEach, expect, it, vi } from 'vitest';
const calls = vi.hoisted(() => [] as { url: string; body: unknown }[]);
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'pe-test' } }) }));
vi.mock('./peShared.lib', async (load) => {
  const real = await load<typeof import('./peShared.lib')>();
  return { ...real, api: vi.fn(async (url: string, body?: unknown) => {
    calls.push({ url, body });
    if (url.includes('/pe/defaults')) { await new Promise((r) => setTimeout(r, 5)); return { inputs: { name: 'Illustrative target', currency: 'USD', revenue: 500, ebitda: 100, cash: 0, debt: 0, symbol: null, tranches: [], cases: {}, years: 7 } }; }
    if (url.includes('/pe/lbo')) throw new real.ApiError('An LBO needs positive EBITDA (LTM).', 400);
    if (url.includes('/pe/deals')) return { deals: [] };
    return {};
  }) };
});
import { PENDING_PRIVATE_KEY } from './peShared.lib';
import { Workbench } from './Workbench';
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); sessionStorage.clear(); });

it('a private company handed off under StrictMode keeps its own inputs, not the illustrative defaults', async () => {
  sessionStorage.setItem(PENDING_PRIVATE_KEY, JSON.stringify({ name: 'SOLAR', currency: 'EUR', identity: { jurisdiction: 'FR', registry: 'fr_sirene', number: '519666820' } }));
  await act(async () => root.render(<StrictMode><Workbench /></StrictMode>));
  await act(async () => { await new Promise((r) => setTimeout(r, 1500)); });
  const field = (t: string) => Array.from(host.querySelectorAll('label')).find((l) => l.textContent?.trim().startsWith(t));
  expect(field('Revenue')?.textContent).toContain('EUR');                         // the company's currency, not the template's USD
  expect((field('Revenue')?.querySelector('input') as HTMLInputElement).value).toBe('');
  expect((field('EBITDA')?.querySelector('input') as HTMLInputElement).value).toBe('');
  expect(host.textContent).toContain('FR fr_sirene 519666820 (private; no market data)');
  expect(host.textContent).toContain('Private company opened as a new, unsaved model without market data');
  expect(sessionStorage.getItem(PENDING_PRIVATE_KEY)).toBeNull();
});

it('a hand-off fills a compatible filed figure, leaves EBITDA blank with a reason and never touches a kept draft', async () => {
  const kept = JSON.stringify({ inputs: { name: 'My earlier model', revenue: 999, ebitda: 99 }, sources: null, deal: { name: 'Mine' } });
  sessionStorage.setItem('pe.draft:pe-test:main', kept);
  sessionStorage.setItem(PENDING_PRIVATE_KEY, JSON.stringify({ name: 'SOLAR', currency: 'EUR', identity: { jurisdiction: 'FR', registry: 'fr_sirene', number: '519666820' },
    financial_evidence: [{ metric: 'revenue', value: 8858, currency: 'EUR', units: 'currency units', period: 'FY 2017', kind: 'filed_financial_statements', source: "Recherche d'entreprises" }] }));
  await act(async () => root.render(<StrictMode><Workbench /></StrictMode>));
  await act(async () => { await new Promise((r) => setTimeout(r, 1500)); });
  const field = (t: string) => Array.from(host.querySelectorAll('label')).find((l) => l.textContent?.trim().startsWith(t));
  expect((field('Revenue')?.querySelector('input') as HTMLInputElement).value).not.toBe('');
  expect((field('EBITDA')?.querySelector('input') as HTMLInputElement).value).toBe('');
  expect(host.textContent).toContain('FY 2017 EUR, filed financial statements');
  expect(host.textContent).toContain('reports no EBITDA');
  expect(Object.values(sessionStorage).includes(kept)).toBe(true);
});
