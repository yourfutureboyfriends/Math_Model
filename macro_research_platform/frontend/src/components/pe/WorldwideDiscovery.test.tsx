import { act } from 'react'; import { createRoot } from 'react-dom/client'; import { afterEach, beforeEach, expect, it, vi } from 'vitest';
const state = vi.hoisted(() => ({ calls: [] as string[], responses: {} as Record<string, unknown>, hang: new Set<string>() }));
vi.mock('./peShared.lib', async (load) => {
  const real = await load<typeof import('./peShared.lib')>();
  return { ...real, api: vi.fn((url: string, _b?: unknown, _m?: string, opts?: { signal?: AbortSignal }) => {
    state.calls.push(url);
    const key = Object.keys(state.responses).find((k) => url.includes(k));
    if (state.hang.has(key ?? '')) return new Promise((_r, rej) => opts?.signal?.addEventListener('abort', () => rej(new DOMException('a', 'AbortError'))));
    const v = key ? state.responses[key] : undefined;
    if (v instanceof Error) return Promise.reject(v);
    return v === undefined ? Promise.reject(new real.ApiError('not found', 404)) : Promise.resolve(v);
  }) };
});
vi.mock('../markets/shared.lib', () => ({ useJSON: () => ({ data: null, loading: false, error: null, retry: vi.fn() }) }));
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'pe-test' } }) }));
import { ApiError } from './peShared.lib';
import { type Rec, WorldwideDiscovery } from './WorldwideDiscovery';
import { searchQuery, unsupported } from './WorldwideDiscovery.lib';
import { InvestmentSourcing } from './InvestmentSourcing';
import { fromRecord } from './InvestmentSourcing.lib';

const prov = (id: string, j: string[], filters: string[], extra: Record<string, unknown> = {}) => ({ id, name: id, jurisdictions: j, region: 'x', docs: 'https://example.org', licence: 'open', configured: true, setup: null, search: true, lookup: true, filters, financials: 'none', ownership: 'none', employees: 'none', limitations: '', health: { last_success: null, last_failure: null, last_error_code: null, state: 'never used' }, ...extra });
const coverage = { note: 'per source', categories: { private_evidence: 'Private company (legal form evidenced by the source)', private_subsidiary: 'Private subsidiary', private_group_member: 'Private company in a group', unknown: 'Classification unknown', public_company: 'Public company form', listed: 'Listed' },
  regions: { Europe: ['FR', 'NO'], 'Asia-Pacific': ['JP'] },
  countries: [{ country: 'FR', name: 'France', region: 'Europe', level: 'discovery', national_discovery: ['fr_recherche'], national_lookup: [] },
    { country: 'NO', name: 'Norway', region: 'Europe', level: 'discovery', national_discovery: ['no_brreg'], national_lookup: [] },
    { country: 'JP', name: 'Japan', region: 'Asia-Pacific', level: 'LEI holders only (GLEIF) + manual records', national_discovery: [], national_lookup: [], note: 'needs an application ID' }],
  providers: [prov('fr_recherche', ['FR'], ['name', 'number', 'industry', 'employees']), prov('no_brreg', ['NO'], ['name', 'number']), prov('gleif', ['*'], ['name', 'number', 'status', 'form'])] };
const rec = (name: string, key: string, number: string, j = 'FR', script = 'Latin'): Rec => ({ identity: { key, jurisdiction: j, registry: key.split(':')[1], authority: 'x', number }, name,
  names: { legal: { value: name, script }, transliterated: [], trading: [], former: [] }, identifiers: {}, status: 'active', addresses: { incorporation_jurisdiction: j, registered_office: null, headquarters: null, operating: [] },
  industries: [], employees: null, financials: [], classification: { legal_form: { value: 'private', label: 'Private', source: 's', field: 'f', retrieved_at: '2026-11-14T12:00:00' }, exchange_listing: { value: 'unknown', label: 'Unknown', source: null, field: null, retrieved_at: 'x' },
    ownership_control: { value: 'unknown', label: 'u', source: null, field: null, retrieved_at: 'x' }, parent_relationship: { value: 'unknown', label: 'u', source: null, field: null, retrieved_at: 'x' },
    operating_status: { value: 'active', label: 'active', source: 's', field: 'f', retrieved_at: 'x' }, deal_availability: { value: 'no_evidence', label: 'none', source: null, field: null, retrieved_at: 'x' },
    category: { value: 'private_evidence', label: 'Private company', caveats: [] } } as unknown as Rec['classification'], source: { provider: 'p', name: 'P', url: 'https://example.org/c', retrieved_at: '2026-11-14T12:00:00', licence: 'open' } });
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); state.calls = []; state.hang = new Set(); state.responses = { '/registry/coverage': coverage };
  host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const setInput = (label: string, v: string) => { const el = Array.from(host.querySelectorAll('label')).find((l) => l.textContent?.startsWith(label))!.querySelector('input')!; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, v); el.dispatchEvent(new Event('input', { bubbles: true })); };
