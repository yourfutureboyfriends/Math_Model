import { describe, expect, it } from 'vitest';
import { type LedgerEvent, briefSections } from './briefChanges.lib';
import type { Overview } from './WhatChanged';

const base: Overview = { available: true, comparison_available: true, history_starts: '2026-11-14T00:00:00+00:00', method: '',
  current: { id: 2, captured_at: '2026-11-15T00:00:00+00:00', last_seen_at: '2026-11-15T00:00:00+00:00', server_status: 'current', model_version: 'v1' },
  base: { id: 1, captured_at: '2026-11-14T00:00:00+00:00' },
  items: [
    { type: 'new_release', statement: 'UNRATE: new observation for 2026-10-01', link: { panel: 'economic-calendar' }, evidence: { base_snapshot: 1, current_snapshot: 2 } },
    { type: 'model_output', statement: 'Recession probability moved 0.06 → 0.12', link: { panel: 'key-metrics' }, evidence: { base_snapshot: 1, current_snapshot: 2 } },
    { type: 'attribution', basis: 'new_data', statement: 'Tracked input observations changed' },
  ],
  gaps: [{ type: 'data_gap', statement: 'CPI: late', link: { panel: 'system-health' } }],
  disagreements: [{ type: 'disagreement', statement: 'Nowcasts differ by 1.2 pp', link: { panel: 'nowcast' } }],
  upcoming: [{ indicator: 'CPI', date: '2026-12-10', date_basis: 'scheduled' }] };

describe('Daily Brief evidence', () => {
  it('says comparison history is unavailable instead of reconstructing it', () => {
    expect(briefSections(null, null).history).toContain('comparison history is unavailable');
    const one = briefSections({ ...base, comparison_available: false, items: [] }, []);
    expect(one.history).toContain('only one snapshot');
    expect(one.newReleases).toEqual([]);
  });

  it('separates data-driven from model/config-driven output changes and links every line', () => {
    const s = briefSections(base, []);
    expect(s.newReleases[0]).toMatchObject({ panel: 'economic-calendar', evidence: 'snapshot #1 → #2' });
    expect(s.modelFromData).toHaveLength(1);
    expect(s.modelFromConfig).toHaveLength(0);
    const cfg = briefSections({ ...base, items: base.items.map((i) => i.type === 'attribution' ? { ...i, basis: 'model_or_configuration' } : i) }, []);
    expect(cfg.modelFromConfig).toHaveLength(1);
    const both = briefSections({ ...base, items: base.items.map((i) => i.type === 'attribution' ? { ...i, basis: 'both' } : i) }, []);
    expect(both.modelUnattributed[0].text).toContain('not separable');
    expect(s.sourceIssues[0].panel).toBe('system-health');
    expect(s.disagreements[0].panel).toBe('nowcast');
  });

  it('adds recent ledger actuals/revisions and upcoming ledger events, skipping cancelled ones', () => {
    const now = Date.parse('2026-11-15T12:00:00Z');
    const ev = (id: string, type: string, status = 'scheduled', when = '2026-11-18T13:30:00+00:00'): LedgerEvent => ({ event_id: id + '0123456789',
      identity: { country: 'US', indicator: 'CPI', reference_period: '2026-10', units: 'percent' },
      entries: [{ entry_type: type, value: 0.3, published_at: '2026-11-14T13:30:00+00:00', server_received_at: '2026-11-14T14:00:00+00:00', source: 'BLS' }],
      schedule: { scheduled_at_utc: when, local: '2026-11-18T08:30:00-05:00', timezone: 'America/New_York', time_known: true, event_status: status } });
    const s = briefSections(base, [ev('a', 'actual'), ev('b', 'revision'), ev('c', 'forecast', 'cancelled')], now);
    expect(s.newReleases.some((l) => l.panel === 'macro-releases' && l.text.includes('actual 0.3'))).toBe(true);
    expect(s.revisions.some((l) => l.text.includes('revised to 0.3'))).toBe(true);
    expect(s.upcoming.filter((l) => l.panel === 'macro-releases')).toHaveLength(2);
  });
});
