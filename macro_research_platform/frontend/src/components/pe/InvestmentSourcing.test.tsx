import {act} from 'react';import {createRoot} from 'react-dom/client';import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {InvestmentSourcing} from './InvestmentSourcing';
vi.mock('@/context/AuthContext',()=>({useAuth:()=>({user:{username:'sourcing-test'}})}));
vi.mock('@/context/AuthContext.lib', ()=>({useAuth:()=>({user:{username:'sourcing-test'}})}));
const state=vi.hoisted(()=>({post:vi.fn(),feeds:{} as Record<string,unknown>}));
vi.mock('../markets/shared',()=>({useJSON:(url:string)=>({data:state.feeds[url]??null,loading:false,error:null,retry:vi.fn()})}));
vi.mock('../markets/useSort', ()=>({useJSON:(url:string)=>({data:state.feeds[url]??null,loading:false,error:null,retry:vi.fn()})}));
vi.mock('../markets/shared.lib', ()=>({useJSON:(url:string)=>({data:state.feeds[url]??null,loading:false,error:null,retry:vi.fn()})}));
vi.mock('./peShared',async load=>({...await load<typeof import('./peShared')>(),api:(...a:unknown[])=>state.post(...a) as Promise<unknown>}));
vi.mock('./peShared.lib', async load=>({...await load<typeof import('./peShared.lib')>(),api:(...a:unknown[])=>String(a[0]).includes('/pe/registry/')?Promise.resolve({note:'',categories:{private_evidence:'Private'},regions:{},countries:[],providers:[]}):state.post(...a) as Promise<unknown>}));
let host:HTMLDivElement,root:ReturnType<typeof createRoot>;
beforeEach(()=>{vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);state.post.mockReset();state.feeds={'/api/v1/pe/sourcing/catalogue':{fields:{company:[['investment','New primary equity','money']],fund:[],property:[]},checks:{company:[],fund:[],property:[]},stages:['Research','Diligence'],markets:[],sources:[],fund_seeds:[],methodology:[]},'/api/v1/pe/opportunities?kind=company':{opportunities:[]}};host=document.createElement('div');document.body.append(host);root=createRoot(host);});
afterEach(()=>{act(()=>root.unmount());host.remove();vi.unstubAllGlobals();});
it('keeps missing inputs blank and does not fabricate discovery results',async()=>{await act(async()=>root.render(<InvestmentSourcing kind="company"/>));expect(host.textContent).toContain('No opportunities saved');expect(state.post).not.toHaveBeenCalled();expect((Array.from(host.querySelectorAll('button')).find(b=>b.textContent==='Save to shortlist') as HTMLButtonElement).disabled).toBe(true);expect(Array.from(host.querySelectorAll('input')).find(e=>e.inputMode==='decimal'&&e.placeholder!=='Optional')?.value).toBe('');});
it('calculates entered case without saving and displays missing evidence',async()=>{state.post.mockResolvedValue({status:'Incomplete inputs',missing:['investment'],metrics:{},warnings:[],total_checks:6,reviewed:0});await act(async()=>root.render(<InvestmentSourcing kind="company"/>));await act(async()=>{Array.from(host.querySelectorAll('button')).find(b=>b.textContent==='Calculate screen')!.click();});expect(state.post).toHaveBeenCalledTimes(1);expect(state.post.mock.calls[0][0]).toBe('/api/v1/pe/opportunities/analyse');expect(host.textContent).toContain('Missing inputs: New primary equity');});
it('does not carry a company case into property analysis',async()=>{await act(async()=>root.render(<InvestmentSourcing kind="company"/>));await act(async()=>root.render(<InvestmentSourcing kind="property"/>));expect(host.textContent).toContain('Screen houses, commercial assets');expect(host.textContent).not.toContain('Find listed candidates');expect(host.textContent).toContain('Live global inventory');});
it('retains unsaved case edits when switching between sourcing pages',async()=>{await act(async()=>root.render(<InvestmentSourcing kind="company"/>));const field=host.querySelector('[aria-label="Opportunity name"]') as HTMLInputElement;await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(field,'Retained company case');field.dispatchEvent(new Event('input',{bubbles:true}));});await act(async()=>root.render(<InvestmentSourcing kind="fund"/>));expect((host.querySelector('[aria-label="Opportunity name"]') as HTMLInputElement).value).toBe('');await act(async()=>root.render(<InvestmentSourcing kind="company"/>));expect((host.querySelector('[aria-label="Opportunity name"]') as HTMLInputElement).value).toBe('Retained company case');});

it('reopening a saved private company in the LBO hands over identity, currency and its sourced figures only',async()=>{
 const saved={id:7,version:2,kind:'company',name:'SOLAR',subtype:'growth',country:'FR',sector:'NAF rév.2 56.10C',currency:'EUR',stage:'Research',source_url:'https://annuaire-entreprises.data.gouv.fr/entreprise/019666820',as_of:null,nav_date:null,notes:'',checks:[],
  values:{revenue:12000},value_sources:{revenue:{basis:'analyst_assumption',source:'management call'}},identity:{jurisdiction:'FR',registry:'fr_sirene',number:'019666820',key:'FR:fr_sirene:019666820'},
  registry_evidence:[{retrieved_at:'2026-11-14T13:39:00+00:00',financials:[{metric:'revenue',value:8858,currency:'EUR',units:'currency units',period:'FY 2017',kind:'filed_financial_statements',source:"Recherche d'entreprises"}]}],
  deal_status:'identified',deal_evidence:[],listing_class:'private_registry',deal_label:'Identified company',evidence_checklist:[],analysis:{status:'Incomplete inputs',missing:['ebitda'],metrics:{},warnings:[]}};
 state.feeds['/api/v1/pe/opportunities?kind=company']={opportunities:[saved]};vi.stubGlobal('confirm',()=>true);
 await act(async()=>root.render(<InvestmentSourcing kind="company"/>));
 await act(async()=>{Array.from(host.querySelectorAll('button')).find(b=>b.textContent==='Open')!.click();});
 await act(async()=>{Array.from(host.querySelectorAll('button')).find(b=>b.textContent?.startsWith('Model a buyout'))!.click();});
 const p=JSON.parse(sessionStorage.getItem('pe_pending_private')!);
 expect(p.identity).toEqual({jurisdiction:'FR',registry:'fr_sirene',number:'019666820',key:'FR:fr_sirene:019666820'});
 expect(p.currency).toBe('EUR');expect(p.revenue).toBe(12000);expect(p.ebitda).toBeNull();
 expect(p.value_sources.revenue.basis).toBe('analyst_assumption');expect(p.financial_evidence[0].period).toBe('FY 2017');
 expect(JSON.stringify(p)).not.toMatch(/symbol|premium|market_cap|"price"/);
 sessionStorage.clear();
});
