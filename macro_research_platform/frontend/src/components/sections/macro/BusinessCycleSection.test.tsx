import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { BusinessCycleSection } from './BusinessCycleSection';
import {
  type BusinessCycleResponse, type CycleRow, filterRows, monthLabel, signed, sortRows, sparkPoints,
} from './BusinessCycleSection.lib';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const reading = (value: number, change: number | null, period = '2026-10', status: 'FRESH' | 'LAGGING' | 'STALE' = 'FRESH') => ({
  value, period, change_1m: change, change_3m: change, months_behind: status === 'FRESH' ? 2 : status === 'LAGGING' ? 3 : 5, status,
  history: [{ period: '2026-09', value: value - (change ?? 0) }, { period, value }],
});
const row = (code: string, name: string, region: string, bci: number | null, change: number | null, phase: CycleRow['phase']): CycleRow => ({
  code, oecd_code: code, name, region, cli: null, cci: null, phase, phase_basis: 'Business conf.',
  bci: bci === null ? null : reading(bci, change),
});

const US = row('US', 'United States', 'Americas', 100.5, 0.1, 'expansion');
const DE = row('DE', 'Germany', 'Europe', 99.2, -0.3, 'slowdown');
const JP = row('JP', 'Japan', 'Asia-Pacific', null, null, null);

describe('business cycle helpers', () => {
  it('sorts by value with missing readings last in both directions', () => {
    expect(sortRows([DE, JP, US], 'bci', true).map((r) => r.code)).toEqual(['US', 'DE', 'JP']);
    expect(sortRows([US, JP, DE], 'bci', false).map((r) => r.code)).toEqual(['DE', 'US', 'JP']);
    expect(sortRows([US, DE, JP], 'name', false).map((r) => r.code)).toEqual(['DE', 'JP', 'US']);
  });

  it('filters by region and phase', () => {
    expect(filterRows([US, DE, JP], 'Europe', 'all')).toEqual([DE]);
    expect(filterRows([US, DE, JP], 'all', 'expansion')).toEqual([US]);
  });

  it('formats signed changes with a true minus and a dash for missing', () => {
    expect(signed(0.123)).toBe('+0.12');
    expect(signed(-0.4, 1)).toBe('−0.4');
    expect(signed(null)).toBe('—');
    expect(signed(-0.03, 1)).toBe('0.0');
    expect(monthLabel('2026-10')).toBe('Oct 2026');
  });

  it('keeps the 100 reference line inside the sparkline scale', () => {
    const { points, ref } = sparkPoints([101, 102], 10, 10);
    expect(points).toBe('0,5 10,0');
    expect(ref).toBe(10);   // 100 is below both points: the scale stretches to include it, so the line sits on the floor
    const inside = sparkPoints([99, 101], 10, 10);
    expect(inside.ref).toBe(5);
    expect(sparkPoints([100], 10, 10).points).toBe('');
  });
});

const payload: BusinessCycleResponse = {
  available: true, as_of: '2026-10', checked: '2026-12-07',
  indicators: [{ key: 'bci', label: 'Business confidence (PMI proxy)', short: 'Business conf.', what: '', oecd_measure: 'BCICP' }],
  aggregates: [row('OECD', 'OECD total', '', 100.4, 0.2, 'expansion')],
  economies: [US, DE, JP],
  diffusion: {
    bci_rising_1m: { pct: 50, n: 2, count: 1 }, bci_above_100: { pct: 50, n: 2, count: 1 },
    cci_above_100: { pct: null, n: 0, count: 0 }, cli_rising_1m: { pct: null, n: 0, count: 0 },
    cli_above_100: { pct: null, n: 0, count: 0 }, basis: '',
  },
  phases: { expansion: 1, slowdown: 1 },
  coverage: { covered: 3, national_only: 1, universe: 4, uncovered: [{ code: 'HK', name: 'Hong Kong' }] },
  national: [{ code: 'SG', name: 'Singapore', indicators: [{ label: 'Manufacturing business expectations', unit: 'net balance, %',
    source: 'SingStat', value: 24, period: '2026-Q3', change: 12, change_label: 'vs previous quarter', months_behind: 2,
    status: 'FRESH', history: [] }] }],
  freshness_rule: 'rule', phase_rule: 'phases', source: 'OECD', note: 'PMI proxy.',
};

let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; vi.unstubAllGlobals(); });

describe('BusinessCycleSection', () => {
  it('renders breadth, the table sorted by business confidence and the uncovered markets', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(payload), { status: 200, headers: { 'content-type': 'application/json' } })));
    host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => { root.render(<BusinessCycleSection />); });
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    const text = host.textContent ?? '';
    expect(text).toContain('Global Business Cycle');
    expect(text).toContain('3 of 4 markets on the OECD scale');
    expect(text).toContain('Business conf. rising');
    expect(text).toContain('1 of 2 economies');
    expect(text).toContain('(+1 with national indicators below)');
    expect(text).toContain('Manufacturing business expectations');
    expect(text).toContain('2026-Q3');
    expect(text).toContain('No free machine-readable survey found: Hong Kong');
    const names = [...host.querySelectorAll('table[aria-label="Business cycle by economy"] tbody tr')].map((tr) => tr.querySelector('td')?.textContent);
    expect(names).toEqual(['USUnited States', 'DEGermany', 'JPJapan']);
    await act(async () => { root.unmount(); });
  });
});