const check = (text: string) => { const el = Array.from(host.querySelectorAll('label')).find((l) => l.textContent?.startsWith(text))!.querySelector('input')! as HTMLInputElement; el.click(); };
const press = (t: string) => (Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes(t)) as HTMLButtonElement).click();

it('searches each source separately, keeps successes when another source fails, and never calls the stock screener', async () => {
  state.responses['/providers/fr_recherche/search'] = { items: [rec('BOULANGERIE EXEMPLE', 'FR:fr_sirene:012345678', '012345678')], total_label: '8,357 in this source', has_more: false, hidden_on_this_page: {}, unapplied_filters: [], note: 'not a worldwide total' };
  state.responses['/providers/no_brreg/search'] = new ApiError('no_brreg error (HTTP 503).', 503, 'unavailable');
  state.responses['/providers/gleif/search'] = { items: [], total_label: '0 in this source', has_more: false, hidden_on_this_page: { unknown: 2 }, unapplied_filters: [], note: '' };
  await act(async () => root.render(<WorldwideDiscovery onPick={vi.fn()} ListedTool={() => <p>listed</p>} />));
  await act(async () => { check('Norway'); setInput('Company name', 'boulangerie'); });
  await act(async () => { press('Search'); });
  const t = host.textContent!;
  expect(t).toContain('BOULANGERIE EXEMPLE'); expect(t).toContain('012345678');                      // leading zero kept
  expect(t).toContain('Source unavailable'); expect(t).toContain('8,357 in this source');
  expect(t).toContain('No results from this source after classification filtering');
  expect(state.calls.some((u) => u.includes('/mkt/screen') || u.includes('/mkt/meta'))).toBe(false);
  expect(t).not.toMatch(/worldwide total of|matching companies worldwide/i);
});

it('skips a source that cannot apply an entered filter instead of ignoring the filter', async () => {
  state.responses['/providers/fr_recherche/search'] = { items: [], total_label: '0', has_more: false, hidden_on_this_page: {}, unapplied_filters: [], note: '' };
  await act(async () => root.render(<WorldwideDiscovery onPick={vi.fn()} ListedTool={() => <p />} />));
  await act(async () => { setInput('Company name', 'x'); setInput('Minimum employees', '50'); });
  await act(async () => { press('Search'); });
  expect(host.textContent).toContain('Cannot filter by employees; not searched rather than ignoring the filter.');
  expect(state.calls.some((u) => u.includes('/providers/gleif/'))).toBe(false);
  expect(state.calls.some((u) => u.includes('/providers/fr_recherche/') && u.includes('employees_min=50'))).toBe(true);
});

it('cancels searches in flight', async () => {
  state.responses['/providers/fr_recherche/search'] = {}; state.hang.add('/providers/fr_recherche/search');
  state.responses['/providers/gleif/search'] = {}; state.hang.add('/providers/gleif/search');
  await act(async () => root.render(<WorldwideDiscovery onPick={vi.fn()} ListedTool={() => <p />} />));
  await act(async () => { setInput('Company name', 'x'); });
  await act(async () => { press('Search'); });
  await act(async () => { press('Cancel'); });
  expect(host.textContent).toContain('Cancelled');
});

it('builds queries with private defaults and maps unsupported filters', () => {
  const f = { name: 'トヨタ', number: '', location: '', industry: '', status: 'active' as const, form: 'private' as const, incorporated_from: '', incorporated_to: '', employees_min: '' };
  const q = new URLSearchParams(searchQuery(f, 'JP', 20, ['private_evidence', 'unknown']));
  expect(q.get('name')).toBe('トヨタ'); expect(q.get('include')).toBe('private_evidence,unknown'); expect(q.get('form')).toBe('private'); expect(q.get('start')).toBe('20');
  expect(unsupported({ ...f, industry: '10.71' }, { filters: ['name'] })).toEqual(['industry']);
});

it('a picked record carries identity and evidence with no ticker, price or figures', () => {
  const o = fromRecord(rec('例商事株式会社', 'JP:gleif:5299000EXAMPLE000001', '5299000EXAMPLE000001', 'JP', 'Cjk'));
  expect(o.identity).toEqual({ jurisdiction: 'JP', registry: 'gleif', number: '5299000EXAMPLE000001' });
  expect(o.currency).toBe('JPY'); expect(o.values).toBeUndefined(); expect((o.registry_snapshot as { names: { legal: { script: string } } }).names.legal.script).toBe('Cjk');
  expect(JSON.stringify(o)).not.toMatch(/symbol|market_cap|"price"/);
});

it('the company page leads with worldwide private discovery and keeps listed tools separate', async () => {
  state.responses['/pe/sourcing/catalogue'] = undefined;
  await act(async () => root.render(<InvestmentSourcing kind="company" />));
  expect(state.calls.some((u) => u.includes('/mkt/screen'))).toBe(false);
});
