import { useId, useRef, useState } from 'react';
import { Activity, Brain, Briefcase, FlaskConical, Globe2, Search, X } from 'lucide-react';
import { useContentDensity } from '@/lib/contentDensity';
import { useReadingMode } from '@/lib/readingMode';
import type { HubMode } from '@/lib/hubMode';

const AREAS={
  macro:{title:'Macro research',description:'Economy, regimes, curves & forecasts.',workflow:'State → Signals → Forecasts',icon:Globe2},
  trading:{title:'Trading desk',description:'Ideas, risk limits, blotter & positions.',workflow:'Ideas → Risk → Positions',icon:Activity},
  quant:{title:'Quant research',description:'Strategies, backtests & model validation.',workflow:'Build → Backtest → Validate',icon:FlaskConical},
  markets:{title:'Markets',description:'Global instruments, macro desk & valuations.',workflow:'Explore → Price → Compare',icon:Globe2},
  ml:{title:'Machine learning',description:'Walk-forward champions, 3D neural nets & promotion gates.',workflow:'Forecast → Explain → Promote',icon:Brain},
  pe:{title:'Private equity',description:'Direct sourcing, fund selection & buyout underwriting.',workflow:'Source → Underwrite → Review',icon:Briefcase},
};

export type WorkspaceDestination={id:string;label:string;group?:string};

/** `title` / `description` name the current page when an area is a set of distinct tools (PE); otherwise the area's own. */
export function WorkspaceHeader({area,context,items,onPick,visibleCount,title,description}:{area:HubMode;context?:string;items:WorkspaceDestination[];onPick:(id:string)=>void;visibleCount?:number;title?:string;description?:string}){
 const info=AREAS[area],Icon=info.icon,{density,setDensity}=useContentDensity(),{readingMode,setReadingMode}=useReadingMode();
 const [query,setQuery]=useState(''); const searchId=useId(),searchInput=useRef<HTMLInputElement>(null);
 const matches=query.trim()?items.filter(p=>`${p.label} ${p.group??''} ${p.id}`.toLowerCase().includes(query.trim().toLowerCase())).slice(0,8):[];
 const pick=(id:string)=>{setQuery('');onPick(id);};
 const quickItems=items.slice(0,6);
 return (
  <header className="workspace-hero" data-area={area}>
   <div className="workspace-hero-intro">
    <span className="workspace-emblem"><Icon size={21}/></span>
    <div className="min-w-0">
     <div className="workspace-eyebrow">{area.toUpperCase()} / {context??'WORKSPACE'}</div>
     <h1>{title??info.title}</h1>
     <p title={description??info.description}>{description??info.description}</p>
    </div>
    <span className="workspace-view-count">{visibleCount!=null?`${visibleCount} in view · `:''}{items.length} {area==='pe'||area==='ml'?'tools':'panels'}</span>
   </div>
   <div className="workspace-hero-tools">
    <span className="workspace-workflow">{info.workflow}</span>
    <div className="workspace-search">
     <Search size={13} aria-hidden="true"/>
     <input ref={searchInput} aria-controls={query ? searchId : undefined} autoComplete="off" aria-label={`Find a ${area==='pe'||area==='ml'?area.toUpperCase():area} page`} placeholder={`Quick find ${area==='pe'||area==='ml'?`${area.toUpperCase()} tool`:`${area} panel`}…`} value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&matches[0])pick(matches[0].id);if(e.key==='Escape'){e.stopPropagation();setQuery('');}}}/>
     {query&&<button type="button" className="workspace-search-clear" aria-label="Clear page search" onClick={()=>{setQuery('');searchInput.current?.focus();}}><X size={13} aria-hidden="true"/></button>}
     {query&&<div id={searchId} className="workspace-search-results" role="region" aria-label="Matching pages">{matches.length?matches.map(p=><button type="button" key={p.id} onClick={()=>pick(p.id)}><span>{p.label}</span><small>{p.group}</small></button>):<p role="status">No matching page.</p>}</div>}
    </div>
    <div className="workspace-reading-toggle" role="group" aria-label="Text detail level">
     {(['brief','detailed'] as const).map(m=><button type="button" key={m} aria-pressed={m===readingMode} onClick={()=>setReadingMode(m)} title={m==='brief'?'Clean 1-line summaries with expandable notes':'Show all full methodology paragraphs'}>{m==='brief'?'Brief':'Detailed'}</button>)}
    </div>
    <div className="workspace-density" role="group" aria-label="Content density">
     {(['compact','comfortable'] as const).map(d=><button type="button" key={d} aria-pressed={d===density} onClick={()=>setDensity(d)}>{d==='compact'?'Compact':'Comfortable'}</button>)}
    </div>
   </div>
   {quickItems.length>1&&(
    <div className="workspace-quick-jumps" aria-label="Quick jump destinations">
     <span className="workspace-quick-label">Jump to:</span>
     {quickItems.map(p=>(
      <button type="button" key={p.id} className="workspace-jump-chip" onClick={()=>pick(p.id)}>
       <span>{p.label}</span>
       {p.group&&<small>{p.group}</small>}
      </button>
     ))}
    </div>
   )}
  </header>
 );
}
