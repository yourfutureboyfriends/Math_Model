import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CallSentimentView } from './CallSentimentViews';
import { guidanceText, peerList, quarterLabel, zWords } from './CallSentimentViews.lib';

vi.mock('@/components/charts/EChart', () => ({ EChart: ({ ariaLabel }: { ariaLabel: string }) => <div data-chart={ariaLabel} /> }));

const tone = (t: number | null) => ({ words: 4000, tone: t, positive_per_1k: 20, negative_per_1k: 8, uncertainty_per_1k: 6.4 });
const row = (o: object) => ({ id: 1, date: '2026-11-02', fiscal_year: 2026, fiscal_quarter: 4, management: tone(0.6), prepared: tone(0.7), answers: tone(0.5),
  questions: tone(0.12), has_qa: true, analysts: 10, guidance: { reaffirmed: 1 }, tone_change: 0.14, tone_z: 1.6, qa_minus_prepared: -0.2,
  reaction: { day1: -0.022, day5: 0.036 }, ...o });
const resp = {
  symbol: 'AAPL', gaps: [{ from: '2025-01-30', to: '2026-07-30', days: 546 }],
  calls: [row({}), row({ id: 2, date: '2026-07-30', fiscal_quarter: 3, tone_change: -0.25, tone_z: null, reaction: { day1: -0.08, day5: -0.1 } })],
  latest: { ...row({}), drivers: { positive: [{ speaker: 'John Ternus', text: 'A record quarter for upgraders.', pos: 2, neg: 0, net: 2 }],
    negative: [{ speaker: 'Kevan Parekh', text: 'Memory costs are a headwind.', pos: 0, neg: 1, net: -1 }] }, analyst_drivers: { positive: [], negative: [] },
    guidance_detail: { counts: { reaffirmed: 1 }, examples: [{ speaker: 'Kevan Parekh', direction: 'reaffirmed', text: 'I would reiterate our outlook.' }] },
    rising: [{ term: 'memory costs', mentions: 6, per_10k: 7.1, per_10k_before: 0.3, lift: 7.3 }], management_names: [], analyst_names: [] },
  tone_vs_reaction: { n: 11, correlation: 0.24, note: 'too few to rely on' }, method: 'Tone = …', source: 'Transcripts: defeatbeta.',
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const urls: string[] = [];
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    urls.push(url);
    const json = url.includes('/peers') ? { rows: [{ symbol: 'AAPL', quarter: 'FY2026 Q4', tone: 0.6, tone_change: 0.14, tone_z: 1.6, uncertainty_per_1k: 6.4, analyst_tone: 0.12, reaction_day1: -0.02 },
      { symbol: 'ZZZZ', error: 'No earnings-call transcripts for ZZZZ in the open dataset.' }] } : resp;
    return new Response(JSON.stringify(json), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('helpers', () => {
  expect(zWords(1.6)).toBe('much more upbeat than usual');
  expect(zWords(-0.7)).toBe('somewhat more downbeat than usual');
  expect(zWords(null)).toBe('not enough earlier calls to compare');
  expect(guidanceText({ reaffirmed: 1, raised: 2 })).toBe('raised ×2 · reaffirmed');
  expect(guidanceText({})).toBe('—');
  expect(peerList('aapl, msft msft;goog')).toEqual(['AAPL', 'MSFT', 'GOOG']);
  expect(quarterLabel({ fiscal_year: 2026, fiscal_quarter: 4, date: '2026-11-02' })).toBe('FY26 Q4');
});

it('shows the latest call against history, its evidence, the gap warning and a peer comparison', async () => {
  await act(async () => root.render(<CallSentimentView symbol="AAPL" />));
  await flush(); await flush();
  const text = host.textContent ?? '';
  expect(urls[0]).toBe('/api/v1/mkt/csnt/AAPL');
  expect(text).toContain('much more upbeat than usual (z +1.60)');
  expect(text).toContain('Calls missing from the dataset: 2025-01-30 → 2026-07-30');
  expect(text).toContain('Memory costs are a headwind.');
  expect(text).toContain('memory costs ×7.3');
  expect(text).toContain('Guidance language: reaffirmed');
  expect(text).toContain('-2.2%');                                               // next day vs SPY
  const form = host.querySelector('input[aria-label="Companies to compare"]')!.closest('form')!;
  const box = form.querySelector('input') as HTMLInputElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(box, 'aapl, zzzz');
    box.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { (form.querySelector('button[type="submit"]') as HTMLButtonElement).click(); });
  await flush(); await flush();
  expect(urls.at(-1)).toBe('/api/v1/mkt/csnt/peers?symbols=AAPL%2CZZZZ');
  expect(host.textContent).toContain('No earnings-call transcripts for ZZZZ');
});
