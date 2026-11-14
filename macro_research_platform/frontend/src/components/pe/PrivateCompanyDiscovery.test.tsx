import { act } from 'react'; import { createRoot } from 'react-dom/client'; import { afterEach, beforeEach, expect, it, vi } from 'vitest';
const state = vi.hoisted(() => ({ requested: [] as string[], feeds: {} as Record<string, any> }));
vi.mock('../markets/shared.lib', () => ({ useJSON: (url: string | null) => { if (url) state.requested.push(url); return { data: url ? state.feeds[url] ?? null : null, loading: false, error: url && state.feeds[url] === undefined ? null : null, retry: vi.fn() }; } }));
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'pe-test' } }) }));
import { PrivateCompanyDiscovery, searchUrl } from './PrivateCompanyDiscovery';
import { InvestmentSourcing, fromRegistry } from './InvestmentSourcing';

const adapter = (configured: boolean) => ({ jurisdictions: [{ jurisdiction: 'GB', name: 'United Kingdom', status: 'adapter', note: '' }], unsupported_note: 'Add a manual record.',
  adapters: { GB: { configured, how: 'Set COMPANIES_HOUSE_API_KEY in .env', env: 'COMPANIES_HOUSE_API_KEY', company_types: { ltd: 'Private limited company (by shares)', plc: 'Public limited company — not necessarily exchange-listed' }, default_types: ['ltd'],
    company_statuses: { active: 'Active', dissolved: 'Dissolved' }, default_statuses: ['active'], limits: { page_size_max: 100, start_max: 5000 }, financial_filters: false, financial_note: 'registry has no financial filters' } } });
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); state.requested = []; state.feeds = { '/api/v1/pe/registry/coverage': adapter(false),
  '/api/v1/pe/sourcing/catalogue': { fields: { company: [], fund: [], property: [] }, checks: { company: [], fund: [], property: [] }, stages: ['Research'], markets: [], sources: [], fund_seeds: [], methodology: [] },
  '/api/v1/pe/opportunities?kind=company': { opportunities: [] } }; host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('default company discovery never requests the public-stock screener', async () => {
  await act(async () => root.render(<InvestmentSourcing kind="company" />));
  expect(host.textContent).toContain('Discover private companies');
  expect(state.requested.some(u => u.includes('/api/v1/mkt/screen') || u.includes('/api/v1/mkt/meta'))).toBe(false);
  expect(host.textContent).not.toContain('Market cap');
});

it('shows a precise set-up state instead of results when the registry key is missing', async () => {
  await act(async () => root.render(<PrivateCompanyDiscovery onPick={vi.fn()} ListedTool={() => <p>listed</p>} />));
  expect(host.textContent).toContain('Set-up needed');
  expect(host.textContent).toContain('COMPANIES_HOUSE_API_KEY');
  expect(host.textContent).toContain('nothing is substituted from the stock screener');
  const search = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.includes('Search register')) as HTMLButtonElement;
  expect(search.disabled).toBe(true);
});

it('builds registry searches with private defaults and a number lookup that ignores other filters', () => {
  const f = { name: 'acme', number: '', location: 'Leeds', sic: '62012, 62020', status: ['active'], types: ['ltd'], from: '2015-01-01', to: '' };
  const u = new URL('http://x' + searchUrl('GB', f, 40));
  expect(u.pathname).toBe('/api/v1/pe/registry/GB/search');
  expect(Object.fromEntries(u.searchParams)).toMatchObject({ name: 'acme', location: 'Leeds', sic: '62012,62020', status: 'active', types: 'ltd', incorporated_from: '2015-01-01', start: '40', size: '20' });
  const n = new URL('http://x' + searchUrl('GB', { ...f, number: '00445790' }, 0));
  expect(n.searchParams.get('number')).toBe('00445790'); expect(n.searchParams.get('name')).toBeNull();
});

it('a registry pick carries identity and evidence but no ticker, price or financial figures', () => {
  const c: any = { identity: { jurisdiction: 'GB', registry: 'companies_house', number: '09999901', key: 'GB:companies_house:09999901' }, name: 'EXAMPLE LTD', number: '09999901',
    sic_codes: ['28990'], source_url: 'https://find-and-update.company-information.service.gov.uk/company/09999901', retrieved_at: '2026-11-14T10:00:00+00:00' };
  const o = fromRegistry(c, { retrieved_at: '2026-11-14T10:00:00+00:00', source: 'Companies House public data API', accounts: { last_made_up_to: '2026-03-31' } });
  expect(o.identity).toEqual({ jurisdiction: 'GB', registry: 'companies_house', number: '09999901' });
  expect(o.registry_snapshot.retrieved_at).toBe('2026-11-14T10:00:00+00:00');
  expect(o.values).toBeUndefined(); expect(JSON.stringify(o)).not.toMatch(/symbol|market_cap|"price"/);
});
