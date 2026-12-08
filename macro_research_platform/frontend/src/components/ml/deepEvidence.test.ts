import { describe, expect, it } from 'vitest';
import { rankedEffects, verdict } from './deepEvidence';

const ev = (deep: number, best: number, rank: number) => ({ deep: { skill: deep, auc: 0.6, brier: 0.2 }, best: { model: 'forest', name: 'Forest', skill: best, auc: 0.8 }, rank, of: 10 });

describe('deep evidence', () => {
  it('classifies the deep model against the best alternative', () => {
    expect(verdict(ev(0.3, 0.2, 1))).toBe('leads');
    expect(verdict(ev(0.2, 0.22, 2))).toBe('close');
    expect(verdict(ev(0.07, 0.27, 7))).toBe('trails');
    expect(verdict(ev(-0.03, -0.01, 3))).toBe('no-skill');
  });

  it('ranks module effects by absolute size, in percentage points', () => {
    const effects = [[[0.01, 0], [-0.05, 0], [0.002, 0]]];
    expect(rankedEffects(effects, 0, 0, ['a', 'b', 'c'])).toEqual([['b', -5], ['a', 1], ['c', 0.2]]);
    expect(rankedEffects(undefined, 0, 0, ['a'])).toEqual([]);
  });
});
