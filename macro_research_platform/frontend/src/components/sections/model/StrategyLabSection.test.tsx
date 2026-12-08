import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {expect,it,vi} from 'vitest';
import {StrategyLabSection} from './StrategyLabSection';

vi.mock('@/components/ui/LineChart',()=>({LineChart:({rows}:{rows:unknown[]})=><output>{JSON.stringify(rows)}</output>}));
vi.mock('@/components/ui/Donut',()=>({Donut:()=>null}));

it('switches between growth and sampled losses and distinguishes an open daily episode',async()=>{
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
 const payload={available:true,curve:[{date:'2025-01-01',trend:2},{date:'2025-01-08',trend:1}],
   drawdowns:{combined:[{peak:null,trough:'2025-01-03',depth:-.2,recovery:null,sessions:3}],trend:[]}};
 vi.stubGlobal('fetch',async()=>({ok:true,json:async()=>payload}));
 const host=document.createElement('div'),root=createRoot(host);
 try {
   await act(async()=>root.render(<StrategyLabSection/>));
   expect(host.textContent).toContain('Open at window end');
   const choose=async(label:string,value:string)=>{
     const select=host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
     await act(async()=>{select.value=value;select.dispatchEvent(new Event('change',{bubbles:true}));});
   };
   await choose('Strategy comparison chart','drawdown');
   expect(JSON.parse(host.querySelector('output')!.textContent!)[1].trend).toBe(-.5);
   await choose('Drawdown strategy','trend');
   expect(host.textContent).toContain('No drawdown recorded.');
 } finally {act(()=>root.unmount());vi.unstubAllGlobals();}
});
