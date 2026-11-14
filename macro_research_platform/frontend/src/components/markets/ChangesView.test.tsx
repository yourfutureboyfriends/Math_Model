import { act } from 'react'; import { createRoot } from 'react-dom/client'; import { afterEach, beforeEach, expect, it, vi } from 'vitest';
vi.mock('@/lib/serverResearch', () => ({ workflowRequest: vi.fn() }));
import { ChangesView } from './ResearchWorkbench';
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
it('lists changed evidence with exact version links, events, limitations and the no-verdict note', async () => {
  await act(async () => root.render(<ChangesView value={{ case: { title: 'Example Ltd' }, since: '2026-01-01T00:00:00+00:00', since_basis: 'last recorded review', review_reason: 'FY accounts', review_due: '2026-03-01',
    evidence: [{ id: 'obs', status: 'newer_version', pinned_version: 1, current_version: 2, total_changes: 1, pinned_link: '/api/v1/workflows/workbench/records/obs/versions/1', current_link: '/api/v1/workflows/workbench/records/obs/versions/2', changes: [{ field: 'payload.eps', before: 1, after: 3 }] },
      { id: 'same', status: 'unchanged' }], new_captures: [], events: [{ id: 7, created_at: '2026-01-05T00:00:00', summary: 'EPS revised', review_status: 'unreviewed' }],
    limitations: [{ id: 'obs', quality_flags: ['units_not_supplied'] }], note: 'It does not show the thesis is wrong.' }} />));
  const t = host.textContent!;
  expect(t).toContain('1 of 2 pinned evidence item(s)'); expect(t).toContain('v1 → v2 (1 field change)'); expect(t).toContain('payload.eps: 1 → 3');
  expect((host.querySelector('a') as HTMLAnchorElement).getAttribute('href')).toBe('/api/v1/workflows/workbench/records/obs/versions/1');
  expect(t).toContain('EPS revised'); expect(t).toContain('units_not_supplied'); expect(t).toContain('does not show the thesis is wrong');
});
