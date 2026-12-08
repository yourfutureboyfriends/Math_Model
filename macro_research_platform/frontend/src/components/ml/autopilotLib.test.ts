import { describe, expect, it } from 'vitest';
import { type Decision, actionTone, stageTone, waitingFor } from './autopilotLib';

const d = (over: Partial<Decision>): Decision => ({ task: 't', title: 'T', served: 'champion', probability: 0.1, action: 'hold', model: null, reason: '', needs: [],
  applied: false, error: null, mode: 'advise', at: '2026-12-08', eligible: [], live_months: 0, cusum: null, ...over });

describe('autopilot helpers', () => {
  it('names what a hold is waiting for', () => {
    expect(waitingFor(d({ needs: ['gain not significant (P(luck) 0.28 vs bar 0.0006); live 0/24 months'] }))).toBe('24 more live-scored months');
    expect(waitingFor(d({ needs: ['gain not significant (P(luck) 0.85 vs bar 0.0006); worse than the champion since 2013'] }))).toBe('a significant gain over the champion');
    expect(waitingFor(d({ needs: [] }))).toBe('nothing; serving normally');
    expect(waitingFor(d({ action: 'promote' }))).toBe('—');
  });

  it('maps states and actions to tones', () => {
    expect(stageTone('healthy')).toBe('ok') && expect(stageTone('paused')).toBe('warn') && expect(stageTone('waiting')).toBe('shadow');
    expect(actionTone('promote')).toBe('prod') && expect(actionTone('rollback')).toBe('warn');
  });
});
