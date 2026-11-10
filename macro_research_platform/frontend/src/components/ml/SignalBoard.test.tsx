import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SignalBoard } from './SignalBoard';
import { sceneLayout, WIDE } from './ResearchGraphCanvas';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('shows served signals and says which tasks are being fitted or waiting', async () => {
  const tasks = [
    { task: 'a', title: 'Ready task', ready: true, signal: { probability: 0.25, model: 'champion', skill_vs_base_rate: 0.1 }, network_range: [0.2, 0.3], base_rate: 0.1, flags: [] },
    { task: 'b', title: 'Fitting task', ready: false, training: true },
    { task: 'c', title: 'Waiting task', ready: false, queued: true },
  ];
  await act(async () => root.render(<SignalBoard tasks={tasks} />));
  const cards = host.querySelectorAll('.ml-card');
  expect(cards).toHaveLength(3);
  expect(cards[0].textContent).toContain('25.0%');
  expect(cards[0].querySelector('.ml-gauge-base')).not.toBeNull();             // base rate drawn on the gauge
  expect(cards[1].textContent).toContain('Fitting models');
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
