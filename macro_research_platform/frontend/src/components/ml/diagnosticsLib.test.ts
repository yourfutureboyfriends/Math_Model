import { describe, expect, it } from 'vitest';
import { alwaysOn, edgeText, episodeText, mcsVerdict, usefulText, valueChartModels, weakness } from './diagnosticsLib';

const murphy = (reliability: number, resolution: number) => ({ brier: 0.1, reliability, resolution, uncertainty: 0.2, within_bin: 0, curve: [] });
const fl = (better: number, worse: number, first: string | null = null, last: string | null = null) => ({
  window: 60, critical: 2.8, max: 3, min: -1, latest: 1, significantly_better_windows: better, significantly_worse_windows: worse,
  first_better_end: first, last_better_end: last, series: [] });

describe('forecast diagnostics helpers', () => {
  it('reads the confidence set', () => {
    expect(mcsVerdict(['a', 'b', 'c'], 3)).toBe('indistinguishable');
    expect(mcsVerdict(['a'], 8)).toBe('decisive');
    expect(mcsVerdict(['a', 'b', 'c', 'd', 'e'], 8)).toBe('narrowed');
    expect(mcsVerdict(['a'], 1)).toBe('indistinguishable');
  });

  it('names the main weakness from the Murphy decomposition', () => {
    expect(weakness(murphy(0.03, 0.04))).toBe('calibration');
    expect(weakness(murphy(0.001, 0.04))).toBe('balanced');
    expect(weakness(murphy(0.01, 0.04))).toBe('discrimination');
    expect(weakness(murphy(0.01, 0))).toBe('discrimination');
  });

  it('describes the fluctuation test', () => {
    expect(edgeText(null)).toBe('—');
    expect(edgeText(fl(0, 0))).toBe('no significant window');
    expect(edgeText(fl(5, 0, '2001-01', '2003-06'))).toBe('better 2001-01–2003-06');
    expect(edgeText(fl(1, 2, '2009-12', '2009-12'))).toBe('better to 2009-12; worse in 2 windows');
  });

  it('describes who the forecast helps and picks chart models', () => {
    expect(usefulText(undefined)).toBe('no cost/loss ratio');
    expect(usefulText({ curve: [], peak: 0.4, peak_alpha: 0.2, useful_from: 0.06, useful_to: 0.5, useful_share: 0.5 })).toBe('cost/loss 6–50%');
    expect(valueChartModels(['top5', 'champion', 'average', 'forest', 'network'], 'champion')).toEqual(['champion', 'top5', 'average', 'forest']);
    expect(valueChartModels(['a'], 'champion')).toEqual(['a']);
  });

  it('describes episode catches with the false-positive rate', () => {
    const e = { threshold: 0.16, episodes: 4, caught: 4, median_delay: 0, false_alarm_runs: 11, hit_rate: 0.9, precision: 0.5, false_positive_rate: 0.29, runs: [] };
    expect(episodeText(e)).toBe('4/4 · flags 29% of quiet months');
    expect(alwaysOn(e)).toBe(false);
    expect(alwaysOn({ ...e, false_positive_rate: 0.978 })).toBe(true);
    expect(episodeText(undefined)).toBe('—');
  });
});
