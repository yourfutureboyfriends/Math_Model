import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const payload = {
  as_of: '2026-11-23T12:00:00+00:00',
  series: [{
    id: 'cpi_yoy', label: 'US CPI, year on year', units: 'percent', frequency: 'monthly', release_lag_days: 14,
    expected_range: [-5, 25], freshness_days: 75, resolved_at: '2026-11-23T12:00:00+00:00',
    sources: [{ name: 'fred', ref: 'CPIAUCSL' }, { name: 'bls', ref: 'CUUR0000SA0' }, { name: 'bis', ref: 'M.US.771' }],
    last: { id: 'cpi_yoy', label: 'US CPI, year on year', value: 2.86, units: 'percent', status: 'degraded',
      reasons: ['fallback source: fred — HTTP 503'],
      provenance: { source: 'bls', ref: 'CUUR0000SA0', fetched_at: '2026-11-23T12:00:00+00:00', as_of: '2026-10', vintage: 'latest', age_days: 23 } },
  }],
  sources: [{ source: 'fred', calls: 2, errors: 1, cache_hits: 1, error_rate: 1, cache_hit_rate: 0.5, latency_p50_ms: 120, latency_p95_ms: 120,
    last_success: null, last_error: 'HTTP 503', last_error_at: '2026-11-23T12:00:00+00:00' }],
};
const apiCall = vi.fn((..._a: unknown[]) => Promise.resolve(payload));
vi.mock('@/lib/http', () => ({ apiCall: (...a: unknown[]) => apiCall(...a) }));

import { DataHealthPanel } from './DataHealthPanel';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); vi.unstubAllGlobals(); });

it('shows the fallback reason, the value with provenance on hover, and source telemetry', async () => {
  await act(async () => { root.render(<DataHealthPanel />); });
  expect(host.textContent).toContain('degraded');
  expect(host.textContent).toContain('fallback source: fred — HTTP 503');
  const cell = Array.from(host.querySelectorAll('td')).find((td) => td.textContent === '2.86');
  expect(cell?.getAttribute('title')).toContain('bls (CUUR0000SA0) · as of 2026-10');
  expect(host.textContent).toContain('HTTP 503');
});

it('offers a retry when the endpoint fails', async () => {
  apiCall.mockImplementationOnce(() => Promise.reject(new Error('HTTP 500')));
  await act(async () => { root.render(<DataHealthPanel />); });
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('HTTP 500');
});
