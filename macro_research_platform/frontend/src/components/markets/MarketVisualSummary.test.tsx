import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MarketVisualSummary } from './MarketVisualSummary';
import type { OverviewGroup } from '@/types/markets/misc';

const SAMPLE_GROUPS: OverviewGroup[] = [
  {
    group: 'Equities',
    is_yield: false,
    rows: [
      { symbol: '^GSPC', name: 'S&P 500', price: 6050, change_1d: 0.012, change_1m: 0.031, change_ytd: 0.22, spark: [5900, 6050] },
      { symbol: '^N225', name: 'Nikkei 225', price: 39200, change_1d: -0.009, change_1m: 0.015, change_ytd: 0.14, spark: [39600, 39200] },
    ],
  },
  {
    group: 'Commodities',
    is_yield: false,
    rows: [
      { symbol: 'GC=F', name: 'Gold', price: 2680, change_1d: 0.018, change_1m: 0.042, change_ytd: 0.29, spark: [2600, 2680] },
    ],
  },
  {
    group: 'Rates & volatility',
    is_yield: true,
    rows: [
      { symbol: '^TNX', name: 'US 10Y', price: 4.28, is_yield: true, change_1d_bp: -4, change_1m_bp: -12, change_ytd_bp: 18, spark: [4.32, 4.28] },
    ],
  },
];

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

describe('MarketVisualSummary', () => {
  it('renders cross-asset breadth, leader/laggard pills, switches horizon/heatmap, and dispatches click callbacks', async () => {
    const onOpen = vi.fn();
    const onGo = vi.fn();

    await act(async () => {
      root.render(<MarketVisualSummary groups={SAMPLE_GROUPS} onOpen={onOpen} onGo={onGo} />);
    });

    expect(host.textContent).toContain('Cross-Asset Pulse');
    expect(host.textContent).toContain('2▲');
    expect(host.textContent).toContain('1▼');
    expect(host.textContent).toContain('Gold');
    expect(host.textContent).toContain('Nikkei 225');
    expect(host.querySelector('[aria-label="Cross-asset 1d performance bars"]')).toBeTruthy();

    // Switch to YTD + Heatmap mode
    const ytdBtn = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'ytd')!;
    const heatmapBtn = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('Heatmap'))!;
    await act(async () => {
      ytdBtn.click();
      heatmapBtn.click();
    });
    expect(host.querySelector('[aria-label="Cross-asset ytd market heatmap"]')).toBeTruthy();

    // Clicking leader opens workstation; clicking Macro Desk chip jumps to function
    const goldBtn = [...host.querySelectorAll('button')].find((b) => b.title === 'Open Gold')!;
    const repoBtn = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'REPO')!;
    await act(async () => {
      goldBtn.click();
      repoBtn.click();
    });
    expect(onOpen).toHaveBeenCalledWith('GC=F');
    expect(onGo).toHaveBeenCalledWith('REPO');
  });
});
