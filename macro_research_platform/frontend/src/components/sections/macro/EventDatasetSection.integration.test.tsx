import { readFileSync } from 'node:fs';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { EventDatasetSection } from './EventDatasetSection';

it.skipIf(!process.env.MACRO_EVENT_TEST_API && !process.env.MACRO_EVENT_RESPONSES)('loads two releases and computes the selected scenario from the API slope', async () => {
  const origin = process.env.MACRO_EVENT_TEST_API;
  const captures = process.env.MACRO_EVENT_RESPONSES && JSON.parse(readFileSync(process.env.MACRO_EVENT_RESPONSES, 'utf8'));
  const fetchApi = globalThis.fetch;
  const request = async (path: string, options?: RequestInit) => {
    if (origin) return fetchApi(origin + path, options);
    if (!(path in captures)) throw new Error(`Missing API response for ${path}`);
    return new Response(JSON.stringify(captures[path]));
  };
  vi.stubGlobal('fetch', request);
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    root.render(<EventDatasetSection />);
    const release = () => host.querySelector<HTMLSelectElement>('[aria-label="Economic release"]')!;
    await vi.waitFor(() => expect(release()?.options.length).toBeGreaterThan(1), { timeout: 30000 });
    await vi.waitFor(() => expect(host.textContent).toContain('Prospective neural comparison'));
    expect(host.textContent).toContain('Neural versus ridge');
    const chart = host.querySelector<HTMLSelectElement>('[aria-label="CPI replay chart"]')!;
    expect(chart.value).toBe('forecasts');
    chart.value = 'weights';
    chart.dispatchEvent(new Event('change', { bubbles: true }));
    await vi.waitFor(() => expect(host.querySelector('[aria-label="Historical ridge weight in percent"]')).toBeTruthy());
    release().value = 'fomc';
    release().dispatchEvent(new Event('change', { bubbles: true }));
    await vi.waitFor(() => expect(host.textContent).toContain('the FOMC surprise proxy'), { timeout: 30000 });
    expect(release().value).toBe('fomc');
    const shock = host.querySelector('input')!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(shock, '2');
    shock.dispatchEvent(new Event('input', { bubbles: true }));
    const summary = await (await request('/api/v1/research/events/summary?event=fomc&horizon=h0')).json();
    const [asset, estimate] = Object.entries(summary.by_asset as Record<string, { beta_per_1sd?: number; unit: string }>)
      .find(([, value]) => value.beta_per_1sd)!;
    const cells = [...host.querySelectorAll('tr')].find(row => row.cells[0]?.textContent === asset)!.cells;
    await vi.waitFor(() => expect(parseFloat(cells[3].textContent!)).toBeCloseTo(2 * estimate.beta_per_1sd!, 3));
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
}, 75000);

it('distinguishes the CPI historical replay from prospective shadow issuance', async () => {
  const dataset = { assets: {}, event_types: { us_cpi: 'US CPI' }, events: [], hash: 'test' };
  const summary = { by_asset: {}, events: 24, hash: 'test', inflation_pilot: {
    version: 'cpi-ridge-ar3-v1', origins: 100, assessed: 24, model_mae: .16,
    baseline_mae: .22, issued: null, scored: null, latest_replay: null,
  } };
  vi.stubGlobal('fetch', async (path: string) => new Response(JSON.stringify(path.includes('summary') ? summary : dataset)));
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    root.render(<EventDatasetSection />);
    await vi.waitFor(() => expect(host.textContent).toContain('Awaiting first scheduled shadow forecast'));
    expect(host.textContent).toContain('Historical replay · 100 forecasts');
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
});

it('keeps issued evidence available after the desk decision window closes', async () => {
  const dataset = { assets: {}, event_types: { us_cpi: 'US CPI' }, events: [], hash: 'test' };
  const summary = { by_asset: {}, events: 24, hash: 'test', inflation_pilot: {
    version: 'cpi-ridge-ar3-v1', origins: 100, assessed: 24, decision_open: false,
    issued: { period: '2026-10', inputs_through: '2026-10-14', snapshot: 'abc123', estimate: .25, baseline: .20 },
  } };
  vi.stubGlobal('fetch', async (path: string) => new Response(JSON.stringify(path.includes('summary') ? summary : dataset)));
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    root.render(<EventDatasetSection />);
    await vi.waitFor(() => expect(host.textContent).toContain('Decision window closed for 2026-10'));
    expect(host.querySelector('form')).toBeNull();
    expect(host.querySelector('a[href*="inflation-evidence"]')?.getAttribute('href')).toContain('period=2026-10');
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
});

it.each([false, true])('offers a paper link only when supported by the API (%s)', async (supported) => {
  const dataset = { assets: {}, event_types: { us_cpi: 'US CPI' }, events: [], hash: 'fixture' };
  const pilot = { decision_open: true, issued: { period: '2026-12', snapshot: 'fixture', estimate: .2 },
    ...(supported ? {paper_link_supported: true} : {}) };
  const summary = { hash: 'fixture', by_asset: {}, inflation_pilot: pilot };
  vi.stubGlobal('fetch', async (path: string) => new Response(JSON.stringify(path.includes('summary') ? summary : dataset)));
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    root.render(<EventDatasetSection />);
    await vi.waitFor(() => expect(host.textContent).toContain('Record desk decision'));
    expect(host.textContent?.includes('Paper trade idea ID')).toBe(supported);
    expect(host.textContent?.includes('Paper linking unavailable')).toBe(!supported);
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
});
