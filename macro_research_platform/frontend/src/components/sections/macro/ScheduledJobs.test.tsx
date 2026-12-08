import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {afterEach,expect,it,vi} from 'vitest';
import {ScheduledJobs} from './SystemHealthSection';

const body={summary:{ok:40,warned:1,error:1,not_run_yet:5},checked_at:'2026-12-02T09:00:00+00:00',jobs:[
 {id:'revisions_record',scheduled:true,runs:3,outcome:'error',failures_in_row:2,messages:['RuntimeError: Yahoo 429'],last_finished:'2026-12-01T22:25:34+00:00',last_success:'2026-11-28T22:25:30+00:00',next_run:'2026-12-02T22:25:00+00:00'},
 {id:'source_monitor',scheduled:true,runs:5,outcome:'warned',messages:['WARNING: AAII stale']},
 {id:'daily_pipeline_06utc',scheduled:true,runs:1,outcome:'ok'}]};

let host:HTMLDivElement;
afterEach(()=>{host?.remove();vi.unstubAllGlobals();});

it('lists failing and warning jobs first with their message, and all on request',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>body})));
 host=document.createElement('div');document.body.appendChild(host);
 const root=createRoot(host);
 await act(async()=>{root.render(<ScheduledJobs/>);});
 await act(async()=>{await new Promise((r)=>setTimeout(r,0));});
 const text=host.textContent??'';
 expect(text).toContain('1 error');
 expect(text).toContain('revisions_record');
 expect(text).toContain('error ×2');
 expect(text).toContain('RuntimeError: Yahoo 429');
 expect(text).not.toContain('daily_pipeline_06utc');
 const btn=[...host.querySelectorAll('button')].find((b)=>b.textContent?.startsWith('Show all'))!;
 await act(async()=>{btn.click();});
 expect(host.textContent).toContain('daily_pipeline_06utc');
 act(()=>root.unmount());
});
