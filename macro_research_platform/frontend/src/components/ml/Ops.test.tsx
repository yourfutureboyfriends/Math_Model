import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {beforeEach,expect,it,vi} from 'vitest';
import {OperationsPanel,ReadinessPanel} from './Ops';

const q=(data?:unknown,error?:Error)=>({data,isError:!!error,error,refetch:vi.fn()});
const state=vi.hoisted(()=>({sent:[] as {url:string;method:string;body?:unknown}[],reject:null as Error|null,map:{} as Record<string,unknown>}));
vi.mock('./api',()=>({
 send:vi.fn(async(url:string,method:string,body?:unknown)=>{state.sent.push({url,method,body});if(state.reject)throw state.reject;return {};}),
 useOpsSummaryQ:()=>({data:undefined,isError:false}),useOpsStatusQ:()=>state.map.status,useSchedulesQ:()=>state.map.schedules,useIncidentsQ:()=>state.map.incidents,
 useReliabilityQ:()=>state.map.reliability,useBackupsQ:()=>state.map.backups,useReadinessQ:()=>state.map.readiness,
}));
const render=async(node:React.ReactNode)=>{const host=document.createElement('div');const root=createRoot(host);await act(async()=>root.render(node));
 return {host,unmount:()=>act(()=>root.unmount())};};
const click=async(el:Element)=>act(async()=>{el.dispatchEvent(new MouseEvent('click',{bubbles:true}));});
const btn=(host:Element,t:string)=>[...host.querySelectorAll('button')].find(b=>b.textContent===t)!;

const incident={key:'worker_failing:factor_shadow',title:'factor_shadow jobs failing',severity:'warning',state:'open',first_seen:'2026-11-13T08:00:00+00:00',
 last_seen:'2026-11-13T09:00:00+00:00',occurrences:3,evidence:{failures_24h:3},affected:['factor_shadow'],action:'Open the latest failed job and read its error.',resolution:null};
beforeEach(()=>{state.sent=[];state.reject=null;state.map={
 status:q({overall:'degraded',checked_at:'2026-11-13T09:00:00+00:00',note:'n',components:[
  {key:'queue',label:'Job queue',status:'healthy',detail:'0 queued',link:'jobs',essential:true,evidence:{}},
  {key:'provider',label:'Optional provider',status:'unavailable',detail:'timed out',link:'data',essential:false,evidence:{job:'abcdef123456'}}]}),
 schedules:q({policy:'Latest slot only.',schedules:[{id:'ml_backup',label:'ML backup',cadence:'daily 03:45',catch_up_hours:20,retries:1,current_slot:'2026-11-13',
  last_success:null,next_due:'2026-11-14T03:45:00+00:00',missed:1,history:[{slot:'2026-11-12',attempt:0,state:'missed',reason:'outside catch-up window'}]}]}),
 incidents:q({incidents:[incident]}),
 reliability:q({observation:{from:'2026-11-13T00:00:00+00:00',to:'2026-11-13T08:00:00+00:00',days:0.3},sufficient:false,note:'',metrics:{scheduled_success_rate:{value:1,n:4,target:.95,meets_target:true}}}),
 backups:q({backups:[],restore:'python -m api.ml.backup restore'}),
 readiness:q({judged_at:'2026-11-13T09:00:00+00:00',note:'',tasks:[{task:'spx',title:'S&P drawdown',supports:{development:false,shadow:false,production:false},
  blocking:{development:[{input:'sent_d6',reason:'interior gaps 24%',action:'Repair the series.'}],shadow:[],production:[]},contract:{run:'abc'},
  inputs:[{key:'sent_d6',availability:'revised_lagged',coverage:{from:'1990-01',to:'2026-10',months_behind:1},receipts:{months_of_recorded_vintages:0,since:null,revisions:0}}]}]}),
};});

it('labels status honestly, keeps optional providers optional and links evidence',async()=>{
 const {host,unmount}=await render(<OperationsPanel/>);
 expect(host.textContent).toContain('Overall: degraded');
 expect(host.textContent).toContain('optional');
 expect(host.textContent).toContain('job abcdef12');
 expect(host.textContent).toContain('Not enough evidence yet to judge sustained reliability.');
 expect(host.textContent).toContain('2026-11-12 · missed — outside catch-up window');
 expect(host.textContent).toContain('No backup yet.');
 await unmount();
});

it('acknowledges and resolves incidents through the API, reporting refusals',async()=>{
 const {host,unmount}=await render(<OperationsPanel/>);
 await click(btn(host,'Acknowledge'));
 expect(state.sent[0]).toEqual({url:'/api/v1/ml/ops/incidents/worker_failing%3Afactor_shadow/acknowledge',method:'POST',body:{note:''}});
 vi.spyOn(window,'prompt').mockReturnValue('fixed provider');
 state.reject=new Error('403 Forbidden');
 await click(btn(host,'Resolve'));
 expect(state.sent[1].body).toEqual({note:'fixed provider'});
 expect(host.textContent).toContain('Not applied: 403 Forbidden');
 await unmount();
});

it('does not resolve without a note and reports sign-in failures plainly',async()=>{
 vi.spyOn(window,'prompt').mockReturnValue('');
 state.map.reliability=q(undefined,new Error('401 Authentication required'));
 const {host,unmount}=await render(<OperationsPanel/>);
 await click(btn(host,'Resolve'));
 expect(state.sent).toEqual([]);
 expect(host.textContent).toContain('Sign in to see reliability.');
 await unmount();
});

it('shows what blocks each readiness level and expands inputs',async()=>{
 const {host,unmount}=await render(<ReadinessPanel/>);
 expect(host.textContent).toContain('development · sent_d6: interior gaps 24%. Repair the series.');
 const row=host.querySelector('tr[aria-expanded]')!;
 await click(row);
 expect(row.getAttribute('aria-expanded')).toBe('true');
 expect(host.textContent).toContain('revised lagged');
 await unmount();
});
