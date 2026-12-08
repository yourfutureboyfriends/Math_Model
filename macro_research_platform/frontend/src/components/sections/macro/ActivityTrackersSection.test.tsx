import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ActivityTrackersSection } from './ActivityTrackersSection';
import { signedChange, zeroSpark } from './ActivityTrackersSection.lib';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; vi.unstubAllGlobals(); });

describe('activity tracker helpers', () => {
  it('formats changes and keeps zero inside the sparkline scale', () => {
    expect(signedChange(0.27)).toBe('+0.27');
    expect(signedChange(-0.584)).toBe('−0.58');
    expect(signedChange(0.001)).toBe('0.00');
    expect(signedChange(null)).toBe('—');
    expect(zeroSpark([1, 2], 10, 10)).toEqual({ points: '0,5 10,0', zero: 10 });
    expect(zeroSpark([1], 10, 10).points).toBe('');
  });
});

describe('ActivityTrackersSection', () => {
  it('shows each tracker with its unit, week and changes, and an unavailable tracker with its reason', async () => {
    const payload = {
      available: true, checked: '2026-12-07', freshness_rule: 'rule', note: 'Different scales.', not_included: 'OECD tracker.',
      trackers: [
        { code: 'DE', name: 'Germany', tracker: 'Bundesbank WAI', unit: '% q/q', source: 'Bundesbank', definition: 'd', available: true,
          value: 0.728, week: '2026-11-23', weeks_old: 2, status: 'FRESH', change_4w: 0.57, change_13w: 1.03,
          history: [{ date: '2026-11-16', value: 0.35 }, { date: '2026-11-23', value: 0.73 }] },
        { code: 'CZ', name: 'Czech Republic', tracker: 'Rushin', unit: 'index', source: 'CNB', definition: 'd', available: false, reason: 'HTTP 503' },
      ],
    };
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(payload), { status: 200, headers: { 'content-type': 'application/json' } })));
    host = document.createElement('div'); document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => { root.render(<ActivityTrackersSection />); });
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    const text = host.textContent ?? '';
    expect(text).toContain('Bundesbank WAI · % q/q');
    expect(text).toContain('0.73');
    expect(text).toContain('week of 2026-11-23');
    expect(text).toContain('+1.03');
    expect(text).toContain('Unavailable — HTTP 503');
    await act(async () => { root.unmount(); });
  });
});
