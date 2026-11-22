import {act} from 'react';
import {createRoot} from 'react-dom/client';
import {beforeEach,expect,it,vi} from 'vitest';
import {CampaignCentre,EfficiencyReport,MaturityCalendar} from './Campaigns';

const q=(data?:unknown,error?:Error)=>({data,isError:!!error,error,refetch:vi.fn()});
const state=vi.hoisted(()=>({sent:[] as {url:string;method:string;body?:unknown}[],reject:null as Error|null,map:{} as Record<string,unknown>}));
vi.mock('./ui/EChart',()=>({EChart:({ariaLabel}:{ariaLabel:string})=><div data-chart={ariaLabel}/>}));
vi.mock('./api',()=>({
 send:vi.fn(async(url:string,method:string,body?:unknown)=>{state.sent.push({url,method,body});if(state.reject)throw state.reject;return {campaign_id:'c1',frozen_digest:'abcdef1234567'};}),
 useCampaignsQ:()=>state.map.campaigns,useCampaignQ:()=>state.map.campaign,useCandidatesQ:()=>state.map.candidates,
 useMaturityQ:()=>state.map.maturity,useEfficiencyQ:()=>state.map.efficiency,
}));
const render=async(node:React.ReactNode)=>{const host=document.createElement('div');const root=createRoot(host);await act(async()=>root.render(node));
 return {host,unmount:()=>act(()=>root.unmount())};};
const click=async(el:Element)=>act(async()=>{el.dispatchEvent(new MouseEvent('click',{bubbles:true}));});
const btn=(host:Element,t:string)=>[...host.querySelectorAll('button')].find(b=>b.textContent===t)!;

const sealed={campaign_id:'c1',name:'Unemployment test',owner:'pm',state:'sealed',created_at:'2026-11-13T10:00:00+00:00',sealed_at:'2026-11-13T11:00:00+00:00',version:3,
 policy_version:'factor-promotion-v2',policy_digest:'p'.repeat(64),protocol:'expanding-logistic-purged-v3',frozen_digest:'f'.repeat(64),implementation:{'campaigns.py':'abc'},
 development_through:'2026-10',final_start:'2026-12',final_end:'2028-11',tasks:['unemployment_up_6m'],budgets:{max_candidates:3,max_final_evaluations:1,family_alpha:.05},
 remaining:{candidates:0,evaluations:1,alpha_unclaimed:.05},members:[{slot:1,candidate_id:'abcdef123456789',task:'unemployment_up_6m',model_digest:'d'.repeat(64),registered_by:'pm',registered_at:'2026-11-13T10:30:00+00:00'}],
 operations:[],disclosures:[],untouched:true,exposure:null};

beforeEach(()=>{state.sent=[];state.reject=null;state.map={campaigns:q({campaigns:[],access_policy:'policy',boundary:'Application controls only.'}),campaign:q(),candidates:q({candidates:[]}),
 maturity:q({forecasts:[],tasks:{},empty_reason:'No shadow forecast exists: no recipe has survived the multiplicity-corrected screen.',legend:'est'}),efficiency:q()};});

it('explains the empty state and the boundary honestly',async()=>{
 const {host,unmount}=await render(<CampaignCentre/>);
 expect(host.textContent).toContain('No campaign has been opened');
 expect(host.textContent).toContain('Application controls only.');
 await unmount();
});

it('shows a sealed campaign without any restricted result and reserves through the API',async()=>{
 state.map.campaigns=q({campaigns:[sealed],access_policy:'p',boundary:'b'});state.map.campaign=q(sealed);
 const {host,unmount}=await render(<CampaignCentre/>);
 expect(host.textContent).toContain('Results are disclosed only by a completed final evaluation');
 expect(host.textContent).toContain('Membership is sealed; it cannot change.');
 expect(host.textContent).not.toContain('Disclosed results');
 state.reject=new Error('Held: Stopping rule not met: matured, eligible paired months per member {...}; nothing was read and no budget was used');
 await click(btn(host,'Reserve final evaluation'));
 expect(state.sent[0]).toEqual({url:'/api/v1/ml/campaigns/c1/evaluate',method:'POST',body:{op_key:'c1:eval1'}});
 expect(host.textContent).toContain('Reserve final evaluation: Held: Stopping rule not met');
 await unmount();
});

it('surfaces stale and forbidden actions as such',async()=>{
 const open={...sealed,state:'open',remaining:{...sealed.remaining,candidates:2}};
 state.map.campaigns=q({campaigns:[open],access_policy:'p',boundary:'b'});state.map.campaign=q(open);
 const {host,unmount}=await render(<CampaignCentre/>);
 state.reject=new Error('Stale: Campaign membership changed since this view was loaded');
 await click(btn(host,'Seal membership'));
 expect(state.sent[state.sent.length-1].body).toEqual({expected_version:3});
 expect(host.textContent).toContain('Reload and review again.');
 state.reject=new Error("Role 'analyst' cannot do this");
 await click(btn(host,'Seal membership'));
 expect(host.textContent).toContain('Not permitted');
 await unmount();
});

it('maturity calendar explains why it is empty instead of inventing forecasts',async()=>{
 const {host,unmount}=await render(<MaturityCalendar/>);
 expect(host.textContent).toContain('no recipe has survived the multiplicity-corrected screen');
 expect(host.querySelector('[data-chart]')).toBeNull();
 await unmount();
});

it('efficiency shows one matched comparison at a time and the evidence gaps',async()=>{
 state.map.efficiency=q({trials:{unique:744,duplicates_avoided:984,passed_screening:0,statuses:{'not supported':600},failure_reasons:{}},
  jobs:{factor_discovery:{label:'Factor discovery',states:{completed:4,failed:2},rates:{completed:.667,failed:.333,cancelled:0,interrupted:0},seconds:1200}},
  storage:{used_bytes:3e7,quota_bytes:4e9,unreferenced_snapshots:0},
  comparisons:[{task:'recession_12m',factor:null,months:333,at:'2026-11-13T11:23:00',models:{logistic:{brier:.139,skill_vs_base_rate:.16,vs_logistic:0,cpu_seconds:.5},neural_bagged:{brier:.151,skill_vs_base_rate:.09,vs_logistic:-.012,cpu_seconds:84.9}}}],
  evidence_gaps:['No recipe has passed the multiplicity-corrected screen, so no shadow candidate exists.'],separation:{development:'Dev.',prospective:'0 public.'},note:'Never ranked together.'});
 const {host,unmount}=await render(<EfficiencyReport/>);
 expect(host.textContent).toContain('Unique trials 744 · identical trials avoided 984 · passed screening 0');
 expect(host.textContent).toContain('No recipe has passed');
 expect(host.querySelectorAll('select option').length).toBe(1);
 expect(host.textContent).toContain('-0.0120');
 await unmount();
});
