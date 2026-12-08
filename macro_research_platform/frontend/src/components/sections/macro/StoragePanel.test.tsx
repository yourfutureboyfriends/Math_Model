import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {afterEach,expect,it,vi} from 'vitest';
import {StoragePanel} from './SystemHealthSection';

let host:HTMLDivElement;
afterEach(()=>{host?.remove();vi.unstubAllGlobals();});

it('shows free space, the level and the largest stores',async()=>{
 const body={level:'low',free_gb:8.2,total_gb:933,used_pct:99.1,platform_gb:7.1,warn_below_gb:10,critical_below_gb:2,
  stores:[{path:'data/processed/sec',bytes:3.5e9,mb:3338},{path:'backups/auto',bytes:6e8,mb:594}]};
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>body})));
 host=document.createElement('div');document.body.appendChild(host);
 const root=createRoot(host);
 await act(async()=>{root.render(<StoragePanel/>);});
 await act(async()=>{await new Promise((r)=>setTimeout(r,0));});
 const t=host.textContent??'';
 expect(t).toContain('low');
 expect(t).toContain('8.2 GB free of 933 GB');
 expect(t).toContain('sec 3.3 GB');
 expect(t).toContain('backups/auto 594 MB');
 act(()=>root.unmount());
});
