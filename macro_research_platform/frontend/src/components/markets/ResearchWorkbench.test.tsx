import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ResearchWorkbench } from './ResearchWorkbench';
import { ResearchContextBoundary } from './ResearchContext';
import { EMPTY_RESEARCH_CONTEXT, ResearchContextValue } from './ResearchContext.lib';
const mocks=vi.hoisted(()=>({request:vi.fn(),retry:vi.fn(),read:vi.fn()}));
vi.mock('@/lib/serverResearch',()=>({workflowRequest:mocks.request}));
vi.mock('./shared.lib',()=>({useJSON:(url:string|null)=>mocks.read(url)}));
vi.mock('./shared',()=>({Panel:({title,children}:{title:string;children:React.ReactNode})=><section><h2>{title}</h2>{children}</section>,
 ErrorBox:({msg}:{msg?:string})=>msg?<p role="alert">{msg}</p>:null,Loading:()=> <p>Loading</p>}));
function setup(){
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
 mocks.request.mockReset();mocks.retry.mockClear();mocks.read.mockImplementation((url:string|null)=>({retry:mocks.retry,loading:false,error:null,
 data:url?.endsWith('/cases')?{cases:[]}:url?.endsWith('/research')?{records:[]}:url?.endsWith('/briefing')?{events:[],due_cases:[],active_cases:0,exposure_note:'Unknown',ranking_note:'Priority rules'}:url?.includes('/replay?')?{observations:[],note:'Captured history only'}:null}));
 const host=document.createElement('div');document.body.append(host);const root=createRoot(host);
 return {host,root,close:()=>{act(()=>root.unmount());host.remove();vi.unstubAllGlobals();}};
}
it('saves a complete investment case with optimistic versioning and pinned evidence',async()=>{
 const {host,root,close}=setup();mocks.request.mockResolvedValue({version:1});
 try{
  await act(async()=>root.render(<ResearchWorkbench canWrite/>));
  await act(async()=>Array.from(host.querySelectorAll('[role="tab"]')).find(e=>e.textContent==='Investment cases')!.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  const set=(label:string,value:string)=>{const element=Array.from(host.querySelectorAll('label')).find(l=>l.textContent?.startsWith(label))!.querySelector('input,textarea') as HTMLInputElement|HTMLTextAreaElement;
    act(()=>{Object.getOwnPropertyDescriptor(element instanceof HTMLInputElement?HTMLInputElement.prototype:HTMLTextAreaElement.prototype,'value')!.set!.call(element,value);element.dispatchEvent(new Event('input',{bubbles:true}));});};
  set('Case title','Demand recovery');set('Instrument','TEST');set('Investment thesis','Demand improves');set('What would invalidate','Margins deteriorate');
  await act(async()=>host.querySelector('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
  expect(mocks.request).toHaveBeenCalledWith(expect.stringContaining('/workbench/cases/case%3A'),'PUT',expect.objectContaining({title:'Demand recovery',symbol:'TEST',expected_version:0,evidence:[],review_date:null}));
  expect(host.textContent).toContain('earlier versions remain');
 }finally{close();}
});
it('historical context never mounts live children or requests live data',async()=>{
 const {host,root,close}=setup();
 try{
  await act(async()=>root.render(<ResearchContextValue.Provider value={{...EMPTY_RESEARCH_CONTEXT,cutoff:'2026-01-01T00:00:00Z'}}><ResearchContextBoundary symbol="TEST"><p>Live values must not appear</p></ResearchContextBoundary></ResearchContextValue.Provider>));
  expect(host.textContent).not.toContain('Live values must not appear');
  expect(host.textContent).toContain('Historical archive');
  expect(mocks.read).toHaveBeenCalledWith(expect.stringContaining('/workbench/replay?cutoff=2026-01-01T00%3A00%3A00Z&symbol=TEST'));
 }finally{close();}
});
