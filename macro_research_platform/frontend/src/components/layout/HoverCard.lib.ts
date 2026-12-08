export const TICKER = /^(?=.*[A-Z])[A-Z0-9^][A-Z0-9.\-=^]{0,11}$/;
export const STOP = new Set(('BUY SELL LONG SHORT HOLD OK NA N/A HIGH LOW MED MEDIUM WARN BLOCK PASS FAIL CASH ETF UTC LIVE AUTO ' +
  'YES NO ON OFF NEW OPEN CLOSED PRE POST ALL TOTAL NAV PNL VAR CVAR ES PM QUANT RISK ADMIN GO MOVE NEWS ECO MIN MAX ' +
  'AVG YTD MTD QTD YOY MOM DES CN GP HP TAPE ALERTS LINK POLL DATA DLYD WORLD REGIME UP DOWN FLAT STALE DONE IDEA ' +
  'US EA ROW EU UK EM DM APAC EMEA AMER G7 G10 ' +
  'DE JP CA AU GB FR IT ES CN IN BR MX KR CH SE NL HK SG TW ZA SA ' + // country codes (DE is also Deere)
  'GC CL NQ TY HY IG FX ' + // futures roots and labels (CL is also Colgate)
  'USD EUR GBP JPY CHF CNY HKD AUD CAD NZD SEK NOK DKK INR KRW BRL MXN ZAR SGD TWD').split(' '));
/** The ticker an element stands for, or null. */

export function symbolOf(el: Element | null): string | null {
  if (!el) return null;
  const tagged = el.closest('[data-symbol]');
  if (tagged) return (tagged.getAttribute('data-symbol') || '').toUpperCase() || null;
  const leaf = el as HTMLElement;
  if (leaf.childElementCount > 0 || !leaf.closest('.terminal-section, .mkt-root')) return null;
  if (!leaf.closest('td, .font-mono') && !leaf.classList.contains('font-mono')) return null;
  const t = (leaf.textContent || '').trim();
  if (t.length < 2 || t.length > 12 || !TICKER.test(t) || STOP.has(t)) return null;
  if (/^\d+[DWMQY]$/.test(t)) return null; // chart periods: 1M, 3Y …
  if (/^\d[\d,]*(\.\d+)?[KMBT]$/.test(t)) return null; // abbreviated numbers: 19.6K, 2.3B (not 7203.T)
  if (/^[A-Z]+$/.test(t) && t.length > 5) return null; // plain words (REFLATION, BULLISH); real tickers are ≤ 5 letters
  return t;
}
