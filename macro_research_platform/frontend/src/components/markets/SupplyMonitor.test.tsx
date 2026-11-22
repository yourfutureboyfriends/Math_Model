import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {expect,it,vi} from 'vitest';
import {SupplyMonitor} from './SupplyMonitor';

vi.mock('./shared.lib',()=>({useJSON:(url:string)=> {
  if(url.includes('watchlists')) return {data:{watchlists:[{id:1,name:'Industrial desk',symbols:['CAT']}]}};
  const symbol=new URL(url,'https://terminal.example').searchParams.get('company');
  const rows=symbol==='AAPL'?[{supplier:'Factory',buyer:symbol,locations:['Tokyo · Japan'],url:'https://example.org/list',period:'FY23'}]:[];
  return {data:{company:symbol,rows}};
}}));

it('screens a saved watchlist and distinguishes missing locations from zero exposure',()=>{
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
  const host=document.createElement('div'),root=createRoot(host),open=vi.fn();
  try{
    act(()=>root.render(<SupplyMonitor onOpen={open}/>));
    expect(host.querySelector('tbody tr')?.textContent).toContain('Inspect 1 suppliers');
    const select=host.querySelector('select')!;
    act(()=>{select.value='1';select.dispatchEvent(new Event('change',{bubbles:true}));});
    act(()=>{host.querySelector('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));});
    expect(host.querySelectorAll('tbody tr')).toHaveLength(1);
    expect(host.querySelector('tbody tr')?.textContent).toContain('Unavailable');
    act(()=>host.querySelector<HTMLButtonElement>('tbody button')!.click());
    expect(open).toHaveBeenCalledWith('CAT');
  } finally {act(()=>root.unmount());vi.unstubAllGlobals();}
});
