import React from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { UkPilot } from './UkPilot';

// Opt-in against an isolated API and empty fund database.
it.skipIf(!process.env.UK_PILOT_TEST_API)('keeps the pre-release view and reconciles a hold through weekly review', async () => {
  const origin = process.env.UK_PILOT_TEST_API!;
  const realFetch = globalThis.fetch;
  vi.stubGlobal('fetch', (path: string, init: RequestInit) => realFetch(origin + path, init));
  const host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  const input = (name: string, value: string) => {
    const el = host.querySelector<HTMLInputElement>(`[name="${name}"]`)!;
    el.value = value;
  };
  const entry = async (kind: string) => {
    const el = [...host.querySelectorAll('label')].find(l => l.textContent?.startsWith('Entry'))!.querySelector('select')!;
    el.value = kind;
    el.dispatchEvent(new Event('change', {bubbles:true}));
    await new Promise(r => setTimeout(r, 10));
  };
  const save = async (count: number) => {
    host.querySelector('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));
    await vi.waitFor(()=>expect(host.querySelectorAll('details').length,host.textContent ?? '').toBe(count), {timeout: 5000});
  };
  const local = (ms: number) => new Date(ms-new Date().getTimezoneOffset()*60000).toISOString().slice(0,-1);
  try {
    root.render(<UkPilot theses={[]} />);
    await vi.waitFor(()=>expect(host.querySelector('form')).toBeTruthy());
    const release = Date.now()+1800;
    input('release',local(release)); input('forecast','3.2'); input('baseline','1000'); input('tilt','100');
    input('capital','100000'); input('price','1.25'); input('observed',local(Date.now()-1000));
    input('baseline_source','Fixture quant snapshot'); input('market_pricing','Fixture curve at forecast time');
    input('cost_bps','2'); input('source','Fixture quote'); input('invalidation','Inflation below 3%');
    await save(1);
    expect(host.querySelector('summary')?.textContent).toContain('Before release');
    await new Promise(r=>setTimeout(r,Math.max(0,release-Date.now()+50)));
    for (const [index,value] of ['3.3','3.4'].entries()) {
      await entry('result'); input('value',value); input('source','Fixture publication'); input('observed',local(Date.now()-5));
      await save(2+index);
    }
    expect(host.querySelector('details')?.textContent).toContain('3.2');
    expect(host.textContent).toContain('Revision');
    await entry('decision'); input('rationale','Hold quant exposure'); await save(4);
    expect(host.textContent).toContain('Insufficient recorded history');
    await entry('mark'); input('value','1.26'); input('source','Fixture close'); input('observed',local(Date.now()-5)); await save(5);
    expect(host.textContent).toContain('Contribution £0.00');
    expect(host.textContent).toContain('Quant £7.94');
  } finally { root.unmount(); host.remove(); vi.unstubAllGlobals(); }
});
