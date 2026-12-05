import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {afterEach, expect, it, vi} from 'vitest';
import {RegimeCrossCheck} from './RegimeCrossCheck';

const world = {economies: [{economy: {id: 'us', name: 'United States'}, available: true, regime: 'Reflation', factor_as_of: '2026-11',
  probabilities: {Reflation: 0.59, Stagflation: 0.37, Goldilocks: 0.03, 'Deflationary slowdown': 0.02}}]};
afterEach(() => { vi.unstubAllGlobals(); document.body.innerHTML = ''; });

async function render(regime: string) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(world), {status: 200})));
  const host = document.createElement('div'); document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => { root.render(<RegimeCrossCheck signalRegime={regime} />); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return host.textContent ?? '';
}

it('says when the macro model disagrees, with its odds for this regime and why the two can differ', async () => {
  const t = await render('stagflation');
  expect(t).toContain('says Reflation 59%');
  expect(t).toContain('(Stagflation 37%)');
  expect(t).toContain('monthly data to 2026-11');
  expect(t).toContain('A disagreement often marks a transition');
});

it('says so briefly when they agree', async () => {
  expect(await render('REFLATION')).toContain('agrees: Reflation 59%');
});
