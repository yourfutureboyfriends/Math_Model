import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import AssetDirectory from './AssetDirectory';
import { takeOrderSymbol } from '@/lib/openOrderTicket';
import { openPanel } from '@/lib/commands';

vi.mock('@/lib/commands', () => ({ openPanel: vi.fn() }));
vi.mock('./shared.lib', async () => ({
  ...(await vi.importActual<typeof import('./shared.lib')>('./shared.lib')),
  useJSON: () => ({ data: { groups: [
    { key: 'CROSS_ASSET', label: 'Funds', note: '', instruments: [{ symbol: 'MUB', asset_class: 'etf', simulation: true, broker_paper: true }] },
    { key: 'FX_MAJORS', label: 'FX', note: '', instruments: [{ symbol: 'EURUSD=X', asset_class: 'fx', simulation: false, broker_paper: false }] },
  ] } }),
}));

it('opens an eligible symbol as a draft and keeps FX available for research', () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const host = document.createElement('div');
  const root = createRoot(host);
  const open = vi.fn();
  try {
    act(() => root.render(<AssetDirectory onOpen={open} />));
    act(() => Array.from(host.querySelectorAll('button')).find(b => b.textContent === 'Open ticket')!.click());
    expect(openPanel).toHaveBeenCalledWith('trading-workstation');
    expect(takeOrderSymbol()).toBe('MUB');
    expect(takeOrderSymbol()).toBeUndefined();
    const select = host.querySelector('select')!;
    act(() => { select.value = 'FX_MAJORS'; select.dispatchEvent(new Event('change', { bubbles: true })); });
    expect(host.textContent).not.toContain('Open ticket');
    act(() => Array.from(host.querySelectorAll('button')).find(b => b.textContent === 'EURUSD=X')!.click());
    expect(open).toHaveBeenCalledWith('EURUSD=X');
  } finally { act(() => root.unmount()); vi.unstubAllGlobals(); }
});
