import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GlobalDatasetSection } from './GlobalDatasetSection';
import { type DatasetRow, cellText, isChange, periodText, sortRows, spark } from './GlobalDatasetSection.lib';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; vi.unstubAllGlobals(); });

const row = (code: string, v: number | null): DatasetRow => ({ code, name: code, period: '2026-10', status: 'FRESH', cells: { chg_12m: v }, history: [] });

describe('global dataset helpers', () => {
  it('formats cells, detects change columns, sorts with blanks last, draws sparklines', () => {
    expect(cellText(2.345, '%')).toBe('2.35%');
    expect(cellText(18219, 'bn')).toBe('18219');
    expect(cellText(627463.3, 'bn')).toBe('627463');
    expect(cellText(null, '%')).toBe('—');
    expect(cellText('$/bbl', '')).toBe('$/bbl');
    expect(isChange('chg_12m') && isChange('vs_10y') && isChange('real_yoy')).toBe(true);
    expect(isChange('index')).toBe(false);
    expect(sortRows([row('A', 1), row('B', null), row('C', 3)], 'chg_12m', true).map((r) => r.code)).toEqual(['C', 'A', 'B']);
    expect(spark([1, 3], 10, 10)).toBe('0,10 10,0');
    expect(spark([2, 2], 10, 10)).toBe('0,5 10,5');
    expect(periodText('2026-10')).toBe('Oct 2026');
    expect(periodText('2026-Q2')).toBe('2026-Q2');
  });
});

describe('GlobalDatasetSection', () => {
  it('renders summary, columns with units and signs, period and source errors', async () => {
    const payload = {
      id: 'global-liquidity', available: true, title: 'Central-bank balance sheets', description: 'Total assets.',
      source: 'FRED; SNB', notes: ['Weekly and monthly.'], as_of: '2026-12-02', errors: { SNB: 'HTTP 503' },
      columns: [{ key: 'local', label: 'Total assets', unit: 'bn, local' }, { key: 'chg_12m', label: '12m Δ', unit: '%' }],
      summary: [{ label: 'Total, USD bn', value: 18219 }, { label: '12m at constant FX', value: -2.54, unit: '%' }],
      rows: [{ code: 'FED', name: 'Federal Reserve', period: '2026-12-02', status: 'FRESH',
               cells: { local: 6737.8, ccy: 'USD', chg_12m: 2.83 }, history: [{ period: 'a', value: 1 }, { period: 'b', value: 2 }] },
             { code: 'BOJ', name: 'Bank of Japan', period: '2026-11', status: 'LAGGING',
               cells: { local: 627463.3, ccy: 'JPY', chg_12m: -10.1 }, history: [] }],
    };
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(payload), { status: 200, headers: { 'content-type': 'application/json' } })));
    host = document.createElement('div'); document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => { root.render(<GlobalDatasetSection datasetId="global-liquidity" />); });
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    const text = host.textContent ?? '';
    expect(text).toContain('Central-bank balance sheets');
    expect(text).toContain('18219');
    expect(text).toContain('-2.54%');
    expect(text).toContain('6737.8USD');
    expect(text).toContain('+2.83%');
    expect(text).toContain('Nov 2026 · lagging');
    expect(text).toContain('Not loaded: SNB (HTTP 503)');
    await act(async () => { root.unmount(); });
  });
});
