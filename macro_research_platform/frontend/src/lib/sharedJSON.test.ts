import { beforeEach, expect, it, vi } from 'vitest';
import { fetchJSONWithDeadline } from './fetchDeadline';
import { invalidateSharedJSON, sharedJSON } from './sharedJSON';
vi.mock('./fetchDeadline',()=>({fetchJSONWithDeadline:vi.fn()}));
const fetcher=vi.mocked(fetchJSONWithDeadline);
const result=(value:number)=>({response:new Response('{}'),json:{value},invalid:false});
beforeEach(()=>{invalidateSharedJSON();sessionStorage.clear();fetcher.mockReset();fetcher.mockResolvedValue(result(1));});

it('shares one in-flight GET while subscribers can cancel independently',async()=>{
 let finish:((value:ReturnType<typeof result>)=>void)|undefined;
 fetcher.mockImplementation(()=>new Promise(resolve=>{finish=resolve;}));
 const first=new AbortController(),second=new AbortController();
 const one=sharedJSON('/api/data',first.signal),two=sharedJSON('/api/data',second.signal);
 const cancelled=expect(one).rejects.toMatchObject({name:'AbortError'});
 first.abort();await cancelled;
 expect(fetcher).toHaveBeenCalledTimes(1);
 expect(fetcher.mock.calls[0][1].aborted).toBe(false);
 finish!(result(2));expect((await two).json.value).toBe(2);
});

it('isolates funds and authenticated sessions and lets refresh bypass completed cache',async()=>{
 await sharedJSON('/api/data',new AbortController().signal);
 await sharedJSON('/api/data',new AbortController().signal);
 expect(fetcher).toHaveBeenCalledTimes(1);
 await sharedJSON('/api/data',new AbortController().signal,true);
 expect(fetcher).toHaveBeenCalledTimes(2);
 sessionStorage.setItem('macro_session','different-session');
 await sharedJSON('/api/data',new AbortController().signal);
 sessionStorage.setItem('macro.fund.session','other');
 await sharedJSON('/api/data',new AbortController().signal);
 expect(fetcher).toHaveBeenCalledTimes(4);
});

it('aborts abandoned work and a remount gets a fresh request',async()=>{
 fetcher.mockImplementation((_url,signal)=>new Promise((_resolve,reject)=>signal.addEventListener('abort',()=>reject(new DOMException('Stopped','AbortError')))));
 const controller=new AbortController(),promise=sharedJSON('/api/data',controller.signal);
 const check=expect(promise).rejects.toMatchObject({name:'AbortError'});controller.abort();await check;
 fetcher.mockResolvedValue(result(3));
 expect((await sharedJSON('/api/data',new AbortController().signal)).json.value).toBe(3);
 expect(fetcher).toHaveBeenCalledTimes(2);
});
