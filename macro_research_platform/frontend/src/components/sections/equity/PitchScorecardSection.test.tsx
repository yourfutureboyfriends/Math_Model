import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PitchScorecardSection } from './PitchScorecardSection';
import { brierWords, committeeWords } from './PitchScorecard.lib';

const st = (o: object) => ({ measured: 2, hit_rate: 0.5, avg_signed_excess: 0.03, median_signed_excess: 0.03, best: 1, worst: 2, reached_base_rate: 0.5,
  broke_worst_rate: 0.5, matured: 1, brier: 0.3, small_sample: true, ...o });
const resp = {
  fund_benchmark: 'SPY', benchmark_label: 'S&P 500 (SPY, total return)', base_currency: 'USD', pitches: 4, errors: {}, method: 'Returns: …', computed: '2026-11-25',
  firm: st({}), committee: { approved: st({}), rejected: st({ measured: 1, avg_signed_excess: 0.2 }), reading: 'Rejected pitches are followed…' },
  analysts: [{ analyst: 'ana', pitches: 3, approved: 2, rejected: 0, open: 1, approval_rate: 1, ...st({}) }, { analyst: 'ben', pitches: 1, approved: 0, rejected: 1, open: 0, approval_rate: 0, ...st({ measured: 0, hit_rate: null, avg_signed_excess: null, median_signed_excess: null, brier: null }) }],
  rows: [
    { id: 1, symbol: 'XOM', analyst: 'ana', status: 'approved', decided_at: '2026-06-01', end: '2026-11-25', open: true, measurable: true, direction: 'long', days: 177,
      return: 0.21, benchmark_return: 0.05, signed_excess: 0.152, reached_base: '2026-09-02', reached_best: null, broke_worst: null, matured: false },
    { id: 3, symbol: 'TSLA', analyst: 'ben', status: 'rejected', decided_at: '2026-07-01', end: '2026-11-25', open: false, measurable: true, direction: 'short', days: 147,
      return: -0.3, benchmark_return: 0, signed_excess: 0.43, reached_base: null, reached_best: null, broke_worst: null, matured: false },
    { id: 4, symbol: 'ZZZ', analyst: 'ana', status: 'closed', decided_at: '2026-05-01', end: '2026-08-01', open: false, measurable: false, reason: 'no price on the decision day' }],
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(resp), { status: 200 })));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('words for calibration and the committee', () => {
  expect(brierWords(0.3, 7)).toBe('better than guessing (7 matured)');
  expect(brierWords(0.67, 2)).toBe('about as good as guessing (2 matured, too few to judge)');
  expect(brierWords(null, 0)).toBe('no pitch has reached its horizon yet');
  expect(committeeWords(st({ avg_signed_excess: 0.08, small_sample: false }) as never, st({ avg_signed_excess: 0.02, small_sample: false }) as never))
    .toBe('Approved pitches beat the ones passed on by 6 pp on average.');
  expect(committeeWords(st({}) as never, st({ avg_signed_excess: 0.2 }) as never)).toBe('The pitches passed on did 17 pp better than the approved ones — small samples, read with care.');
  expect(committeeWords(st({ measured: 0 }) as never, st({}) as never)).toMatch('Not enough');
});

it('shows the firm, committee, analysts and every pitch, and filters by analyst', async () => {
  await act(async () => root.render(<PitchScorecardSection />));
  await flush();
  const t = host.textContent ?? '';
  expect(t).toContain('Hit rate (approved)50%');
  expect(t).toContain('The pitches passed on did 17 pp better than the approved ones');
  expect(t).toContain('base 2026-09-02');
  expect(t).toContain('no price on the decision day');
  expect(t).toContain('short · 147d');
  await act(async () => { (Array.from(host.querySelectorAll('tbody tr')).find((r) => r.textContent?.startsWith('ben')) as HTMLElement).click(); });
  expect(host.textContent).toContain('Every decided pitch — ben');
  expect(host.textContent).not.toContain('XOM #1');
});
