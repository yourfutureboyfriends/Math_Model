import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import { EmsToolsPanel } from './EmsToolsPanel';

vi.mock('../../lib/http', () => ({
  apiCall: vi.fn().mockResolvedValue({ ok: true }),
}));

describe('EmsToolsPanel', () => {
  it('renders all four EMS pre-trade and execution sub-tools', async () => {
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(<EmsToolsPanel />);
    });

    expect(container.textContent).toContain('Execution Algo & FIX Tag Validator');
    expect(container.textContent).toContain('Reg SHO Short-Sale Locate Check');
    expect(container.textContent).toContain('Multi-Book Block Fill Allocator');
    expect(container.textContent).toContain('Intraday Implementation Shortfall & VWAP TCA');

    await act(async () => {
      root.unmount();
    });
    container.remove();
  });
});
