import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { SectorAllocationData } from '@/types';

// No earnings revisions or book exposure: only the playbook rows matter here.
vi.mock('@/hooks/useApiData', () => ({ useApiData: () => ({ data: null, loading: false, error: null, refetch: () => {} }) }));

import { SectorAllocationSection } from './SectorAllocationSection';

const data: SectorAllocationData = {
  sectors: [
    { name: 'Technology', score: -0.96, z_score: -1.32, allocation: 0.22, rationale: 'reflation playbook: neutral', signal: 'Neutral', playbookStance: 'Underweight', conviction: 'High' },
    { name: 'Healthcare', score: 0.95, z_score: 1.55, allocation: 0.13, rationale: 'reflation playbook: neutral', signal: 'Neutral', conviction: 'Medium' },
  ],
  chartData: [],
};

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); vi.unstubAllGlobals(); });

it('shows each sector’s playbook stance, and a dash where the payload has none', () => {
  act(() => root.render(<SectorAllocationSection data={data} />));
  const row = (name: string) => Array.from(host.querySelectorAll('tr')).find((tr) => tr.querySelector('td')?.textContent === name);
  const tech = row('Technology'), health = row('Healthcare');
  expect(tech?.querySelectorAll('td')[1]?.textContent).toBe('Underweight');
  expect(health?.querySelectorAll('td')[1]?.textContent).toBe('—');
});
