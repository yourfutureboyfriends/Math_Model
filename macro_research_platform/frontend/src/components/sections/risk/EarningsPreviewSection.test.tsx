import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { EarningsPreviewSection } from './EarningsPreviewSection';
import { big, parseWatch } from './EarningsPreview.lib';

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
const type = (el: HTMLInputElement | HTMLTextAreaElement, v: string) => {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, 'value')?.set?.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};

const PREVIEW = {
  symbol: 'MSFT', report_date: '2027-01-27', days_to_report: 61, currency: 'USD', last_close: 490, restricted: false, source: 'Yahoo Finance',
  coverage_note: 'Consensus is a live snapshot.',
  consensus: { eps: 4.85, eps_low: 4.82, eps_high: 4.97, eps_analysts: 24, eps_year_ago: 4.14, eps_growth: 0.17, eps_dispersion: 0.03, revenue: 96.7e9,
    revenue_low: 95.6e9, revenue_high: 97.9e9, revenue_analysts: 37, revenue_growth: 0.19, drift_7d: 0, drift_30d: 0.008, drift_90d: 0.005,
    revisions_up_30d: 15, revisions_down_30d: 5, currency: 'USD' },
  track_record: { quarters: [{ date: '2026-10-28', eps_estimate: 4.72, eps_reported: 4.89, surprise_pct: 3.59, reaction: -0.002 }], sample: 12, beat_rate: 1,
    avg_surprise_pct: 6.1, median_surprise_pct: 5.8, beat_streak: 12, avg_abs_reaction: 0.053, reaction_sample: 12, fell_on_beat: 9, beats_with_reaction: 12 },
  bar: { level: 'high', score: 2, why: ['beat 12 quarters in a row — a beat is expected'] },
  options: { implied_move: 0.113, basis: 'event only', expiries: ['2027-01-15', '2027-02-19'], expiry_gap_days: 35, rough: 'the expiries either side are 35 days apart',
    typical_move: 0.053, ratio: 2.14 },
  position: { quantity: 100, market_value: 49000, weight: 0.02, books: ['Equity'], at_stake: 5537 },
  pitch: null, previews: [],
};

it('helpers', () => {
  expect(parseWatch('cloud growth\n\n  margins \n')).toEqual(['cloud growth', 'margins']);
  expect(big(96.7e9)).toBe('96.7bn');
  expect(big(null)).toBe('—');
});

it('lists the holdings reporting, opens a preview and saves the call', async () => {
  replies = {
    '/api/v1/earnings-preview/calls': { previews: [], record: { calls: 0, right: 0, hit_rate: null, by_author: [] }, due: 0 },
    '/api/v1/earnings-preview/book': { days: 30, nav: 2.5e6, base_currency: 'USD', missing: 1, no_date: [],
      rows: [{ symbol: 'MSFT', date: '2027-01-27', implied_move: 0.113, at_stake: 5537, position: { market_value: 49000, weight: 0.02 }, preview: null }] },
    '/api/v1/earnings-preview/MSFT': PREVIEW,
    '/api/v1/earnings-preview': { id: 1 },
  };
  await act(async () => root.render(<EarningsPreviewSection />));
  await flush();
  expect(host.textContent).toContain('1 without a preview');
  expect(host.textContent).toContain('no preview written');
  await act(async () => { btn('2027-01-27').click(); });
  await flush();
  const t = host.textContent ?? '';
  expect(t).toContain('High bar');
  expect(t).toContain('96.7bn');
  expect(t).toContain('2.14× usual');
  expect(t).toContain('Rough: the expiries either side are 35 days apart');
  expect(t).toContain('fell after 9 of 12 beats');
  // a beat needs our number before it can be saved
  const sel = host.querySelector('select[aria-label="Our view"]') as HTMLSelectElement;
  await act(async () => { sel.value = 'above'; sel.dispatchEvent(new Event('change', { bubbles: true })); });
  expect(btn('Save the call').disabled).toBe(true);
  type(host.querySelector('input[aria-label="Our EPS"]') as HTMLInputElement, '5.0');
  type(host.querySelector('textarea[aria-label="What to watch"]') as HTMLTextAreaElement, 'Azure growth\nguidance');
  await act(async () => { btn('Save the call').click(); });
  await flush();
  const post = calls.find(([u, m]) => u === '/api/v1/earnings-preview' && m === 'POST');
  expect(post?.[2]).toEqual({ symbol: 'MSFT', report_date: '2027-01-27', view: 'above', plan: 'hold', our_eps: 5, our_revenue: null,
    watch: ['Azure growth', 'guidance'], plan_note: '' });
  expect(host.textContent).toContain('Call saved for MSFT');
});

it('scores a locked call', async () => {
  replies = {
    '/api/v1/earnings-preview/book': { days: 30, nav: null, base_currency: 'USD', missing: 0, no_date: [], rows: [] },
    '/api/v1/earnings-preview/calls': { due: 1, record: { calls: 0, right: 0, hit_rate: null, by_author: [] }, previews: [
      { id: 7, symbol: 'AAPL', report_date: '2026-10-30', author: 'ana', created_at: '', updated_at: '2026-10-20', view: 'above', our_eps: 1.8, our_revenue: null,
        watch: [], plan: 'hold', plan_note: '', consensus: { eps: 1.75 }, reported_eps: null, surprise_pct: null, outcome: null, call_right: null,
        reaction: null, scored_at: null, outcome_note: null, locked: true }] },
    '/api/v1/earnings-preview/7/score': { symbol: 'AAPL', outcome: 'above', call_right: true },
  };
  await act(async () => root.render(<EarningsPreviewSection />));
  await flush();
  expect(host.textContent).toContain('1 to score');
  await act(async () => { btn('Score').click(); });
  await flush();
  expect(calls.some(([u, m]) => u === '/api/v1/earnings-preview/7/score' && m === 'POST')).toBe(true);
  expect(host.textContent).toContain('AAPL reported above consensus — the call was right.');
});
