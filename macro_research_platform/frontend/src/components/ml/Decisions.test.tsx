import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {beforeEach,expect,it,vi} from 'vitest';
import {CandidateDecisions,CandidateReport,RetrainingPanel,RevisionExplorer} from './Decisions';

const q=(data?:unknown,error?:Error)=>({data,isError:!!error,error,isLoading:false,refetch:vi.fn()});
const state=vi.hoisted(()=>({sent:[] as unknown[],map:{} as Record<string,unknown>}));
vi.mock('./ui/EChart',()=>({EChart:({ariaLabel}:{ariaLabel:string})=><div data-chart={ariaLabel}/>}));
vi.mock('./api',()=>({
 send:vi.fn(async(url:string,method:string,body?:unknown)=>{state.sent.push({url,method,body});return {created:true,job:{label:'Retraining check'}};}),
 useCandidatesQ:()=>state.map.candidates,useCandidateReportQ:()=>state.map.report,usePolicyQ:()=>state.map.policy,useCatalogueQ:()=>state.map.catalogue,
 usePeriodsQ:()=>state.map.periods,useRevisionsQ:()=>state.map.revisions,useRetrainingQ:()=>state.map.retraining,useCampaignsQ:()=>state.map.campaigns,
 useComparisonsQ:()=>state.map.comparisons,
}));

const render=async(node:React.ReactNode)=>{const host=document.createElement('div');const root=createRoot(host);await act(async()=>root.render(node));
 return {host,unmount:()=>act(()=>root.unmount())};};
const click=async(el:Element)=>act(async()=>{el.dispatchEvent(new MouseEvent('click',{bubbles:true}));});

const report={id:'c9',kind:'screened',factor:'ff:surprise24',task:'unemployment_up_6m',stage:'exploratory',decision:'hold',
 explanation:"Held. 7 of 7 requirements are not met. The first is 'Screening evidence bound to the candidate': Screening status: not supported after multiplicity control.",
 next_action:'Not promotable: only a recipe that survives the multiplicity-corrected screen is enrolled in shadow.',
 requirements:[{key:'screening',label:'Screening evidence bound to the candidate',status:'failed',reason:'Screening status: not supported after multiplicity control (adjusted p 0.672 after 48 trials)'},
  {key:'incumbent_cohort',label:'Compatible paired cohort with the serving incumbent',status:'not_reached',reason:'Not reached: the recipe was never enrolled as a frozen shadow candidate'}],
 definition:{recipe:'surprise24',sources:['ff'],task_inputs:['unemp_d6']},lineage:{run_id:'c1da8ab07c82',protocol:'expanding-logistic-purged-v3',data_contract:{digest:'2c9c0bf01303'},job:{id:'c1da8ab0',state:'completed'}},
 historical:{status:'not supported after multiplicity control',discovery_gain:.01,recent_48m_gain:.02,p_value:.014,adjusted_p:.672,trials_searched:48,evaluation_months:321,from:'1999-01',to:'2026-03',positives:101,
  metrics:{base_rate:{brier:.228},baseline:{brier:.155},candidate:{brier:.142}},calibration:{ece:.067}},historical_note:'Development evidence.',evaluation_history:[{run_id:'a',status:'x'}],
 prospective:null,comparison:null,earliest_maturity:null};

beforeEach(()=>{state.sent=[];state.map={candidates:q({candidates:[{id:'c9',kind:'screened',factor:'ff:surprise24',task:'unemployment_up_6m',stage:'exploratory',status:'not supported',adjusted_p:.672,p_value:.014,trials:48},
 {id:'c8',kind:'screened',factor:'cpi_yoy:change3',task:'recession_12m',stage:'exploratory',status:'not supported'}],counts:{exploratory:2},stages:[]}),
 report:q(report),policy:q({version:'factor-promotion-v2',frozen_at:'2026-11-13',note:'Never edit to make a current candidate pass.',statistics:{minimum_paired_origins:24,minimum_relative_brier_gain:.02,family_alpha:.05}}),
 catalogue:q({series:[{key:'cpi_yoy'}]}),periods:q({periods:[]}),revisions:q(),retraining:q(),campaigns:q({campaigns:[]}),comparisons:q({comparisons:[],excluded_models:{}})};});

