import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { EsgView } from './EsgViews';
import { decileTone, tonnes, trend } from './EsgViews.lib';

const company = {
  symbol: 'XOM', name: 'ExxonMobil Holdings Corporation', sector: 'Energy', industry: 'Oil & Gas Integrated', revenue: 388e9, market_cap: 400e9,
  governance: { available: true, as_of: '2026-11-01', reading: 'ISS deciles', rows: [{ key: 'auditRisk', label: 'Audit', decile: 9 }, { key: 'overallRisk', label: 'Overall', decile: 7 }] },
  involvement: [{ flag: 'fossil_fuels', label: 'Oil, gas or coal', reason: 'Industry: Oil & Gas Integrated' }],
  emissions: { covered: true, latest_year: 2023, direct_t: 37.88e6, supplied_t: 341.8e6, parents: ['EXXON MOBIL CORP'], facility_count: 59, intensity_t_per_musd: 98,
    facilities: [{ facility: 'Baytown', state: 'TX', share: 1, sector: 'Refineries', t_co2e: 9e6 }, { facility: 'Prudhoe', state: 'AK', share: 0.364, sector: 'Petroleum and Natural Gas Systems', t_co2e: 7e4 }],
    history: [{ year: 2019, direct_t: 42.75e6, supplied_t: 3e8 }, { year: 2023, direct_t: 37.88e6, supplied_t: 3.4e8 }] },
  disclosure: { available: false, reason: "No annual report (10-K, 20-F or 40-F) in EDGAR's recent filings for this symbol." },
  controversies: [{ pillar: 'E', title: 'Refinery spill forces shutdown', source: 'Reuters', time: '2026-11-20T10:00:00Z' }],
  errors: {}, source: 'Governance: ISS via Yahoo.',
};
const fund = { positions: 2, gross: 10e6, rows: [{ symbol: 'XOM', name: 'ExxonMobil', weight: 0.4, market_value: 4e6, governance_overall: 7, flags: ['Oil, gas or coal'], financed_t: 400 },
  { symbol: 'AAPL', name: 'Apple', weight: 0.6, market_value: 6e6, governance_overall: 1, flags: [], financed_t: null }],
  governance_overall_weighted: 3.4, governance_coverage: 1, flagged: [{ label: 'Oil, gas or coal', weight: 0.4 }], financed_direct_t: 400, emissions_coverage: 0.4, reading: 'floor' };
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const urls: string[] = [];
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    urls.push(url);
    return new Response(JSON.stringify(url.includes('/portfolio') ? fund : company), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('helpers', () => {
  expect([tonnes(37.88e6), tonnes(260_000), tonnes(950), tonnes(null)]).toEqual(['37.9 Mt', '260 kt', '950 t', '—']);
  expect([decileTone(9), decileTone(2), decileTone(5)]).toEqual(['text-down', 'text-up', 'text-amber']);
  expect(trend([{ direct_t: 100 }, { direct_t: 80 }])).toBeCloseTo(-0.2);
  expect(trend([{ direct_t: 100 }])).toBeNull();
});

it('company evidence with limits stated, the EPA override, and the fund view', async () => {
  await act(async () => root.render(<EsgView symbol="XOM" />));
  await flush(); await flush();
  const t = host.textContent ?? '';
  expect(urls[0]).toBe('/api/v1/mkt/esg/XOM');
  expect(t).toContain('7 / 10');
  expect(t).toContain('37.9 Mt');
  expect(t).toContain('98 t per $m revenue · -11% since 2019');
  expect(t).toContain('341.8 Mt');
  expect(t).toContain('36.4% owned');
  expect(t).toContain('Matched EPA parent: EXXON MOBIL CORP');
  expect(t).toContain("No annual report (10-K, 20-F or 40-F) in EDGAR's recent filings");
  expect(t).toContain('Refinery spill forces shutdown');
  const box = host.querySelector('input[aria-label="EPA parent company name"]') as HTMLInputElement;
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(box, 'EXXON MOBIL CORP'); box.dispatchEvent(new Event('input', { bubbles: true })); });
  await act(async () => { (box.form!.querySelector('button[type="submit"]') as HTMLButtonElement).click(); });
  await flush();
  expect(urls.at(-1)).toBe('/api/v1/mkt/esg/XOM?epa_parent=EXXON%20MOBIL%20CORP');
  await act(async () => { (Array.from(host.querySelectorAll('button[role="tab"]')).find((b) => b.textContent === "This fund's holdings") as HTMLButtonElement).click(); });
  await flush(); await flush();
  expect(urls.at(-1)).toBe('/api/v1/esg/portfolio');
  expect(host.textContent).toContain('3.4');
  expect(host.textContent).toContain('Oil, gas or coal +40%');
  expect(host.textContent).toContain('400 t');
});
