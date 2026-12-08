import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { WorkspaceHeader } from '@/components/layout/WorkspaceHeader';
import { Panel } from '@/components/ml/ui/Controls';
import { getReadingMode, setReadingMode } from '@/lib/readingMode';

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  localStorage.clear();
  setReadingMode('brief');
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe('Brief/Detailed reading mode & progressive disclosure UX', () => {
  it('toggles Brief/Detailed mode globally and renders quick-jump chips in WorkspaceHeader', () => {
    const pick = vi.fn();
    const items = [
      { id: 'regime', label: 'Macro Regime', group: 'MACRO' },
      { id: 'pulse', label: 'Institutional Pulse', group: 'LIVE' },
      { id: 'var', label: 'VaR & Stress', group: 'RISK' },
    ];
    act(() => {
      root.render(<WorkspaceHeader area="macro" items={items} onPick={pick} />);
    });

    expect(getReadingMode()).toBe('brief');
    expect(document.documentElement.dataset.readingMode).toBe('brief');

    const detailedBtn = Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Detailed');
    expect(detailedBtn).toBeTruthy();
    act(() => detailedBtn!.click());
    expect(getReadingMode()).toBe('detailed');
    expect(document.documentElement.dataset.readingMode).toBe('detailed');

    // Quick-jump chip dispatches onPick directly
    const jumpChip = Array.from(host.querySelectorAll('.workspace-jump-chip')).find((b) => b.textContent?.includes('Institutional Pulse'));
    expect(jumpChip).toBeTruthy();
    act(() => (jumpChip as HTMLButtonElement).click());
    expect(pick).toHaveBeenCalledWith('pulse');
  });

  it('provides one-click Notes progressive disclosure for verbose ML Panel subtitles in Brief mode', () => {
    const longSub = 'This is a detailed institutional methodology explanation describing walk-forward cross-validation, embargoed purging, and calibration metrics.';
    act(() => {
      root.render(
        <Panel title="Leaderboard" sub={longSub}>
          <div>Chart Body</div>
        </Panel>,
      );
    });

    const toggle = host.querySelector<HTMLButtonElement>('.panel-sub-toggle');
    expect(toggle).toBeTruthy();
    expect(toggle?.textContent).toContain('Notes');
    expect(host.querySelector('p')?.getAttribute('data-expanded')).toBe('false');
    // Full text stays in DOM (zero info lost)
    expect(host.textContent).toContain('embargoed purging');

    act(() => toggle!.click());
    expect(host.querySelector('p')?.getAttribute('data-expanded')).toBe('true');
    expect(toggle?.textContent).toContain('Less');
  });
});
