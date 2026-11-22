import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { EventDatasetSection } from './EventDatasetSection';

it.skipIf(!process.env.MACRO_EVENT_TEST_API)('loads two releases and computes the selected scenario from the API slope', async () => {
  const origin = process.env.MACRO_EVENT_TEST_API!;
  const fetchApi = globalThis.fetch;
  vi.stubGlobal('fetch', (path: string, options?: RequestInit) => fetchApi(origin + path, options));
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    root.render(<EventDatasetSection />);
    const release = () => host.querySelector<HTMLSelectElement>('[aria-label="Economic release"]')!;
    await vi.waitFor(() => expect(release()?.options.length).toBeGreaterThan(1), { timeout: 30000 });
    release().value = 'fomc';
    release().dispatchEvent(new Event('change', { bubbles: true }));
    await vi.waitFor(() => expect(host.textContent).toContain('the FOMC surprise proxy'), { timeout: 30000 });
    expect(release().value).toBe('fomc');
    const shock = host.querySelector('input')!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(shock, '2');
    shock.dispatchEvent(new Event('input', { bubbles: true }));
    const summary = await (await fetchApi(origin + '/api/v1/research/events/summary?event=fomc&horizon=h0')).json();
    const [asset, estimate] = Object.entries(summary.by_asset as Record<string, { beta_per_1sd?: number; unit: string }>)
      .find(([, value]) => value.beta_per_1sd)!;
    const cells = [...host.querySelectorAll('tr')].find(row => row.cells[0]?.textContent === asset)!.cells;
    await vi.waitFor(() => expect(parseFloat(cells[3].textContent!)).toBeCloseTo(2 * estimate.beta_per_1sd!, 3));
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
}, 75000);
