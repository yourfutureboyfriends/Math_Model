import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {MacroSignalChart} from './MacroSignalChart';
import {MacroGlanceSection} from './MacroGlanceSection';

const open = vi.hoisted(()=>vi.fn());
vi.mock('@/lib/commands',()=>({openPanel:open}));
vi.mock('@/store/macroStore',()=>({useMacroStore:()=>({regime:{current:'expansion'},keyMetrics:{tenYearYield:0},signals:{growth:{history:[0,null,.5],historyLabels:['Jan','Feb','Mar']}}})}));
vi.mock('./workspace/shared.lib',async(importOriginal)=>({
  ...await importOriginal<typeof import('./workspace/shared.lib')>(),
  useWorkspaceJSON:()=>({data:{available:true,comparison_available:true,current:{id:2},base:{id:1},
    items:[{type:'revision',statement:'Prior GDP revised'},{type:'new_release',statement:'Payrolls published'}],
    gaps:[],disagreements:[],upcoming:[]},reload:vi.fn()}),
}));
let host:HTMLDivElement, root:ReturnType<typeof createRoot>;
beforeEach(async()=>{
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
  host=document.createElement('div');root=createRoot(host);open.mockClear();
  await act(async()=>root.render(<MacroGlanceSection/>));
});
afterEach(()=>{act(()=>root.unmount());vi.unstubAllGlobals();});
it('routes each workflow and renders a measured zero yield',()=>{
  const nav=host.querySelector('nav[aria-label="Macro workflows"]')!;
  for(const button of nav.querySelectorAll('button')) button.click();
  expect(open.mock.calls.flat()).toEqual(['macro-releases','macro-monitor','macro-models','macro-scenarios']);
  expect(host.textContent).toContain('0.00%');
  expect(host.textContent).toContain('Expansion');
});
it('filters snapshot changes and explains empty results',async()=>{
  const select=[...host.querySelectorAll('label')].find(l=>l.textContent?.includes('Change type'))!.querySelector('select')!;
  const choose=async(type:string)=>act(async()=>{select.value=type;select.dispatchEvent(new Event('change',{bubbles:true}));});
  await choose('revision');
  expect(host.textContent).toContain('Prior GDP revised');
  expect(host.textContent).not.toContain('Payrolls published');
  await choose('model_output');
  expect(host.textContent).toContain('No changes of this type');
  await choose('all');
  expect(host.textContent).toContain('Payrolls published');
});

it('draws a dated score series including zero and switches to an empty signal',async()=>{
  await act(async()=>root.render(<MacroSignalChart signals={{growth:{history:[0,null,.5],historyLabels:['Jan','Feb','Mar']}}}/>));
  const panel=host.querySelector('[aria-label="Macro signal history"]')!;
  expect(panel.querySelector('[aria-label="Growth historical scores"]')).toBeTruthy();
  expect(panel.textContent).toContain('Jan – Mar');
  const inflation=[...panel.querySelectorAll('button')].find(button=>button.textContent==='Inflation')!;
  await act(async()=>inflation.click());
  expect(inflation.getAttribute('aria-pressed')).toBe('true');
  expect(panel.textContent).toContain('No historical scores available for inflation.');
});
