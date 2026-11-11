import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useMacroStore } from '@/store/macroStore';
import { RegimePlaybookSection } from './RegimePlaybookSection';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: false, json: () => Promise.resolve(null) })));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

const tsyRow = () => [...host.querySelectorAll('div')].find((d) => d.textContent?.startsWith('Treasuries') && d.querySelector('.text-2xs'));

it('follows the model duration call and says when the regime template disagrees', async () => {
  useMacroStore.setState({ fullDashboard: { regime: { current: 'reflation', durationTilt: 'long' } } as never });
  await act(async () => root.render(<RegimePlaybookSection currentRegime="reflation" />));
  expect(host.textContent).toContain("the model's live call is long (short in this regime's template)");
  expect(tsyRow()?.textContent).toContain('model call · template 0-5% assumed short');
});

it('keeps the template row and no note when the model agrees', async () => {
  useMacroStore.setState({ fullDashboard: { regime: { current: 'reflation', durationTilt: 'short' } } as never });
  await act(async () => root.render(<RegimePlaybookSection currentRegime="reflation" />));
  expect(host.textContent).not.toContain("the model's live call");
  expect(tsyRow()?.textContent).toContain('0-5%');
});
