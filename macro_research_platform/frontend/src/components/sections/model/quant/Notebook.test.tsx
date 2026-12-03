import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {Notebook} from './Notebook';

vi.mock('@/context/AuthContext.lib', () => ({useAuth: () => ({user: {username: 'ana', role: 'quant'}})}));

const result = {data: {tickers: ['SPY'], resolution: 'daily', from: '2010-01-04', to: '2026-12-02', where: 'the process sandbox'},
  cells: [
    {stdout: 'SPY last close: 738.86\n', value: null, charts: [], images: ['iVBORw0KGgo='], error: null},
    {stdout: '', value: {kind: 'table', shape: [2, 1], columns: ['close'], index: ['SPY', 'TLT'], rows: [[0.0958], [-0.0626]]}, charts: [], error: null},
    {stdout: '', value: null, charts: [{name: 'corr', series: {corr: [['2026-01-02', 0.1], ['2026-01-05', -0.2], ['2026-01-06', 0.3]]}}], error: 'NameError: x (cell 3, line 1)'},
  ]};
let host: HTMLDivElement;
const calls: unknown[] = [];
beforeEach(() => {
  localStorage.clear(); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (_u: string, o?: RequestInit) => { calls.push(JSON.parse(String(o?.body))); return new Response(JSON.stringify(result), {status: 200}); }));
  host = document.createElement('div'); document.body.appendChild(host);
});
afterEach(() => { host.remove(); vi.unstubAllGlobals(); });

it('runs the cells up to the chosen one and shows output, tables, charts and errors', async () => {
  const root = createRoot(host);
  await act(async () => { root.render(<Notebook />); });
  const runAll = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Run all')!;
  await act(async () => { runAll.click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const body = calls[0] as {cells: string[]; upto: number};
  expect(body.upto).toBe(body.cells.length - 1);
  const t = host.textContent ?? '';
  expect(t).toContain('SPY last close: 738.86');
  expect(t).toContain('0.0958');
  expect(t).toContain('NameError: x (cell 3, line 1)');
  expect(t).toContain('ran in the process sandbox');
  expect(host.querySelector('svg[aria-label="corr"] polyline')).not.toBeNull();
  expect(host.querySelector('img[alt="Figure 1 of cell 1"]')?.getAttribute('src')).toBe('data:image/png;base64,iVBORw0KGgo=');
  expect(JSON.parse(localStorage.getItem('quant_notebook_v1:ana') ?? '[]').length).toBe(3);   // kept per user
  act(() => root.unmount());
});
