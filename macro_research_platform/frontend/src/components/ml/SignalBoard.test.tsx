import type { MlTaskRow } from '@/types/ml';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SignalBoard, TaskHero } from './SignalBoard';
import { fitStateText } from './SignalBoard.lib';
import { WIDE, sceneLayout } from './ResearchGraphCanvas.lib';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('shows served signals and says which tasks are being fitted or waiting', async () => {
  const tasks = [
    { task: 'a', title: 'Ready task', ready: true, signal: { probability: 0.25, model: 'champion', skill_vs_base_rate: 0.1 }, network_range: [0.2, 0.3], base_rate: 0.1, flags: [] },
    { task: 'b', title: 'Fitting task', ready: false, training: true },
    { task: 'c', title: 'Waiting task', ready: false, queued: true },
  ];
  await act(async () => root.render(<SignalBoard tasks={tasks as MlTaskRow[]} />));
  const cards = host.querySelectorAll('.ml-card');
  expect(cards).toHaveLength(3);
  expect(cards[0].textContent).toContain('25.0%');
  expect(cards[0].querySelector('.ml-gauge-base')).not.toBeNull();             // base rate drawn on the gauge
  expect(cards[1].textContent).toContain('Fitting in the background worker');
  expect(cards[2].textContent).toContain('Queued');
});

it('lays the evidence map out to the pane: columns when wide, stacked bands when narrow', () => {
  const nodes = [{ id: 's', kind: 'source', label: 'Source', detail: '' }, { id: 'f', kind: 'factor', label: 'A long factor label for testing', detail: '' }, { id: 'm', kind: 'model', label: 'Model', detail: '' }];
  const wide = sceneLayout(nodes, 1240), narrow = sceneLayout(nodes, 600);
  expect(wide.vertical).toBe(false);
  expect(narrow.vertical).toBe(true);
  expect(WIDE).toBeGreaterThan(600);
  for (const s of [wide, narrow]) for (const n of s.placed) { expect(n.x).toBeGreaterThan(0); expect(n.x).toBeLessThan(s.width); }
  const y = (s: typeof narrow, id: string) => s.placed.find((n) => n.id === id)!.y;
  expect(y(narrow, 's')).toBeLessThan(y(narrow, 'f'));                         // stages flow top to bottom
  expect(narrow.bands.map((b) => b.label)).toEqual(['Sources', 'Factors', 'Shared model']);
});

it('shows the dashboard headline a challenger task is measured against', async () => {
  const tasks = [{ task: 'recession_12m', title: 'US recession within 12 months', ready: true, flags: [], base_rate: 0.17,
    signal: { probability: 0.079, model: 'champion', skill_vs_base_rate: 0.23 },
    headline: { label: 'Dashboard headline', probability: 0.0495, model: 'Ensemble', relation: 'Challenger' } }];
  await act(async () => root.render(<SignalBoard tasks={tasks as unknown as MlTaskRow[]} />));
  const card = host.querySelector('.ml-card')!;
  expect(card.textContent).toContain('7.9%');
  expect(card.textContent).toContain('Dashboard headline 5.0%');
  expect(card.textContent).toContain('challenger');
});

it('names every no-result state: cold start, queued, failed and changed definitions', () => {
  expect(fitStateText({ ready: false }).text).toBe('No fitted result yet');
  expect(fitStateText({ ready: false, queued: true }).state).toBe('queued');
  const failed = fitStateText({ ready: false, fit: { state: 'failed', error: 'RuntimeError: provider down' } });
  expect(failed.state).toBe('failed');
  expect(failed.text).toContain('provider down');
  expect(fitStateText({ ready: false, state: 'incompatible' }).text).toContain('not served');
  // a queued refit outranks an older failure
  expect(fitStateText({ ready: false, queued: true, fit: { state: 'failed' } }).state).toBe('queued');
});

it('labels a stale result as stale while its refit runs, and keeps serving it', async () => {
  const t = { task: 'recession_12m', title: 'US recession within 12 months', ready: true, flags: [], base_rate: 0.17, month: '2026-10',
    state: 'stale', training: true, signal: { probability: 0.08, model: 'champion', skill_vs_base_rate: 0.2 }, as_of: '2026-09' };
  await act(async () => root.render(<TaskHero tasks={[t] as unknown as Parameters<typeof TaskHero>[0]['tasks']} />));
  expect(host.textContent).toContain('8.0%');
  expect(host.textContent).toContain('2026-10');
  expect(host.textContent).toContain('stale fit · refit running');
  await act(async () => root.render(<TaskHero tasks={[{ ...t, state: 'fresh', month: '2026-11', training: false, queued: true }] as unknown as Parameters<typeof TaskHero>[0]['tasks']} />));
  expect(host.textContent).toContain('refit · current result still served');
  expect(host.textContent).not.toContain('stale fit');
});
