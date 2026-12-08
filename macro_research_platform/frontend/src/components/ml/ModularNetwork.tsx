import {useState} from 'react';
import {Panel} from './ui/Controls';
import {useDeepStatusQ} from './api';
import { fixedDp } from '@/lib/format';
const LABELS:Record<string,string>={options_market:'Option market volatility',release_surprises:'Release surprises',stock_screen:'Stock idea breadth',valuation_breadth:'Valuation signals',transport_activity:'Observed air traffic',financial_stress:'Financial stress',credit_cycle:'Credit cycle',liquidity:'Liquidity',expectations:'Rate expectations',global_trade:'Global trade',labour_housing:'Labour & housing',rates_credit:'Rates & credit',real_economy:'Real economy',market_prices:'Market prices',macro_factors:'Macro factors',news:'News & missing flags',other_core:'Other inputs',combined_inputs:'Combined inputs'};
export function ModularNetwork(){
 const q=useDeepStatusQ();const d=q.data;const [selected,setSelected]=useState<string|null>(null);
 if(!d)return <Panel title="Modular sequence network"><p role="status">{q.isError?'Network metadata unavailable. Retry when the backend is reachable.':'Loading network metadata…'}</p><button className="ml-btn" onClick={()=>q.refetch()}>Refresh metadata</button></Panel>;
 const modular=d.configured?.architecture==='modular';
 const measured=d.modules??{};const observed=Object.keys(measured).length>0;
 const actualModules=modular?measured:{combined_inputs:Object.values(measured).flat()};
 const names=observed?Object.keys(actualModules):[];
 const modules:string[]=observed?names:modular?(d.configured_modules??['rates_credit','real_economy','market_prices','macro_factors','news']):['combined_inputs'];
 const routing=modular?(d.routing??[]):[];const reports=d.training_reports??[];
 const info=selected??modules[0];
 return <Panel title={modular?'Modular sequence network':'Shared sequence reference'} sub="Architecture and completed training metadata. This diagram does not simulate GRU activations or recompute forecasts in the browser.">
 <div className="flex flex-wrap items-center gap-2 text-xs mb-4 font-mono">
  <span className="stage-3d-hud-chip text-text-primary">{d.configured.profile}</span>
  <span className="stage-3d-hud-chip">{d.configured.hidden} units × {d.configured.layers} recurrent layers</span>
  <span className="stage-3d-hud-chip">{d.configured.attention_heads} attention heads</span>
  <span className="stage-3d-hud-chip">Version {d.fingerprint}</span>
  <span role="status" className="stage-3d-hud-chip border-bloomberg/40 text-bloomberg"><span className="fx-beacon fx-beacon-cyan" aria-hidden="true"/>{d.training?'Training in background':observed?'Completed model metadata':'Awaiting completed model metadata'}</span>
 </div>
 <div className="stage-3d-shell overflow-x-auto p-4" aria-label="Sequence model architecture">
  <div className="grid grid-cols-[200px_28px_170px_28px_175px_28px_180px] gap-2 items-center min-w-[840px]">
   <div className="space-y-2"><p className="text-[10px] font-mono uppercase tracking-wider text-bloomberg">{modular?'Specialist encoders':'Input representation'}</p>{modules.map(name=>{const share=routing.length?routing.reduce((sum:number,r)=>sum+(r[name]??0),0)/routing.length:null;return <button key={name} className={`block w-full text-left border rounded-lg p-3 text-xs transition-all backdrop-blur-sm ${info===name?'border-bloomberg bg-bloomberg/10 shadow-[0_0_18px_-6px_rgb(var(--c-bloomberg)/0.6)]':'border-border bg-surface-1/80 hover:border-bloomberg/50'}`} onClick={()=>setSelected(name)} aria-pressed={info===name}><span className="font-semibold text-text-primary">{LABELS[name]??name}</span><span className="block text-[11px] font-mono text-text-tertiary mt-1">{observed?`${actualModules[name].length} transformed inputs`:'Configured module'}{share==null?'':` · ${fixedDp((share*100), 1)}% routing`}</span>{share!=null&&<span className="block h-1 mt-2 rounded-full bg-surface-3 overflow-hidden"><span className="block h-full rounded-full bg-gradient-to-r from-[#38bdf8] to-bloomberg" style={{width:`${Math.min(100,share*100)}%`}}/></span>}</button>;})}</div>
   <div className="flex items-center justify-center text-[#38bdf8] font-mono text-sm" aria-hidden>━━▸</div>
   <div className="border border-[#38bdf8]/35 bg-surface-1/80 backdrop-blur-sm rounded-lg p-3.5 text-xs shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"><div className="text-[10px] font-mono uppercase tracking-wider text-[#38bdf8] mb-1">Stage 2</div><b className="text-text-primary">{modular?'Routing + fusion':'Shared input'}</b><p className="text-text-secondary mt-2 leading-relaxed">{modular?'Softmax-weighted summary plus all specialist representations.':'Standardized core, factor and news inputs.'}</p></div>
   <div className="flex items-center justify-center text-[#a855f7] font-mono text-sm" aria-hidden>━━▸</div>
   <div className="border border-[#a855f7]/35 bg-surface-1/80 backdrop-blur-sm rounded-lg p-3.5 text-xs shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"><div className="text-[10px] font-mono uppercase tracking-wider text-[#a855f7] mb-1">Stage 3</div><b className="text-text-primary">Historical memory</b><p className="text-text-secondary mt-2 leading-relaxed">24 monthly observations → stacked GRU{d.configured.attention_heads>0?' → temporal attention':''} → normalization</p></div>
   <div className="flex items-center justify-center text-bloomberg font-mono text-sm" aria-hidden>━━▸</div>
   <div className="border border-bloomberg/45 bg-surface-1/85 backdrop-blur-sm rounded-lg p-3.5 text-xs shadow-[0_0_24px_-12px_rgb(var(--c-bloomberg)/0.55)]"><div className="text-[10px] font-mono uppercase tracking-wider text-bloomberg mb-1">Stage 4</div><b className="text-text-primary">{modular?'Separate task heads':'Shared output layer'}</b><p className="text-text-secondary mt-2 leading-relaxed">Recession · equity drawdown · yields · inflation · oil · unemployment</p></div>
  </div>
 </div>
 <div className="grid sm:grid-cols-2 gap-4 mt-4 text-xs"><div><b>{LABELS[info]??info}</b><p className="text-text-secondary mt-2">{observed?`${actualModules[info]?.length??0} features enter this module.`:'Feature counts and learned routing will appear after a model completes.'} Routing weights describe internal combination, not causal importance or portfolio weights.</p></div><div><b>Training evidence</b><p className="text-text-secondary mt-2">{reports.length?`${reports.length} completed seeds · ${reports[0].parameters?.toLocaleString()} parameters per seed`:'No completed training report for this version yet.'}</p><p className="text-text-tertiary mt-2">The interactive shallow model has separate exported weights and controls. Rebuilding this model does not block that view.</p></div></div>
 {d.continual?.observation?.terminal_coverage && <details className="mt-3 text-xs"><summary>Terminal input coverage at last learning check</summary>
 <table className="w-full text-left"><thead><tr><th>Series</th><th>Months observed</th></tr></thead><tbody>{Object.entries(d.continual.observation.terminal_coverage).map(([key,count])=><tr key={key}><td>{key.replace(/_/g,' ')}</td><td>{count}</td></tr>)}</tbody></table></details>}
 {d.error&&<p role="alert" className="text-xs text-red mt-3">{d.error}</p>}
 </Panel>;
}
