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
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    if (String(u).includes('/notebooks')) return new Response(JSON.stringify({notebooks: []}), {status: 200});
    calls.push(JSON.parse(String(o?.body))); return new Response(JSON.stringify(result), {status: 200});
  }));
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

it('saves the notebook to the server, then updates it in place, and opens a saved one', async () => {
  const store: Record<number, {id: number; name: string; cells: string[]; n_cells: number; updated_at: string}> = {};
  const reqs: [string, string][] = [];
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    const m = o?.method ?? 'GET'; reqs.push([m, String(u)]);
    const id = Number(String(u).split('/').pop());
    if (m === 'GET' && String(u).endsWith('/notebooks')) return new Response(JSON.stringify({notebooks: Object.values(store)}), {status: 200});
    if (m === 'GET') return new Response(JSON.stringify(store[id]), {status: 200});
    const b = JSON.parse(String(o?.body)) as {name: string; cells: string[]};
    const nid = m === 'PUT' ? id : 7;
    store[nid] = {id: nid, name: b.name || 'Untitled notebook', cells: b.cells, n_cells: b.cells.length, updated_at: '2026-12-03T10:00:00+00:00'};
    return new Response(JSON.stringify(store[nid]), {status: 200});
  }));
  const root = createRoot(host);
  await act(async () => { root.render(<Notebook />); });
  const btn = (t: string) => [...host.querySelectorAll('button')].find((b) => b.textContent === t)!;
  await act(async () => { btn('Save to server').click(); });
  expect(reqs).toContainEqual(['POST', '/api/v1/quant/notebooks']);
  expect(host.textContent).toContain('Saved on the server');
  await act(async () => { btn('Save').click(); });
  expect(reqs).toContainEqual(['PUT', '/api/v1/quant/notebooks/7']);
  store[7].cells = ['print("from another browser")'];
  const sel = host.querySelector('select[aria-label="Open a saved notebook"]') as HTMLSelectElement;
  await act(async () => { sel.value = '7'; sel.dispatchEvent(new Event('change', {bubbles: true})); });
  expect((host.querySelector('textarea[aria-label="Cell 1"]') as HTMLTextAreaElement).value).toBe('print("from another browser")');
  expect(host.querySelectorAll('textarea').length).toBe(1);
  act(() => root.unmount());
});

it('imports a Jupyter notebook file as a new unsaved draft', async () => {
  const root = createRoot(host);
  await act(async () => { root.render(<Notebook />); });
  const input = host.querySelector('input[aria-label="Import a Jupyter notebook"]') as HTMLInputElement;
  const file = new File([JSON.stringify({nbformat: 4, metadata: {}, cells: [{cell_type: 'code', source: ['%matplotlib inline\n', 'qb = QuantBook()']}]})], 'qc research.ipynb');
  Object.defineProperty(input, 'files', {value: [file]});
  await act(async () => { input.dispatchEvent(new Event('change', {bubbles: true})); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(host.querySelectorAll('textarea').length).toBe(1);
  expect((host.querySelector('textarea') as HTMLTextAreaElement).value).toBe('# %matplotlib inline\nqb = QuantBook()');
  expect((host.querySelector('input[aria-label="Notebook name"]') as HTMLInputElement).value).toBe('qc research');
  expect(host.textContent).toContain('Imported 1 cells from qc research.ipynb (1 IPython magic or shell line commented out)');
  expect(host.textContent).toContain('Draft in this browser only');
  act(() => root.unmount());
});

it('exports the open notebook as a .ipynb file named after it', async () => {
  const blobs: Blob[] = [];
  const names: string[] = [];
  vi.stubGlobal('URL', Object.assign(URL, {createObjectURL: (b: Blob) => { blobs.push(b); return 'blob:x'; }, revokeObjectURL: () => undefined}));
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { names.push(this.download); });
  const root = createRoot(host);
  await act(async () => { root.render(<Notebook />); });
  const name = host.querySelector('input[aria-label="Notebook name"]') as HTMLInputElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(name, 'Rates / study');
    name.dispatchEvent(new Event('input', {bubbles: true}));
  });
  await act(async () => { [...host.querySelectorAll('button')].find((b) => b.textContent === 'Export .ipynb')!.click(); });
  expect(names).toEqual(['Rates  study.ipynb']);
  const nb = JSON.parse(await new Promise<string>((ok) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.readAsText(blobs[0]); }));
  expect(nb.metadata.title).toBe('Rates / study');
  expect(nb.cells.length).toBe(3);                                       // the example's three cells
  click.mockRestore();
  act(() => root.unmount());
});
