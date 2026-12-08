import { describe, expect, it } from 'vitest';
import { type GlobalVolResponse, gvRows, riskLevel } from './globalVolLib';

const f = (p: number, b = 0.3) => ({ probability: p, challenger: p, base_rate: b });

describe('global volatility helpers', () => {
  it('grades the probability against the market base rate', () => {
    expect(riskLevel(f(0.8, 0.2))).toBe('elevated');
    expect(riskLevel(f(0.45))).toBe('above normal');
    expect(riskLevel(f(0.3))).toBe('normal');
    expect(riskLevel(f(0.1))).toBe('calm');
    expect(riskLevel(null)).toBe('—');
  });

  it('prefers the issued forecast and falls back to the preview', () => {
    const d = {
      markets: { US: { symbol: '^GSPC', index: 'S&P 500' }, Japan: { symbol: '^N225', index: 'Nikkei 225' } },
      latest_issue: { identity: 'v/2027-01', recorded_at: '', month: '2027-01', forecasts: { US: f(0.6) }, abstained: ['Japan'] },
      preview: { month: '2027-01', forecasts: { US: f(0.5), Japan: f(0.4) }, note: '' },
      backtest: null, prospective: {},
    } as unknown as GlobalVolResponse;
    const rows = gvRows(d);
    expect(rows[0]).toMatchObject({ market: 'US', issued: true, current: { probability: 0.6 } });
    expect(rows[1]).toMatchObject({ market: 'Japan', issued: false, current: { probability: 0.4 } });
  });
});
