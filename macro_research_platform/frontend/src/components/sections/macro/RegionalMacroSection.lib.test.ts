import { describe, expect, it } from 'vitest';
import { type Cell, type Row, commonPeriod, commonStatusText, definitionNotes, display, exportTable } from './RegionalMacroSection.lib';

const unit = (measure: string) => ({ units: 'pct_change', transformation: 'yoy', adjustment: 'nsa', basis: 'nominal', measure, label: '% y/y' });
const cell = (value: number | null, period: string | null, measure = 'National CPI'): Cell =>
  ({ value, period, source: 'OECD', state: 'CURRENT', status: 'FRESH', unit: unit(measure) });
const empty = cell(null, null);
const row = (code: string, cpi: Cell, history: { period: string; value: number }[] = []): Row =>
  ({ code, name: code, region: 'Europe', cpi, core_cpi: empty, unemployment: empty, gdp: empty, ten_year: empty, three_month: empty, history: { cpi: history } });

describe('Global Macro comparison', () => {
  const de = row('DE', cell(2.3, '2026-10', 'HICP'), [{ period: '2026-09', value: 2.1 }, { period: '2026-10', value: 2.3 }]);
  const us = row('US', cell(0, '2026-09'), [{ period: '2026-08', value: 0.4 }, { period: '2026-09', value: 0 }]);
  const au = row('AU', cell(3.0, '2026-Q3'));

  it('latest-available mode shows each economy\'s own period, keeping a valid zero', () => {
    const c = commonPeriod([de, us], 'cpi');
    expect(display(us, 'cpi', 'latest', c)).toEqual({ value: 0, period: '2026-09', reason: null });
    expect(display(de, 'cpi', 'latest', c).period).toBe('2026-10');
  });

  it('common-period mode aligns on the latest period all economies share, from history', () => {
    const c = commonPeriod([de, us, au], 'cpi');
    expect(c).toMatchObject({ period: '2026-09', frequency: 'M', excluded: ['AU'], status: 'found', latestDiffer: true });
    expect(display(de, 'cpi', 'common', c)).toEqual({ value: 2.1, period: '2026-09', reason: null });
    expect(display(us, 'cpi', 'common', c)).toEqual({ value: 0, period: '2026-09', reason: null });
  });

  it('never puts a quarterly value on a monthly common period', () => {
    const c = commonPeriod([de, us, au], 'cpi');
    const d = display(au, 'cpi', 'common', c);
    expect(d.value).toBeNull();
    expect(d.reason).toContain('quarterly');
  });

  it('blanks values that have no observation for the common period instead of moving them', () => {
    const fr = row('FR', cell(1.2, '2026-10'));                     // no history: only its latest month
    const c = commonPeriod([de, fr], 'cpi');
    expect(c.period).toBe('2026-10');
    const c2 = commonPeriod([de, us, fr], 'cpi');
    expect(c2.period).toBeNull();
    expect(c2.status).toBe('insufficient_history');
    expect(c2.withoutHistory).toEqual(['FR']);
    expect(display(fr, 'cpi', 'common', c2).reason).toContain('undetermined');
  });

  it('discloses definition differences (HICP vs national CPI)', () => {
    expect(definitionNotes([de, us], 'cpi')).toEqual(['HICP: DE', 'National CPI: US']);
    expect(definitionNotes([us], 'cpi')).toEqual([]);
  });

  it('exports units, measure, period, source, state and mode for every value', () => {
    const t = exportTable([de, au], ['cpi'], 'common');
    expect(t.columns).toEqual(expect.arrayContaining(['units', 'measure', 'reference_period', 'source', 'release_state', 'comparison_mode']));
    const auRow = t.rows.find((r) => r[1] === 'AU')!;
    expect(auRow[4]).toBeNull();
    expect(auRow[t.columns.indexOf('note')]).toContain('quarterly');
    expect(t.rows.find((r) => r[1] === 'DE')![t.columns.indexOf('measure')]).toBe('HICP');
  });

  it('finds an earlier shared quarter when latest quarters differ (GDP)', () => {
    const q = (code: string, latest: string, hist: string[]) => ({ ...row(code, empty), gdp: { ...cell(1, latest), unit: { ...unit('Real GDP'), transformation: 'yoy' } },
      history: { gdp: hist.map((p, i) => ({ period: p, value: i + 0.5 })) } });
    const de = q('DE', '2026-Q3', ['2026-Q1', '2026-Q2', '2026-Q3']);
    const au = q('AU', '2026-Q2', ['2026-Q1', '2026-Q2']);
    const c = commonPeriod([de, au], 'gdp');
    expect(c).toMatchObject({ status: 'found', period: '2026-Q2', latestDiffer: true });
    expect(display(de, 'gdp', 'common', c)).toEqual({ value: 1.5, period: '2026-Q2', reason: null });
    expect(commonStatusText(c)).toContain('latest observations differ');
  });

  it('separates "searched and none shared" from "history insufficient"', () => {
    const q = (code: string, latest: string, hist: string[]) => ({ ...row(code, empty), gdp: cell(1, latest), history: { gdp: hist.map((p) => ({ period: p, value: 1 })) } });
    const none = commonPeriod([q('DE', '2026-Q3', ['2026-Q2', '2026-Q3']), q('JP', '2025-Q4', ['2025-Q3', '2025-Q4'])], 'gdp');
    expect(none.status).toBe('none_in_history');
    expect(commonStatusText(none)).toContain('history was searched');
    const thin = commonPeriod([q('DE', '2026-Q3', ['2026-Q2', '2026-Q3']), q('AU', '2026-Q1', [])], 'gdp');
    expect(thin).toMatchObject({ status: 'insufficient_history', withoutHistory: ['AU'], latestDiffer: true });
    expect(commonStatusText(thin)).toContain('refer to different periods');
    const t = exportTable([q('DE', '2026-Q3', ['2026-Q3']), q('AU', '2026-Q2', [])], ['gdp'], 'common');
    expect(t.rows[0][t.columns.indexOf('common_period_status')]).toContain('insufficient_history');
  });

  it('flags core inflation compared across different definitions and exports the core column', () => {
    const withCore = (r: Row, c: Cell): Row => ({ ...r, core_cpi: c });
    const rows = [withCore(de, cell(2.3, '2026-11', 'HICP excl. energy, food, alcohol & tobacco')),
                  withCore(us, cell(2.57, '2026-10', 'CPI-U less food and energy'))];
    expect(definitionNotes(rows, 'core_cpi')).toEqual(['HICP excl. energy, food, alcohol & tobacco: DE', 'CPI-U less food and energy: US']);
    const t = exportTable(rows, ['core_cpi'], 'latest');
    expect(t.rows.map((r) => [r[1], r[3], r[4]])).toEqual([['DE', 'core_cpi', 2.3], ['US', 'core_cpi', 2.57]]);
  });
});