it('lists candidates with the frozen policy and filters by task',async()=>{
 const {host,unmount}=await render(<CandidateDecisions/>);
 expect(host.textContent).toContain('Promotion policy factor-promotion-v2');
 expect(host.querySelectorAll('tbody tr').length).toBe(2);
 const select=host.querySelector('select[aria-label="Task"]') as HTMLSelectElement;
 await act(async()=>{select.value='recession_12m';select.dispatchEvent(new Event('change',{bubbles:true}));});
 expect(host.querySelectorAll('tbody tr').length).toBe(1);
 await unmount();
});

it('shows every requirement, the deterministic explanation and the next action',async()=>{
 const {host,unmount}=await render(<CandidateReport id="c9"/>);
 expect(host.textContent).toContain("Held. 7 of 7 requirements are not met");
 expect(host.textContent).toContain('adjusted p 0.672 after 48 trials');
 expect(host.textContent).toContain('not reached');
 expect(host.textContent).toContain('Not promotable');
 expect(host.textContent).toContain('None: never enrolled in shadow');
 expect(host.textContent).toContain('Not reached: comparison requires an enrolled shadow candidate');
 await unmount();
});

it('explains a missing report honestly',async()=>{
 state.map.report=q(undefined,new Error('HTTP 401'));
 const {host,unmount}=await render(<CandidateReport id="c9"/>);
 expect(host.textContent).toContain('Sign in to see this decision report.');
 await unmount();
});

it('revision explorer distinguishes missing history from vintages',async()=>{
 const {host,unmount}=await render(<RevisionExplorer/>);
 expect(host.textContent).toContain('Choose a series to begin.');
 const select=host.querySelector('select') as HTMLSelectElement;
 state.map.periods=q({periods:[{period:'2026-09',r:1,first:'2026-11-13T10:27:00+00:00'}]});
 await act(async()=>{select.value='cpi_yoy';select.dispatchEvent(new Event('change',{bubbles:true}));});
 expect(host.textContent).toContain('1 months recorded · 1 revised');
 const month=host.querySelectorAll('select')[1] as HTMLSelectElement;
 state.map.revisions=q({series:'cpi_yoy',period:'2026-09',history:[{seq:1,value:3,received_at:'2026-11-13T10:27:00+00:00',released_at:null,release_basis:'unknown',kind:'first',previous_value:null,out_of_order:false,tie:false,provenance:'migrated_v1_first_receipt'},
  {seq:2,value:3.1,received_at:'2026-12-13T10:27:00+00:00',released_at:'2026-12-12T13:30:00+00:00',release_basis:'provider',kind:'revision',previous_value:3,out_of_order:false,tie:false,provenance:'ingested_v2'}],
  first:{value:3,received_at:'2026-11-13T10:27:00+00:00'},latest:{value:3.1,received_at:'2026-12-13T10:27:00+00:00',released_at:'2026-12-12T13:30:00+00:00'},as_known_at:null,usage:{},note:'Receipts start when this archive first saw a value.'});
 await act(async()=>{month.value='2026-09';month.dispatchEvent(new Event('change',{bubbles:true}));});
 expect(host.textContent).toContain('pick a cutoff');
 expect(host.textContent).toContain('released unknown');
 expect(host.textContent).toContain('migrated v1 first receipt');
 expect(host.querySelector('[data-chart]')).not.toBeNull();
 await unmount();
});

it('retraining shows no candidates honestly and pause posts the real control',async()=>{
 state.map.retraining=q({paused:null,config:{policy_version:'factor-promotion-v2',new_matured_labels:12,drift_z_high:1.5,drift_z_low:1,sustained_checks:3,cooldown_days:30,max_retrains_per_day:2},candidates:[],triggers:[]});
 const {host,unmount}=await render(<RetrainingPanel/>);
 expect(host.textContent).toContain('no recipe has passed screening');
 await click([...host.querySelectorAll('button')].find(b=>b.textContent==='Pause')!);
 expect(state.sent[0]).toEqual({url:'/api/v1/ml/retraining/pause',method:'POST',body:{reason:'Paused from the ML workspace'}});
 expect(host.textContent).toContain('Retraining paused.');
 await unmount();
});
