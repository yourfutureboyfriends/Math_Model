import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {beforeEach,expect,it,vi} from 'vitest';
import {DataContracts,ExperimentsForecasts,JobsHealth} from './Operations';

const q=(data?:unknown,error?:Error)=>({data,isError:!!error,error,refetch:vi.fn()});
const state=vi.hoisted(()=>({sent:[] as unknown[],reply:{} as unknown,reject:null as Error|null,map:{} as Record<string,unknown>}));

vi.mock('./ui/EChart',()=>({EChart:({ariaLabel}:{ariaLabel:string})=><div data-chart={ariaLabel}/>}));
vi.mock('./api',()=>({
 send:vi.fn(async(url:string,method:string,body?:unknown)=>{state.sent.push({url,method,body});if(state.reject)throw state.reject;return state.reply;}),
 useJobsQ:()=>state.map.jobs,useJobQ:()=>state.map.job,useJobLogQ:()=>state.map.log,useOpsHealthQ:()=>state.map.health,
 useCatalogueQ:()=>state.map.catalogue,useTargetsQ:()=>state.map.targets,useExperimentsQ:()=>state.map.experiments,
 useExperimentQ:()=>state.map.experiment,useForecastsQ:()=>state.map.forecasts,useHypothesesQ:()=>state.map.hypotheses,
 useStorageQ:()=>state.map.storage,
}));

const health={jobs:{worker:{alive:false,last_heartbeat:null},queue:{queued:0,running:0,completed:0,failed:1,cancelled:0,interrupted:0},
 oldest_queued_age_s:null,recent_failures:[{error:'Timeout after 2400s'}],storage:{used_bytes:1e6,quota_bytes:4e9,share:.0003},
 limits:{max_running:2,lease_seconds:45,cpu:'RLIMIT_CPU',memory:'polled'},kinds:{factor_discovery:{label:'Factor discovery',timeout_s:2400,max_attempts:2,roles:['pm','quant']}}},
 provider:{recent_failures:[],last_success:null},datasets:{note:'none'},artifact_integrity:{ok:null},serving:{pointers:0,recent_inferences:0,recent_fallbacks:[]},training_failures:[]};
const runningJob={id:'abc12345ffff',kind:'factor_discovery',label:'Factor discovery',state:'running',stage:'evaluating',progress:.4,message:'Task oil',
 attempts:1,max_attempts:2,owner:'pm',source:'manual',created_at:'2026-11-13T10:00:00+00:00',finished_at:null,error:null,cancel_requested:false,
 budget:{timeout_s:2400,memory_mb:4096,cpu_seconds:2400},config:{},events:[{at:'2026-11-13T10:00:00',state:'queued',message:'Submitted'}],result:null};

const render=async(node:React.ReactNode)=>{
 const host=document.createElement('div');const root=createRoot(host);
 await act(async()=>root.render(node));
 return {host,click:async(text:string)=>{const b=[...host.querySelectorAll('button')].find(x=>x.textContent===text)!;await act(async()=>b.dispatchEvent(new MouseEvent('click',{bubbles:true})));},
  rows:()=>[...host.querySelectorAll('tbody tr')],unmount:()=>act(()=>root.unmount())};
};

beforeEach(()=>{state.sent=[];state.reject=null;state.reply={};state.map={jobs:q({jobs:[]}),job:q(),log:q(),health:q(health),catalogue:q(),targets:q(),
 experiments:q(),experiment:q(),forecasts:q(),hypotheses:q(),storage:q()};});

it('shows an absent worker honestly and an empty job history',async()=>{
 const {host,unmount}=await render(<JobsHealth/>);
 expect(host.textContent).toContain('Down');
 expect(host.textContent).toContain('No job worker heartbeat');
 expect(host.textContent).toContain('No jobs recorded yet');
 await unmount();
});

it('reports a deduplicated submission and a rejected one as what they were',async()=>{
 state.reply={created:false,reason:'An identical job is already queued or running',job:{...runningJob}};
 const {host,click,unmount}=await render(<JobsHealth/>);
 await click('Run discovery');
 expect(state.sent[0]).toEqual({url:'/api/v1/ml/jobs',method:'POST',body:{kind:'factor_discovery',config:{}}});
 expect(host.textContent).toContain('Not queued again: An identical job is already queued or running');
 state.reject=new Error("Role 'analyst' cannot do this");
 await click('Shadow update');
 expect(host.textContent).toContain("Rejected: Role 'analyst' cannot do this");
 await unmount();
});

it('cancels a running job and says the worker is being stopped',async()=>{
 state.map.jobs=q({jobs:[runningJob]});state.map.job=q(runningJob);state.map.log=q({lines:['started']});
 state.reply={decision:'requested'};
 const {host,click,rows,unmount}=await render(<JobsHealth/>);
 await act(async()=>rows()[0].dispatchEvent(new MouseEvent('click',{bubbles:true})));
 expect(host.textContent).toContain('Worker output');
 await click('Cancel job');
 expect(state.sent[state.sent.length-1]).toEqual({url:'/api/v1/ml/jobs/abc12345ffff/cancel',method:'POST',body:undefined});
 expect(host.textContent).toContain('Cancellation requested');
 await unmount();
});

it('labels revised data as an approximation and surfaces failures',async()=>{
 state.map.catalogue=q({series:[{key:'cpi_yoy',provider:'FRED',series_id:'CPIAUCSL',units:'%',frequency:'M',seasonal_adjustment:'SA',transform:'y/y',lag_months:1,
  availability:'revised_lagged',timing_limitation:'Lag of 1 month(s) does not exceed the typical release delay',version:'f'.repeat(64),first_version_seen:'2026-11-13',
  quality:{from:'1948-02',to:'2026-10',observations:944,interior_gap_share:0,months_behind:1,passed:true,failures:[]},received_periods:944,revisions_recorded:0,archive_started:'2026-11-13'}],
  classes:{revised_lagged:'Revised history shifted by a publication lag.'},runs:[],note:'n'});
 state.map.targets=q(undefined,new Error('HTTP 401'));
 const {host,unmount}=await render(<DataContracts/>);
 expect(host.textContent).toContain('Revised, lagged approximation');
 expect(host.textContent).toContain('does not exceed the typical release delay');
 expect(host.textContent).toContain('Sign in to see label contracts.');
 await unmount();
});

it('says no prospective forecast exists rather than drawing one',async()=>{
 state.map.experiments=q({runs:[]});state.map.forecasts=q({forecasts:[],abstentions:[],label_revisions:[]});
 state.map.hypotheses=q({hypotheses:[],task_suggestions:[],provider_failures:[]});
 const {host,unmount}=await render(<ExperimentsForecasts/>);
 expect(host.textContent).toContain('No discovery run recorded yet.');
 expect(host.textContent).toContain('No shadow forecast has been issued from real data');
 expect(host.querySelector('[data-chart]')).toBeNull();
 await unmount();
});
