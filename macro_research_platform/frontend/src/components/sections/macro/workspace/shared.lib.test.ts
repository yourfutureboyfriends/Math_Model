import { describe, expect, it } from 'vitest';
import { zonedWallTimeToUtc } from './shared.lib';
import { comparePoint } from './WhatChanged.lib';

describe('release time entry', () => {
  it('reads the wall time in the event timezone across daylight saving', () => {
    expect(zonedWallTimeToUtc('2026-12-10T08:30', 'America/New_York')).toBe('2026-12-10T13:30:00.000Z');   // EST
    expect(zonedWallTimeToUtc('2026-07-10T08:30', 'America/New_York')).toBe('2026-07-10T12:30:00.000Z');   // EDT
    expect(zonedWallTimeToUtc('2026-03-26T10:00', 'Europe/London')).toBe('2026-03-26T10:00:00.000Z');      // GMT, before BST
    expect(zonedWallTimeToUtc('2026-11-17T10:30', 'Asia/Tokyo')).toBe('2026-11-17T01:30:00.000Z');
  });
  it('compares against stored snapshots, never a reconstructed past', () => {
    expect(comparePoint('previous')).toBe('previous');
    expect(comparePoint('24h', Date.UTC(2026, 10, 15))).toBe('2026-11-14T00:00:00.000Z');
  });
});
