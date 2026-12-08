import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { LeanOptimizer } from './LeanOptimizer';

const request = vi.hoisted(() => vi.fn());
vi.mock('./shared.lib', async original => ({...await original<typeof import('./shared.lib')>(), api: request}));

it('submits the selected objective and percentage limit and displays a rejected grid', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.useFakeTimers();
  const host = document.createElement('div');
  const root = createRoot(host);
  request.mockResolvedValueOnce({parameters:[{name:'window', default:'10'}]})
    .mockResolvedValueOnce({id:'test', state:'done', result:{best:null, ranked:[], rows:[], note:'No eligible combination'}});
  try {
    await act(async()=>root.render(<LeanOptimizer strictResolution disabled={false} code={'self.get_parameter("window", 10)'} />));
    await act(async()=>vi.advanceTimersByTimeAsync(650));
    const select=host.querySelector('select')!;
    const input=host.querySelector<HTMLInputElement>('input[type="number"]')!;
    await act(async()=>{
      select.value='vol'; select.dispatchEvent(new Event('change',{bubbles:true}));
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,'10');
      input.dispatchEvent(new Event('input',{bubbles:true}));
    });
    await act(async()=>host.querySelector('button')!.click());
    expect(request.mock.calls[1][1].json).toMatchObject({objective:'vol',max_loss:.1,strict_resolution:true});
    expect(host.textContent).toContain('No eligible combination');
  } finally { act(()=>root.unmount());vi.useRealTimers();vi.unstubAllGlobals(); }
});

it('recovers from discovery failure and ignores an older strategy response', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.useFakeTimers();
  const host = document.createElement('div');
  const root = createRoot(host);
  let finishOld!: (value: unknown) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve; }))
    .mockRejectedValueOnce(new Error('Service unavailable'))
    .mockResolvedValueOnce({ parameters: [{ name: 'offset', default: '-4' }] });
  try {
    await act(async () => root.render(<LeanOptimizer code={'get_parameter("old")'} />));
    await act(async () => vi.advanceTimersByTimeAsync(600));
    await act(async () => root.render(<LeanOptimizer code={'get_parameter("offset")'} />));
    await act(async () => vi.advanceTimersByTimeAsync(600));
    expect(host.querySelector('[role="alert"]')?.textContent).toContain('Service unavailable');
    await act(async () => host.querySelector('button')!.click());
    await act(async () => vi.advanceTimersByTimeAsync(600));
    await act(async () => finishOld({ parameters: [{ name: 'old', default: '10' }] }));
    expect(host.querySelector('input')?.value).toBe('-2, -4, -6');
    expect(host.textContent).not.toContain('old (default');
  } finally {
    act(() => root.unmount());
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});
