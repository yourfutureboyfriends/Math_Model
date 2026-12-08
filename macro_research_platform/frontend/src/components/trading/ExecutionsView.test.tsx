import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ExecutionsView } from './TradingWorkstation';

it('distinguishes a failed load from an empty ledger and links a fill to the ticket', async () => {
  const fill = { id: 1, received_at: '2026-11-20T13:00:00Z', symbol: 'AAPL', side: 'BUY', fees: 0, taxes: null };
  const fetchLog = vi.fn().mockResolvedValueOnce(new Response('{}', { status: 503 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ executions: [fill], next_before: null })));
  vi.stubGlobal('fetch', fetchLog);
  const host = document.createElement('div');
  const root = createRoot(host);
  const select = vi.fn();
  try {
    root.render(<ExecutionsView revision={0} onSelect={select} />);
    await vi.waitFor(() => expect(host.querySelector('[role="alert"]')?.textContent).toContain('503'));
    expect(host.textContent).not.toContain('No executions');
    root.render(<ExecutionsView revision={1} onSelect={select} />);
    await vi.waitFor(() => expect(host.textContent).toContain('AAPL'));
    [...host.querySelectorAll('button')].find(b => b.textContent === 'AAPL')!.click();
    expect(select).toHaveBeenCalledWith('AAPL');
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
});
