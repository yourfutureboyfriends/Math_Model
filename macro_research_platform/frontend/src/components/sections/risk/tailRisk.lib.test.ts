import { describe, expect, it } from 'vitest';
import { describeTail, tailSample } from './tailRisk.lib';

describe('describeTail', () => {
  it('shows a positive loss magnitude as a loss', () => {
    expect(describeTail(0.0103)).toEqual({ text: '1.03% loss', isLoss: true, note: '' });
  });
  it('never calls a negative value (a gain) a loss', () => {
    const d = describeTail(-0.002);
    expect(d.text).toBe('+0.20% gain');
    expect(d.isLoss).toBe(false);
    expect(d.text).not.toMatch(/loss/);
  });
  it('treats zero as flat', () => {
    expect(describeTail(0).isLoss).toBe(false);
  });
  it('keeps missing values missing', () => {
    expect(describeTail(null).text).toBe('--');
    expect(describeTail(Number.NaN).text).toBe('--');
  });
});

describe('tailSample', () => {
  it('names the tail and the sample', () => {
    expect(tailSample(12, 250)).toBe('worst 12 of 250 days');
    expect(tailSample(1, 20)).toBe('worst day of 20');
    expect(tailSample(null, 250)).toBe('');
  });
});
