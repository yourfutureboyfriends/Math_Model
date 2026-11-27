import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PostMortemSection } from './PostMortemSection';
import { allowedVerdicts, lines } from './PostMortem.lib';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let replies: Record<string, unknown> = {};
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    const key = Object.keys(replies).sort((a, b) => b.length - a.length).find((k) => u.startsWith(k));
    return new Response(JSON.stringify(key ? replies[key] : {}), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;
const type = (el: HTMLTextAreaElement, v: string) => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};
const choose = async (sel: HTMLSelectElement, v: string) => { await act(async () => { sel.value = v; sel.dispatchEvent(new Event('change', { bubbles: true })); }); };

const VERDICTS = { right_right: 'Right, for the right reasons', right_wrong: 'Right, for the wrong reasons (luck)',
  wrong_right: 'Wrong, for the right reasons', wrong_wrong: 'Wrong' };
const VIEW = {
  pitch: { id: 4, symbol: 'XYZ', title: 'XYZ long', analyst: 'ana', decided_at: '2026-03-01', closed_at: '2026-11-01', closed_price: 131.5 },
  template: { thesis_text: 'Margins recover.', catalysts: [{ event: 'Q3 results', expected_date: '2026-10-20', status: 'pending', note: '' }],
    kills: [{ description: 'below 70', type: 'price_below', triggered: false, acted: false, note: '' }] },
  post_mortem: null, verdicts: VERDICTS, errors: ['thesis', 'timing', 'catalyst', 'none'],
  facts: { measurable: true, direction: 'long', return: 0.3, benchmark_return: 0.05, signed_excess: 0.238, hit: true, days: 245,
    reached_base: '2026-08-01', reached_best: null, broke_worst: null, outcome: 'base', brier: 0.38, fund_benchmark: 'SPY',
    decided_at: '2026-03-01', closed_at: '2026-11-01' },
};

it('helpers', () => {
  expect(allowedVerdicts({ hit: true })).toEqual(['right_right', 'right_wrong']);
  expect(allowedVerdicts({ hit: false })).toEqual(['wrong_right', 'wrong_wrong']);
  expect(allowedVerdicts({})).toHaveLength(4);
  expect(lines('a\n\n b ')).toEqual(['a', 'b']);
});

it('lists what is owed, opens a closed pitch and saves the draft', async () => {
  replies = {
    '/api/v1/post-mortems/pitch/4': VIEW,
    '/api/v1/post-mortems': { items: [], due: [{ pitch_id: 4, symbol: 'XYZ', title: 'XYZ long', analyst: 'ana', closed_at: '2026-11-01', days_since_close: 26, post_mortem: null }],
      library: { post_mortems: 0, verdicts: {}, errors: {}, lessons: [], luck_share: null, reading: '' } },
  };
  await act(async () => root.render(<PostMortemSection />));
  await flush();
  expect(host.textContent).toContain('owed a post-mortem (1)');
  expect(host.textContent).toContain('not started');
  await act(async () => { btn('XYZ').click(); });
  await flush();
  const t = host.textContent ?? '';
  expect(t).toContain('signed excess +23.8% — the call worked');
  expect(t).toContain('base case reached 2026-08-01');
  const verdict = host.querySelector('select[aria-label="Verdict"]') as HTMLSelectElement;
  expect(Array.from(verdict.options).map((o) => o.value)).toEqual(['', 'right_right', 'right_wrong']);   // a winner can't be "wrong"
  expect(btn('Save draft').disabled).toBe(true);
  await choose(verdict, 'right_wrong');
  await choose(host.querySelector('select[aria-label="Catalyst Q3 results"]') as HTMLSelectElement, 'late');
  type(host.querySelector('textarea[aria-label="Lessons"]') as HTMLTextAreaElement, 'Check the catalyst calendar weekly');
  expect(btn('Save draft').disabled).toBe(true);                         // luck needs a named error
  await act(async () => { btn('Catalyst').click(); });
  expect(btn('Save draft').disabled).toBe(false);
  await act(async () => { btn('Save draft').click(); });
  await flush();
  const post = calls.find(([u, m]) => u === '/api/v1/post-mortems/pitch/4' && m === 'POST')?.[2] as Record<string, unknown>;
  expect(post.verdict).toBe('right_wrong');
  expect(post.errors).toEqual(['catalyst']);
  expect(post.lessons).toEqual(['Check the catalyst calendar weekly']);
  expect((post.catalysts as { status: string }[])[0].status).toBe('late');
});

it('a submitted one is read-only and can be sent back with a note', async () => {
  const pmRow = { id: 9, pitch_id: 4, symbol: 'XYZ', author: 'ana', status: 'submitted', verdict: 'right_right', verdict_label: 'Right', thesis: 'held',
    catalysts: VIEW.template.catalysts, kills: VIEW.template.kills, errors: [], went_right: '', went_wrong: '', lessons: ['x'], facts: VIEW.facts,
    reviewer: null, reviewed_at: null, review_note: null, updated_at: '' };
  replies = {
    '/api/v1/post-mortems/pitch/4': { ...VIEW, post_mortem: pmRow },
    '/api/v1/post-mortems/9/review': { ...pmRow, status: 'draft' },
    '/api/v1/post-mortems': { items: [pmRow], due: [{ pitch_id: 4, symbol: 'XYZ', analyst: 'ana', closed_at: '2026-11-01', days_since_close: 26, post_mortem: { id: 9, status: 'submitted' } }],
      library: { post_mortems: 0, verdicts: {}, errors: {}, lessons: [], luck_share: null, reading: '' } },
  };
  await act(async () => root.render(<PostMortemSection />));
  await flush();
  await act(async () => { btn('XYZ').click(); });
  await flush();
  expect(btn('Save draft')).toBeUndefined();
  expect((host.querySelector('fieldset') as HTMLFieldSetElement).disabled).toBe(true);
  expect(btn('Send back').disabled).toBe(true);
  const noteEl = host.querySelector('input[aria-label="Review note"]') as HTMLInputElement;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(noteEl, 'Quantify the timing error');
  noteEl.dispatchEvent(new Event('input', { bubbles: true }));
  await act(async () => { btn('Send back').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/post-mortems/9/review' && m === 'POST')?.[2]).toEqual({ approve: false, note: 'Quantify the timing error' });
});
