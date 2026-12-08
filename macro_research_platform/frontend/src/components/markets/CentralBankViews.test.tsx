import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { CbwResponse } from '@/types/markets/research';
import { CbwView } from './CentralBankViews';
import { phraseTitle } from './CentralBankViews.lib';

const bank = (id: string, name: string, extra: Partial<CbwResponse['banks'][number]> = {}): CbwResponse['banks'][number] => ({
  id, name, currency: 'X', status: 'ok', reasons: [], history_items: 0, items: [], latest_decision: null,
  summary: { mean_30d: null, n_30d: 0, mean_prior_60d: null, n_prior_60d: 0, change: null, label: null }, ...extra,
});
const DATA: CbwResponse = {
  as_of: '2026-11-24T10:00:00Z', method: 'Tone = phrases.', source: 'banks',
  banks: [
    bank('fed', 'Federal Reserve', {
      summary: { mean_30d: 1.32, n_30d: 13, mean_prior_60d: 1.74, n_prior_60d: 2, change: -0.42, label: 'hawkish' },
      latest_decision: { date: '2026-10-28', title: 'Federal Reserve issues FOMC statement', link: 'https://f/d', action: 'hold', score: 9.8, label: 'hawkish' },
      items: [
        { date: '2026-11-20', kind: 'speech', speaker: 'Cook', title: 'The U.S. Economy in Global Context', link: 'https://f/s1',
          score: 1.53, label: 'hawkish', words: 1300, hawkish: { 'price pressures': 2 }, dovish: {}, negated: { 'rate cuts': 1 } },
        { date: '2026-10-28', kind: 'decision', speaker: null, title: 'Federal Reserve issues FOMC statement', link: 'https://f/d',
          score: 9.8, label: 'hawkish', action: 'hold', words: 400, hawkish: {}, dovish: {}, negated: {} },
      ] }),
    bank('rba', 'Reserve Bank of Australia', {
      status: 'degraded', reasons: ['rba.gov.au: HTTP 503'],
      items: [{ date: '2026-11-09', kind: 'speech', speaker: null, title: 'Cheaper intelligence', link: 'https://r/s', score: null, error: '404 Not Found' }] }),
  ],
};
vi.mock('./shared.lib', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./shared.lib')>()),
  useJSON: () => ({ data: DATA, error: null, loading: false }),
}));

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const click = (text: string) => act(() => { Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(text))!.click(); });

it('shows each bank’s 30-day tone, the change and its last decision', async () => {
  await act(async () => root.render(<CbwView />));
  expect(host.textContent).toContain('+1.32');
  expect(host.textContent).toContain('vs prior 60 days +1.74 (-0.42)');
  expect(host.textContent).toContain('Last decision: 2026-10-28 hold');
  expect(host.textContent).toContain('rba.gov.au: HTTP 503');
  expect(host.textContent).toContain('no scored items');
});

it('lists items newest first, unscored ones say so, and filters by bank and type', async () => {
  await act(async () => root.render(<CbwView />));
  const rows = () => Array.from(host.querySelectorAll('tbody tr')).map((r) => r.textContent ?? '');
  expect(rows()[0]).toContain('Cook');
  expect(rows().find((r) => r.includes('Cheaper intelligence'))).toContain('not scored');
  click('Decisions & minutes');
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toContain('hold');
  click('All');
  click('Reserve Bank of Australia');
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toContain('RBA');
});

it('the hover text lists every counted and negated phrase', () => {
  expect(phraseTitle({ hawkish: { 'price pressures': 2 }, dovish: {}, negated: { 'rate cuts': 1 }, words: 1300 }))
    .toBe('Hawkish: price pressures ×2\nDovish: none\nNegated (not counted): rate cuts\n1300 words');
});
