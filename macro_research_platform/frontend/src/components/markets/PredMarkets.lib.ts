// ── Related odds: a compact panel for other screens ─────────────────────────
export const SYMBOL_TERMS: Record<string, string[]> = {
  'CL=F': ['oil', 'crude', 'wti', 'opec'], 'BZ=F': ['oil', 'brent', 'crude', 'opec'], 'GC=F': ['gold'], 'SI=F': ['silver'], 'HG=F': ['copper'],
  'NG=F': ['natural gas'], '^GSPC': ['s&p 500', 's&p', 'recession'], '^SPX': ['s&p 500', 's&p'], 'SPY': ['s&p 500', 's&p'], '^NDX': ['nasdaq', 'nasdaq-100'],
  'QQQ': ['nasdaq', 'nasdaq-100'], '^IXIC': ['nasdaq'], '^DJI': ['dow'], '^VIX': ['vix', 'recession'], '^N225': ['nikkei', 'boj', 'yen'],
  '^TNX': ['10-year', 'treasury', 'fed', 'rate cut'], '^TYX': ['30-year', 'treasury'], 'TLT': ['treasury', 'fed', 'rate cut'],
  'DX-Y.NYB': ['dollar', 'fed'], 'EURUSD=X': ['euro', 'ecb'], 'USDJPY=X': ['yen', 'boj'], 'JPY=X': ['yen', 'boj'], 'GBPUSD=X': ['pound', 'boe', 'bank of england'],
  'USDCNY=X': ['yuan', 'china', 'tariff'], 'BTC-USD': ['bitcoin', 'btc'], 'ETH-USD': ['ethereum', 'eth'], 'SOL-USD': ['solana'], 'XRP-USD': ['xrp'], 'DOGE-USD': ['dogecoin'],
};
export const STOP_NAME = /\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|sa|ag|nv|se|asa|ab|oyj|spa|the|class [a-c]|common stock|ordinary shares|adr)\b\.?/gi;
/** Search terms for a security: its short company name and ticker, or the macro theme behind it. */

export function predTerms(symbol: string, name?: string | null, type?: string | null): string[] {
  const s = symbol.toUpperCase();
  if (SYMBOL_TERMS[s]) return SYMBOL_TERMS[s];
  if (type && type !== 'Stock') return [];
  const nm = (name ?? '').replace(STOP_NAME, ' ').replace(/[,.]/g, ' ').replace(/\s+/g, ' ').trim();
  const words = nm.split(' ');
  const short = words.slice(0, words[0]?.length <= 3 ? 2 : 1).join(' ');
  const tick = s.split('.')[0];
  return [...new Set([short, nm.length <= 25 ? nm : '', /^[A-Z]{3,5}$/.test(tick) ? tick : ''].filter((x) => x && x.length >= 3))];
}
