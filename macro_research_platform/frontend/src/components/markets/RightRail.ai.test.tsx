import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AiChat, CheckLine } from './RightRail';

vi.mock('./shared.lib', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./shared.lib')>()),
  useJSON: () => ({ data: { available: true, provider: 'groq', model: 'm', models: ['m'], tools: [] }, error: null, loading: false, retry: () => {} }),
}));

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); Element.prototype.scrollIntoView = vi.fn(); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('the check line counts supported figures and lists the ones not found', async () => {
  await act(async () => root.render(<CheckLine v={{ figures_checked: 2, figures_supported: 1, figures_uncited: 1, bad_citations: [7], method: 'm',
    unsupported: [{ figure: '$9 billion', cited: [1], sentence: 'and $9 billion more next year [1].' }] }} />));
  expect(host.textContent).toContain('Checked: 1 of 2 cited figures found in their sources');
  expect(host.textContent).toContain('1 figure without a citation');
  expect(host.textContent).toContain('citation [7] has no source');
  expect(host.textContent).toContain('$9 billion not found in [1]');
});

it('an answer shows its source documents as links and the check', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({
    reply: 'Apple says tariffs cost **$1.1 billion** [1].', model: 'm', seconds: 2,
    tool_calls: [{ name: 'compare_filings', args: { symbols: ['AAPL'] }, ok: true }],
    citations: [{ n: 1, label: 'compare filings AAPL “tariff”', source: 'SEC EDGAR filing text, several companies', ok: true,
      target: { mode: 'markets', code: 'DS', symbol: null }, links: [{ url: 'https://www.sec.gov/aapl-10k', label: 'AAPL · 10-K filed 2026-11-01' }] }],
    verification: { figures_checked: 1, figures_supported: 1, figures_uncited: 0, bad_citations: [], unsupported: [], method: 'm' } }) })));
  await act(async () => root.render(<AiChat />));
  const box = host.querySelector('textarea')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, 'tariffs?');
    box.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { (host.querySelector('button[aria-label="Send"]') as HTMLButtonElement).click(); });
  const link = host.querySelector('a[href="https://www.sec.gov/aapl-10k"]');
  expect(link?.textContent).toContain('AAPL · 10-K filed 2026-11-01');
  expect(link?.getAttribute('rel')).toContain('noopener');
  expect(host.textContent).toContain('Compared filings');
  expect(host.textContent).toContain('Checked: 1 of 1 cited figures found in their sources');
});

it('renders model tables and headings as elements, never as HTML', async () => {
  const { Rich } = await import('./RightRail');
  await act(async () => root.render(<Rich text={'### Key points\n| Bank | Said |\n|---|---|\n| **ECB** | wages muted [1] |\n| BoE | <img src=x onerror=alert(1)> |'} />));
  expect(host.querySelector('p.font-semibold')?.textContent).toBe('Key points');
  expect(Array.from(host.querySelectorAll('th')).map((t) => t.textContent)).toEqual(['Bank', 'Said']);
  expect(host.querySelectorAll('tbody tr')).toHaveLength(2);
  expect(host.querySelector('tbody strong')?.textContent).toBe('ECB');
  expect(host.querySelector('img')).toBeNull();
  expect(host.textContent).not.toContain('|');
});
