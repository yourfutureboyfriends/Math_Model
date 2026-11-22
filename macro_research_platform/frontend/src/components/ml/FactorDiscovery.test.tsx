import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {beforeEach,expect,it,vi} from 'vitest';
import {FactorDiscovery} from './FactorDiscovery';

type QueryDouble<D>={data:D|undefined;isError:boolean;error?:unknown;refetch:()=>void};
// Fixtures are partial payloads, edited field by field per test: the doubles type only the fields the tests set.
type DiscoveryDouble={ledger:Record<string,unknown>}&Record<string,unknown>;
type LifecycleDouble={records?:unknown[]}&Record<string,unknown>;
const state=vi.hoisted(()=>({
 discovery:{data:undefined,isError:false,refetch:vi.fn()} as QueryDouble<DiscoveryDouble>,
 lifecycle:{data:undefined,isError:false,refetch:vi.fn()} as QueryDouble<LifecycleDouble>,
 sent:[] as {url:string,method:string,body?:unknown}[],
 reply:{result:{decision:'hold',reason:'No attested paired serving-incumbent cohort'}} as unknown,
}));

vi.mock('./api',()=>({
 send:vi.fn(async(url:string,method:string,body?:unknown)=>{state.sent.push({url,method,body});return state.reply;}),
 useLifecycleQ:()=>state.lifecycle,
 useFactorDiscoveryQ:()=>state.discovery,
 useServingQ:()=>({data:{pointers:{},history:[],inferences:[]},refetch:vi.fn()}),
}));

const render=async()=>{
 const host=document.createElement('div');const root=createRoot(host);
 await act(async()=>root.render(<FactorDiscovery/>));
 return {host,unmount:()=>act(()=>root.unmount())};
};

beforeEach(()=>{
 state.sent=[];
 state.reply={result:{decision:'hold',reason:'No attested paired serving-incumbent cohort'}};
 state.discovery={data:{ledger:{counts:{forecast:2},recent_runs:[],recent_failures:[],hypotheses:[],
  evaluations:[{identity:'score',candidate_id:'candidate',origins:2,brier_gain:-.01,status:'collecting evidence'}]}},isError:false,refetch:vi.fn()};
 state.lifecycle={data:{records:[]},isError:false,refetch:vi.fn()};
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
});

it('shows negative prospective evidence without claiming production eligibility',async()=>{
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('Shadow models do not replace production');
  expect(host.textContent).toContain('-0.01000');
  expect(host.textContent).toContain('2 matured forecasts');
  expect(host.textContent).toContain('No AI hypotheses recorded');
  expect(host.textContent).toContain('not production eligible');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('reports realized coverage against the nominal rate once outcomes mature',async()=>{
 (state.discovery.data as DiscoveryDouble).ledger.evaluations=[{identity:'s',candidate_id:'cand',origins:18,brier_gain:.002,
  status:'collecting evidence',realized_coverage:.72,nominal_coverage:.9}];
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('18 matured forecasts');
  expect(host.textContent).toContain('coverage 0.720');
  expect(host.textContent).toContain('nominal 0.900');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('names every promotion blocker and offers only the actions the owner allows',async()=>{
 (state.lifecycle.data as LifecycleDouble).records=[{id:'factor:abc',family:'factor',task:'oil_up_3m',name:'x:mean6',stage:'shadow',
  horizon:2,issued_forecasts:3,observed_origins:0,promotion_eligible:false,
  promotion_blockers:['No matured origin forecast by both the candidate and the serving incumbent','Calibration insufficient'],
  coverage:{available:false,origins:0},uncertainty:{calibration:'insufficient'},
  policy:'Independent prospective review',actions:['retire']}];
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('No matured origin forecast by both the candidate and the serving incumbent');
  expect(host.textContent).toContain('Calibration insufficient');
  expect(host.textContent).toContain('horizon 2m');
  const buttons=[...host.querySelectorAll('button')].map(b=>b.textContent);
  expect(buttons).toContain('retire');
  expect(buttons).not.toContain('promote');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('posts a transition and surfaces a hold rather than pretending it applied',async()=>{
 (state.lifecycle.data as LifecycleDouble).records=[{id:'factor:abc',family:'factor',task:'oil_up_3m',name:'x:mean6',stage:'shadow',
  promotion_eligible:false,promotion_blockers:['blocked'],policy:'p',actions:['retire']}];
 const {host,unmount}=await render();
 try{
  const button=[...host.querySelectorAll('button')].find(b=>b.textContent==='retire')!;
  await act(async()=>button.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  // Nothing is sent until the operator confirms the reviewed state.
  expect(state.sent).toEqual([]);
  const confirm=[...host.querySelectorAll('button')].find(b=>b.textContent==='Confirm retire')!;
  await act(async()=>confirm.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  expect(state.sent).toEqual([{url:'/api/v1/ml/lifecycle/transition',method:'POST',
   body:{identity:'factor:abc',action:'retire',note:'',expected:null}}]);
  expect(host.textContent).toContain('Held, not applied: No attested paired serving-incumbent cohort');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('shows the multiplicity correction beside each screened factor',async()=>{
 (state.discovery.data as DiscoveryDouble).results=[{factor:'a:surprise24',task:'oil_up_3m',discovery_gain:.0094,
  recent_48m_gain:.0245,p_value:.012,adjusted_p:.288,trials_searched:24,
  status:'not supported after multiplicity control'}];
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('p adjusted for search');
  expect(host.textContent).toContain('0.012');
  expect(host.textContent).toContain('0.288');
  expect(host.textContent).toContain('not supported after multiplicity control');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('reports an interrupted run instead of leaving it looking in flight',async()=>{
 (state.discovery.data as DiscoveryDouble).interrupted_runs=[{run_id:'deadbeefcafe',started_at:'2026-11-12T16:16:00+00:00'}];
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('Interrupted runs: deadbeef');
  expect(host.textContent).toContain('nothing resumes it');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('keeps empty and unavailable states distinguishable',async()=>{
 state.discovery={data:undefined,isError:true,refetch:vi.fn()};
 state.lifecycle={data:undefined,isError:true,error:new Error('HTTP 503'),refetch:vi.fn()};
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('Discovery status unavailable.');
  expect(host.textContent).toContain('Unified registry unavailable: HTTP 503');
 }finally{unmount();vi.unstubAllGlobals();}
});

it('survives an empty lifecycle payload instead of crashing the panel',async()=>{
 state.lifecycle={data:{},isError:false,refetch:vi.fn()};   // what the API returns before any artifact exists
 const {host,unmount}=await render();
 try{
  expect(host.textContent).toContain('No model artifacts are registered yet.');
  expect(host.textContent).toContain('No transition has been requested yet.');
 }finally{unmount();vi.unstubAllGlobals();}
});
