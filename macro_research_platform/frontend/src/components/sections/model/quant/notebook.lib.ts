/** The research notebook's starting example (QuantConnect QuantBook style). */
export const EXAMPLE = [
  'qb = QuantBook()\nspy = qb.add_equity("SPY").symbol\ntlt = qb.add_equity("TLT").symbol\nprint("SPY last close:", qb.securities["SPY"].price)',
  'h = qb.history([spy, tlt], 252)          # one year of daily bars: rows (symbol, time)\nclose = h["close"].unstack(level=0)\nclose.pct_change().add(1).prod().sub(1)',
  'r = close.pct_change().dropna()\nqb.chart("SPY–TLT 63-day correlation", r["SPY"].rolling(63).corr(r["TLT"]))\nr.describe()',
];
