import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ChinaTransport } from './ChinaTransport';
const mocks=vi.hoisted(()=>({read:vi.fn(),retry:vi.fn()}));
vi.mock('./ChinaIntelligence',()=>({ChinaIntelligence:()=>null}));
vi.mock('./shared.lib',()=>({useJSON:(url:string|null)=>mocks.read(url)}));
vi.mock('./shared',()=>({Panel:({title,children}:{title:string;children:React.ReactNode})=><section><h2>{title}</h2>{children}</section>,ErrorBox:({msg}:{msg?:string})=>msg?<p>{msg}</p>:null,Loading:()=> <p>Loading</p>}));
it('loads China data on demand, labels retained values and adds only explicit hub samples',async()=>{
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
 const onSample=vi.fn(),host=document.createElement('div');document.body.append(host);const root=createRoot(host);
 const sample={source:'adsb.lol',time:Date.now()/1000,hub:{id:'CGO',name:'Zhengzhou',lat:34.5,lon:113.8},aircraft:[{hex:'abc123',position_time:Date.now()/1000-1}]};
 mocks.read.mockImplementation((url:string|null)=>({data:url?.includes('/aircraft?')?sample:url?{retained:true,retrieved_at:new Date().toISOString(),aviation:{status:'available',retained:true,captured_at:'2026-01-01',reports:[]},maritime:{status:'unavailable',ports:[]},hubs:[{id:'CGO',name:'Zhengzhou'}],methods:[]}:null,current:true,loading:false,error:null,retry:mocks.retry}));
 try{
  await act(async()=>root.render(<ChinaTransport kind="flight" onSample={onSample}/>));
  expect(mocks.read.mock.calls.every(([url])=>url===null)).toBe(true);
  const click=async(text:string)=>act(async()=>Array.from(host.querySelectorAll('button')).find(b=>b.textContent===text)!.click());
  await click('Load China transport');expect(host.textContent).toContain('retained official snapshot');
  expect(onSample).not.toHaveBeenCalled();await click('CGO · Zhengzhou');
  expect(mocks.read).toHaveBeenCalledWith('/api/v1/mkt/tracking/china/aircraft?hub=CGO');
  expect(onSample).not.toHaveBeenCalled();await click('Add observations to map');expect(onSample).toHaveBeenCalledWith(sample);
 }finally{act(()=>root.unmount());host.remove();vi.unstubAllGlobals();}
});
