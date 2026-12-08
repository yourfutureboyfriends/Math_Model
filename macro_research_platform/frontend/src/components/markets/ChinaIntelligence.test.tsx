import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ChinaIntelligence } from './ChinaIntelligence';
import { coverageAlerts } from './chinaHealth';
const mocks=vi.hoisted(()=>({read:vi.fn(),request:vi.fn(),retry:vi.fn()}));
vi.mock('@/context/AuthContext.lib',()=>({useAuth:()=>({user:{username:'analyst',role:'analyst'}})}));
vi.mock('@/lib/fetchDeadline',()=>({fetchJSONWithDeadline:mocks.request}));
vi.mock('@/lib/sharedJSON',()=>({invalidateSharedJSON:vi.fn()}));
vi.mock('./shared.lib',()=>({useJSON:(url:string|null)=>mocks.read(url)}));
vi.mock('./shared',()=>({Panel:({title,children}:{title:string;children:React.ReactNode})=><section><h2>{title}</h2>{children}</section>,ErrorBox:({msg}:{msg?:string})=>msg?<p>{msg}</p>:null}));
function setup(){
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);mocks.retry.mockClear();mocks.request.mockResolvedValue({response:{ok:true},invalid:false,json:{saved:[{}],note:'Baseline captured'}});
 mocks.read.mockImplementation((url:string|null)=>({retry:mocks.retry,error:null,current:true,loading:false,data:url?.endsWith('/intelligence')?{months:[],archive:[],events:[],exposures:[],cases:[],jan_feb:{rows:[],note:'Both months required'},validation:{status:'insufficient history',captured_months:1,eligible_pairs:0,test_months:0,minimum_training_pairs:36,minimum_test_months:12,mae_tonnes:null,baseline_mae_tonnes:null,empirical_absolute_error_p80:null,note:'Backfilled data cannot create historical forecasts'}}:null}));
 const host=document.createElement('div');document.body.append(host);const root=createRoot(host);
 return {host,root,close:()=>{act(()=>root.unmount());host.remove();vi.unstubAllGlobals();}};
}
it('captures releases only on explicit action and shows a withheld validation state',async()=>{
 const {host,root,close}=setup();mocks.request.mockClear();
 try{
  await act(async()=>root.render(<ChinaIntelligence kind="ship"/>));expect(mocks.request).not.toHaveBeenCalled();
  const click=async(text:string)=>act(async()=>Array.from(host.querySelectorAll('button')).find(b=>b.textContent===text)!.click());
  await click('Capture releases & check changes');expect(mocks.request).toHaveBeenCalledWith('/api/v1/mkt/tracking/china/capture',expect.any(AbortSignal),120000,expect.objectContaining({method:'POST',body:'{}'}));
  expect(mocks.retry).toHaveBeenCalled();await click('Validation');expect(host.textContent).toContain('insufficient history');expect(host.textContent).toContain('do not create forecasts');
 }finally{close();}
});
it('saves disclosure links with unknown shares kept null',async()=>{
 const {host,root,close}=setup();mocks.request.mockClear();
 try{
  await act(async()=>root.render(<ChinaIntelligence kind="flight"/>));await act(async()=>Array.from(host.querySelectorAll('button')).find(b=>b.textContent==='Exposure links')!.click());
  const set=(label:string,value:string)=>{const el=Array.from(host.querySelectorAll('label')).find(l=>l.textContent?.startsWith(label))!.querySelector('input,textarea') as HTMLInputElement|HTMLTextAreaElement;
   act(()=>{Object.getOwnPropertyDescriptor(el instanceof HTMLInputElement?HTMLInputElement.prototype:HTMLTextAreaElement.prototype,'value')!.set!.call(el,value);el.dispatchEvent(new Event('input',{bubbles:true}));});};
  set('Company symbol','TEST');set('Port, airport','Shanghai');set('Disclosure URL','https://issuer.example/report');set('Evidence and reasoning','Source documents reviewed for this qualitative link.');
  await act(async()=>host.querySelector('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
  const init=mocks.request.mock.calls[0][3];expect(JSON.parse(init.body)).toMatchObject({symbol:'TEST',share:null,basis:'qualitative',case_id:null,release_id:null});
 }finally{close();}
});
it('separates feed outages and missing coverage from economic activity',()=>{
 expect(coverageAlerts(null,'offline',1000)[0].kind).toBe('outage');
 const alerts=coverageAlerts({as_of:500,regions:[{id:'cgo',name:'Zhengzhou',observed:0}],providers:[{id:'p',name:'Provider',active:false,status:'disabled'}]},null,1000);
 expect(alerts.map(a=>a.kind)).toEqual(['stale diagnostics','coverage unknown']);
 expect(alerts[1].message).toContain('absence of traffic is not established');
});
