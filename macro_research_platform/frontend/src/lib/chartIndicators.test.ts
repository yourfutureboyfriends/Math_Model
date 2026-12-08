// Indicator arithmetic against hand-computed fixtures (worked independently of the implementation, in the comments).
import { describe, expect, it } from 'vitest';
import { type OHLCV, atr, ema, macd, rsi, sessionKey, sessionVwap } from './chartIndicators';

describe('ema', () => {
  it('seeds with the SMA and then smooths', () => {
    // n=3, α=0.5: seed mean(1,2,3)=2 at i=2; i=3: .5·4+.5·2=3; i=4: .5·5+.5·3=4
    expect(ema([1, 2, 3, 4, 5], 3)).toEqual([null, null, 2, 3, 4]);
  });
  it('skips missing values without breaking the state', () => {
    expect(ema([1, null, 2, 3, 4], 3)).toEqual([null, null, null, 2, 3]);
  });
});

describe('rsi (Wilder)', () => {
  it('matches the worked example', () => {
    // n=2, changes +1,−1,+1,+1. i=2: G=.5 L=.5 → 50; i=3: G=(.5+1)/2=.75, L=.25 → RS 3 → 75; i=4: G=.875 L=.125 → 87.5
    expect(rsi([1, 2, 1, 2, 3], 2)).toEqual([null, null, 50, 75, 87.5]);
  });
  it('is 100 with no losses and 50 when flat', () => {
    expect(rsi([1, 2, 3], 2)[2]).toBe(100);
    expect(rsi([5, 5, 5], 2)[2]).toBe(50);
  });
});

describe('macd', () => {
  it('is defined only after the slow EMA and the signal warm up', () => {
    const c = Array.from({ length: 40 }, (_, i) => 100 + i);
    const m = macd(c, 12, 26, 9);
    expect(m.macd[24]).toBeNull();
    expect(m.macd[25]).not.toBeNull();
    expect(m.signal[32]).toBeNull();
    expect(m.signal[33]).not.toBeNull();
    // a straight line: EMA lag = (n−1)/2 bars → MACD = (26−1)/2 − (12−1)/2 = 7 at steady state; histogram → 0
    expect(m.macd[39]).toBeCloseTo(7, 6);
    expect(m.hist[39]).toBeCloseTo(0, 6);
  });
});

describe('atr (Wilder)', () => {
  it('uses true range from the previous close', () => {
    const b: OHLCV[] = [
      { t: '1', o: 1, h: 2, l: 1, c: 1.5, v: 0 }, { t: '2', o: 2, h: 3, l: 2, c: 2.5, v: 0 },
      { t: '3', o: 3, h: 4, l: 2, c: 3, v: 0 }, { t: '4', o: 3, h: 3, l: 1, c: 2, v: 0 }];
    // TR1 = max(1, |3−1.5|, |2−1.5|) = 1.5; TR2 = max(2, 1.5, .5) = 2; TR3 = max(2, 0, 2) = 2
    // ATR(2): i=2 → (1.5+2)/2 = 1.75; i=3 → (1.75·1 + 2)/2 = 1.875
    expect(atr(b, 2)).toEqual([null, null, 1.75, 1.875]);
  });
});

describe('session VWAP', () => {
  const bar = (t: string, h: number, l: number, c: number, v: number): OHLCV => ({ t, o: c, h, l, c, v });
  it('resets at each exchange-local session and weights typical price by volume', () => {
    const b = [bar('2026-11-13T14:30:00Z', 11, 9, 10, 100), bar('2026-11-13T15:30:00Z', 13, 11, 12, 300),
      bar('2026-11-14T14:30:00Z', 21, 19, 20, 50)];
    const r = sessionVwap(b, true, 'America/New_York');
    // session 1: (10·100 + 12·300)/400 = 11.5; session 2 restarts: 20
    expect(r.available).toBe(true);
    expect(r.values).toEqual([10, 11.5, 20]);
  });
  it('refuses daily bars and volume-less bars instead of inventing a VWAP', () => {
    expect(sessionVwap([bar('2026-11-13', 2, 1, 1.5, 10)], false).available).toBe(false);
    expect(sessionVwap([bar('2026-11-13T14:30:00Z', 2, 1, 1.5, 0)], true).available).toBe(false);
  });
  it('keys sessions in the exchange timezone, not UTC', () => {
    // 03:00 UTC on the 14th is still the 13th in New York
    expect(sessionKey('2026-11-14T03:00:00Z', 'America/New_York')).toBe('2026-11-13');
    expect(sessionKey('2026-11-14T03:00:00Z', 'Asia/Tokyo')).toBe('2026-11-14');
  });
});

describe('no look-ahead', () => {
  it('every indicator value depends only on bars up to its own index (prefix invariance)', () => {
    const bars: OHLCV[] = Array.from({ length: 80 }, (_, i) => {
      const c = 100 + 10 * Math.sin(i / 5) + i * 0.1;
      return { t: `2026-11-1${i < 40 ? 3 : 4}T${String(14 + (i % 6)).padStart(2, '0')}:${String((i * 7) % 60).padStart(2, '0')}:00Z`, o: c - 0.5, h: c + 1, l: c - 1, c, v: 1000 + i };
    });
    const closes = bars.map((b) => b.c);
    const full = { ema: ema(closes, 10), rsi: rsi(closes, 14), macd: macd(closes).macd, sig: macd(closes).signal, atr: atr(bars, 14),
      vwap: sessionVwap(bars, true, 'America/New_York').values };
    for (const cut of [20, 39, 40, 60]) {
      const pb = bars.slice(0, cut), pc = closes.slice(0, cut);
      const part = { ema: ema(pc, 10), rsi: rsi(pc, 14), macd: macd(pc).macd, sig: macd(pc).signal, atr: atr(pb, 14),
        vwap: sessionVwap(pb, true, 'America/New_York').values };
      for (const k of Object.keys(full) as (keyof typeof full)[]) expect(part[k]).toEqual(full[k].slice(0, cut));
    }
  });
});
