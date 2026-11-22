import { act } from 'react'; import { createRoot } from 'react-dom/client'; import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CollectionDetail } from './Ops';
import type { Schedule } from '@/types/mlOps';

/** A schedule fixture with only the fields CollectionDetail reads. */
const sched = (s: Partial<Schedule> & { id: string }) => s as Schedule;
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
it('shows what receipt collection waits for, its deadline and each outcome class', async () => {
  await act(async () => root.render(<CollectionDetail s={sched({ id: 'data_receipts', waiting: { since: '2026-11-15T06:45:10+00:00', pending: ['macro_features', 'context_features (refreshing)'], latest_permitted: '2026-11-15T23:45:00+00:00', resolved_at: null },
    outcomes: [{ outcome: 'partial', label: 'Partial collection', at: '2026-11-14T06:56:44', new_receipts: 2, revisions: 0, older_inputs: [{ source: 'market_features', reason: 'Provider refresh failed (Timeout)' }] },
      { outcome: 'unchanged', label: 'Collected — no new data', at: '2026-11-13T17:21:00', new_receipts: 0, revisions: 0 }, { outcome: 'missed', label: 'Missed collection', slot: '2026-11-10' }] })} />));
  const t = host.textContent!;
  expect(t).toContain('Waiting since 2026-11-15 06:45 for refreshed inputs: macro_features, context_features (refreshing)');
  expect(t).toContain('Latest permitted submission 2026-11-15 23:45');
  expect(t).toContain('older copy used for market_features (refresh failed: Provider refresh failed (Timeout))');
  expect(t).toContain('Collected — no new data'); expect(t).toContain('Missed collection · 2026-11-10');
});
it('renders nothing for other schedules', async () => {
  await act(async () => root.render(<CollectionDetail s={sched({ id: 'ml_backup' })} />)); expect(host.textContent).toBe('');
});
