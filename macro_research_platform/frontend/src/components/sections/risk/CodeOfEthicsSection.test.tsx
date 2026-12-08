import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

// the signed-in role: the compliance overview is requested only for risk/admin (§110)
const auth = vi.hoisted(() => ({ role: 'pm' }));
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'ana', role: auth.role } }) }));
import { CodeOfEthicsSection } from './CodeOfEthicsSection';
import { ExpertCallsSection } from './ExpertCallsSection';
import { parseHoldings, parseTransactions, txLine } from './Ethics.lib';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let replies: Record<string, [number, unknown]> = {};
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    const key = Object.keys(replies).sort((a, b) => b.length - a.length).find((k) => u.startsWith(k));
    const [status, body] = key ? replies[key] : [200, {}];
    return new Response(JSON.stringify(body), { status });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

it('reads holdings and transaction lines', () => {
  expect(parseHoldings('msft 100 Broker 1234\n\nAAPL 5')).toEqual([{ symbol: 'MSFT', quantity: 100, account: 'Broker 1234' },
    { symbol: 'AAPL', quantity: 5, account: '' }]);
  const tx = parseTransactions('2026-08-04 BUY msft 5 400 #12\n2026-09-01 sell TSLA 2');
  expect(tx).toEqual([{ date: '2026-08-04', side: 'BUY', symbol: 'MSFT', quantity: 5, price: 400, preclearance_id: 12 },
    { date: '2026-09-01', side: 'SELL', symbol: 'TSLA', quantity: 2, price: null, preclearance_id: null }]);
  expect(txLine(tx[0])).toBe('2026-08-04 BUY MSFT 5 400 #12');
  expect(() => parseTransactions('yesterday bought some')).toThrow("Couldn't read");
});

it('files a quarterly report started from pre-cleared trades', async () => {
  replies = {
    '/api/v1/compliance/ethics/mine': [200, { attestation: 'I have read…', reports: [], obligations: [
      { kind: 'quarterly_transactions', period: '2026-Q3', due: '2026-10-30', label: 'Quarterly transactions report', state: 'overdue', report_id: null, flags: [] }] }],
    '/api/v1/compliance/ethics/overview': [403, { detail: 'no' }],
    '/api/v1/compliance/ethics/prefill': [200, { transactions: [{ date: '2026-08-04', side: 'BUY', symbol: 'MSFT', quantity: 5, price: 400, preclearance_id: 12 }] }],
    '/api/v1/compliance/ethics': [200, { id: 1, label: 'Quarterly transactions report', flags: [] }],
  };
  await act(async () => root.render(<CodeOfEthicsSection />));
  await flush();
  expect(host.textContent).toContain('overdue');
  expect(host.textContent).not.toContain('To review');
  await act(async () => { btn('File').click(); });
  await flush();
  expect((host.querySelector('textarea[aria-label="Transactions"]') as HTMLTextAreaElement).value).toBe('2026-08-04 BUY MSFT 5 400 #12');
  await act(async () => { btn('File report').click(); });
  await flush();
  const post = calls.find(([u, m]) => u === '/api/v1/compliance/ethics' && m === 'POST')?.[2] as { kind: string; period: string; body: { transactions: unknown[] } };
  expect(post.kind).toBe('quarterly_transactions');
  expect(post.period).toBe('2026-Q3');
  expect(post.body.transactions).toHaveLength(1);
  expect(host.textContent).toContain('Quarterly transactions report filed.');
});

it('logs an expert call; a possible MNPI answer says the names are restricted', async () => {
  replies = {
    '/api/v1/compliance/expert-calls': [200, { calls: [], compliance: false, reminder: 'Before the call I reminded the expert…' }],
  };
  await act(async () => root.render(<ExpertCallsSection />));
  await flush();
  expect(btn('Log the call').disabled).toBe(true);
  const set = (sel: string, v: string) => {
    const el = host.querySelector(sel) as HTMLInputElement | HTMLTextAreaElement;
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value')?.set?.call(el, v);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  set('input[aria-label="Expert role"]', 'Former VP supply chain');
  set('input[aria-label="Companies discussed"]', 'acme, beta');
  set('textarea[aria-label="Notes"]', 'Lead times and capacity across the industry.');
  await act(async () => { (host.querySelector('input[type="checkbox"]') as HTMLInputElement).click(); });
  await act(async () => { (Array.from(host.querySelectorAll('input[name="mnpi"]'))[1] as HTMLInputElement).click(); });   // unsure
  expect(host.textContent).toContain('Every company named above goes on the restricted list now');
  replies['/api/v1/compliance/expert-calls'] = [200, { id: 7, restricted: ['ACME', 'BETA'], calls: [], compliance: false, reminder: '' }];
  await act(async () => { btn('Log the call').click(); });
  await flush();
  const post = calls.find(([u, m]) => u === '/api/v1/compliance/expert-calls' && m === 'POST')?.[2] as { symbols: string[]; mnpi: string; reminder_given: boolean };
  expect(post.symbols).toEqual(['ACME', 'BETA']);
  expect(post.mnpi).toBe('unsure');
  expect(post.reminder_given).toBe(true);
  expect(host.textContent).toContain('ACME, BETA are now restricted');
});
