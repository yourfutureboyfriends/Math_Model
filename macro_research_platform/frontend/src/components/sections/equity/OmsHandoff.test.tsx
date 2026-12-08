import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const calls: { url: string; body?: unknown }[] = [];
const plan = {
  available: true, deployment_id: 7, inputs_asof: '2026-11-20', weights_hash: 'abc', execution_mode: 'local_simulation',
  sizing_base: 100000, account_nav: 1000000, intents: [
    { intent_id: 'QNT-7-2026-11-20-SPY', symbol: 'SPY', target_weight: 0.6, current_qty: 40, price: 600, target_qty: 100, delta_qty: 60, side: 'BUY', quantity: 60, notional: 36000 },
  ], orders: 1, reasons: [], book: 'Macro',
};
vi.mock('../model/quant/shared.lib', () => ({
  api: (url: string, init?: { json?: unknown }) => {
    calls.push({ url, body: init?.json });
    return Promise.resolve(url.endsWith('oms-plan') ? plan
      : { ideas: [{ intent_id: 'QNT-7-2026-11-20-SPY', idea_id: 1, state: 'Proposed', created: true }] });
  },
}));

import { OmsHandoff } from './OmsHandoff';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); root = createRoot(host); calls.length = 0; });
afterEach(() => { act(() => root.unmount()); vi.unstubAllGlobals(); });

const click = async (label: RegExp) => {
  const b = Array.from(host.querySelectorAll('button')).find((x) => label.test(x.textContent ?? ''));
  expect(b).toBeTruthy();
  await act(async () => { b?.click(); });
};

it('reviews the plan, then stages it with the reviewed weights hash', async () => {
  act(() => root.render(<OmsHandoff deploymentId={7} />));
  await click(/Review hand-off/);
  expect(host.textContent).toContain('BUY 60');
  await click(/Stage 1 idea/);
  expect(calls[1]).toEqual({ url: '/api/v1/quant/trader/deployments/7/oms-intents', body: { weights_hash: 'abc' } });
  expect(host.textContent).toContain('1 idea(s) staged');
});

it('shows refusal reasons and disables staging when the plan is refused', async () => {
  Object.assign(plan, { available: false, reasons: ['EURUSD=X is fx: not supported'] });
  act(() => root.render(<OmsHandoff deploymentId={7} />));
  await click(/Review hand-off/);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('EURUSD=X');
  const stage = Array.from(host.querySelectorAll('button')).find((x) => /Stage/.test(x.textContent ?? ''));
  expect(stage?.disabled).toBe(true);
});
