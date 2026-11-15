// Chart indicators with explicit warm-up, missing-value and session rules. Output arrays align with the input bars;
// `null` means "not defined yet" (warm-up) or "not computable" (missing input) — never a guessed value.
//
//   EMA(n)      α = 2/(n+1); seeded with the simple mean of the first n values (defined from index n−1).
//   RSI(n)      Wilder: first averages = mean gain / loss over the first n changes (defined from index n), then
//               avg = (prev·(n−1) + x)/n. avgLoss = 0 → 100; avgGain = avgLoss = 0 → 50.
//   MACD(f,s,g) EMA(f) − EMA(s) (defined from index s−1); signal = EMA(g) of MACD seeded over its first g values;
//               histogram = MACD − signal.
//   ATR(n)      Wilder: true range needs the previous close, so TR starts at index 1; first ATR = mean of TR[1..n]
//               (defined from index n), then Wilder smoothing.
//   VWAP        session VWAP of typical price (h+l+c)/3 weighted by volume, reset at each exchange-local session
//               date. Only for INTRADAY bars with volume: daily/weekly bars return unavailable, never a pseudo-VWAP.
// A non-finite input value makes that output null and leaves the running state unchanged.

export interface OHLCV { t: string; o: number; h: number; l: number; c: number; v: number }
type Series = (number | null)[];

const ok = (x: unknown): x is number => typeof x === 'number' && Number.isFinite(x);

export function ema(values: Series, n: number): Series {
  const out: Series = new Array(values.length).fill(null);
  if (n < 1) return out;
  const a = 2 / (n + 1);
  let prev: number | null = null;
  const seed: number[] = [];
  for (let i = 0; i < values.length; i++) {
    const x = values[i];
    if (!ok(x)) continue;
    if (prev == null) {
      seed.push(x);
      if (seed.length === n) { prev = seed.reduce((s, v) => s + v, 0) / n; out[i] = prev; }
      continue;
    }
    prev = a * x + (1 - a) * prev;
    out[i] = prev;
  }
  return out;
}

export function rsi(closes: Series, n = 14): Series {
  const out: Series = new Array(closes.length).fill(null);
  let g = 0, l = 0, count = 0, ready = false, last: number | null = null;
  for (let i = 0; i < closes.length; i++) {
    const c = closes[i];
    if (!ok(c)) continue;
    if (last == null) { last = c; continue; }
    const d = c - last;
    last = c;
    const up = Math.max(d, 0), dn = Math.max(-d, 0);
    if (!ready) {
      g += up; l += dn; count++;
      if (count === n) { g /= n; l /= n; ready = true; out[i] = value(g, l); }
      continue;
    }
    g = (g * (n - 1) + up) / n;
    l = (l * (n - 1) + dn) / n;
    out[i] = value(g, l);
  }
  return out;
  function value(ag: number, al: number) { return al === 0 ? (ag === 0 ? 50 : 100) : 100 - 100 / (1 + ag / al); }
}

export function macd(closes: Series, fast = 12, slow = 26, signal = 9): { macd: Series; signal: Series; hist: Series } {
  const f = ema(closes, fast), s = ema(closes, slow);
  const m: Series = closes.map((_, i) => (f[i] != null && s[i] != null ? (f[i] as number) - (s[i] as number) : null));
  const sig = ema(m, signal);
  const hist: Series = m.map((x, i) => (x != null && sig[i] != null ? x - (sig[i] as number) : null));
  return { macd: m, signal: sig, hist };
}

export function atr(bars: OHLCV[], n = 14): Series {
  const out: Series = new Array(bars.length).fill(null);
  let prevClose: number | null = null, sum = 0, count = 0, val: number | null = null;
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i];
    if (!ok(b.h) || !ok(b.l) || !ok(b.c)) continue;
    if (prevClose == null) { prevClose = b.c; continue; }
    const tr = Math.max(b.h - b.l, Math.abs(b.h - prevClose), Math.abs(b.l - prevClose));
    prevClose = b.c;
    if (val == null) {
      sum += tr; count++;
      if (count === n) { val = sum / n; out[i] = val; }
      continue;
    }
    val = (val * (n - 1) + tr) / n;
    out[i] = val;
  }
  return out;
}

/** Exchange-local session date of a bar timestamp (YYYY-MM-DD). */
export function sessionKey(t: string, timeZone?: string | null): string {
  if (t.length === 10) return t;
  const d = new Date(t);
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: timeZone || 'UTC', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d);
  } catch {
    return d.toISOString().slice(0, 10);
  }
}

export function sessionVwap(bars: OHLCV[], intraday: boolean, timeZone?: string | null):
  { values: Series; available: boolean; reason?: string } {
  if (!intraday) return { values: bars.map(() => null), available: false, reason: 'daily or longer bars: a session VWAP needs intraday bars' };
  if (!bars.some((b) => ok(b.v) && b.v > 0)) return { values: bars.map(() => null), available: false, reason: 'no volume in these bars' };
  const out: Series = new Array(bars.length).fill(null);
  let key = '', pv = 0, vol = 0;
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i];
    const k = sessionKey(b.t, timeZone);
    if (k !== key) { key = k; pv = 0; vol = 0; }
    if (!ok(b.h) || !ok(b.l) || !ok(b.c) || !ok(b.v)) continue;
    pv += ((b.h + b.l + b.c) / 3) * b.v;
    vol += b.v;
    out[i] = vol > 0 ? pv / vol : null;
  }
  return { values: out, available: true };
}
