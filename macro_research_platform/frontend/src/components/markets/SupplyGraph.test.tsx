import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {expect,it,vi} from 'vitest';
import {SupplyGraph} from './SupplyGraph';
import type {RecordRow} from './IssuerDisclosures';
vi.mock('./shared.lib',()=>({useJSON:()=>({data:null})}));
it('groups repeated evidence, filters locations and opens the source entity',()=>{
  const row:RecordRow={supplier:'Foundry',buyer:'Issuer',supplier_id:'ID1',issuer:'Annual report',period:'FY24',
    url:'https://example.org/report',detail:'Components',percent:null,locations:['City · Japan']};
  const host=document.createElement('div'),root=createRoot(host),open=vi.fn();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
  try {
    act(()=>root.render(<SupplyGraph data={{company:'Issuer',rows:[row,row,{...row,supplier:null},{...row,supplier:'Other',supplier_id:'ID2',locations:[]}]}} onOpen={open}/>));
    expect(host.querySelectorAll('svg [role=button]')).toHaveLength(2);
    const select=host.querySelector('select')!;
    act(()=>{select.value='Japan';select.dispatchEvent(new Event('change',{bubbles:true}));});
    expect(host.querySelectorAll('svg [role=button]')).toHaveLength(1);
    act(()=>host.querySelector('svg [role=button]')!.dispatchEvent(new MouseEvent('click',{bubbles:true})));
    expect(host.querySelectorAll('a')).toHaveLength(2);
    act(()=>Array.from(host.querySelectorAll('button')).find(b=>b.textContent?.includes('Explore Foundry'))!.click());
    expect(open).toHaveBeenCalledWith('ID1');
  } finally {act(()=>root.unmount());vi.unstubAllGlobals();}
});
