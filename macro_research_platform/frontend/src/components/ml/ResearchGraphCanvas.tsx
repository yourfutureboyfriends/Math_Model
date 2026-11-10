import {useEffect,useMemo,useRef,useState} from 'react';
import type {ResearchEdge,ResearchNode} from './researchGraph';
import { fixedDp } from '@/lib/format';

/** The evidence pipeline, left to right (or top to bottom on a narrow pane). */
export const STAGES:{label:string;kinds:string[]}[]=[
 {label:'Sources',kinds:['source']},{label:'Factors',kinds:['factor','feature','paper']},{label:'Specialists',kinds:['module','method']},
 {label:'Shared model',kinds:['model']},{label:'Forecasts',kinds:['forecast']},{label:'Saved outputs',kinds:['observation']},
];
const stageOf=(kind:string)=>Math.max(0,STAGES.findIndex(s=>s.kinds.includes(kind)));
/** Below this width the stages stack vertically so labels stay readable instead of being clipped or shrunk. */
export const WIDE=980;
type Placed=ResearchNode&{x:number;y:number;anchor:'start'|'middle';chars:number};
type Band={label:string;x:number;y:number;w:number;h:number};

/** Lay the nodes out for the pane's width: columns when wide, wrapped bands when narrow. */
export function sceneLayout(nodes:ResearchNode[],width:number){
 const groups=new Map<number,ResearchNode[]>();
 nodes.forEach(n=>{const s=stageOf(n.kind);groups.set(s,[...(groups.get(s)??[]),n]);});
 const used=[...groups.keys()].sort((a,b)=>a-b);
 const placed:Placed[]=[],bands:Band[]=[];
 if(width>=WIDE){
  const label=170,gap=(width-40-label)/Math.max(1,used.length-1),tallest=Math.max(1,...[...groups.values()].map(g=>g.length));
  const height=Math.max(520,tallest*38+90);
  used.forEach((s,i)=>{const rows=groups.get(s)!,x=24+i*gap;bands.push({label:STAGES[s].label,x:x-14,y:0,w:Math.min(gap,label+28),h:height});
   rows.forEach((n,k)=>placed.push({...n,x,y:rows.length<2?height/2:62+k*(height-100)/(rows.length-1),anchor:'start',chars:Math.max(10,Math.floor((Math.min(gap,label+20)-26)/7.4))}));});
  return {width,height,placed,bands,vertical:false};
 }
 const cols=Math.max(2,Math.floor((width-24)/132)),cell=(width-24)/cols,row=50;let y=0;
 used.forEach(s=>{const rows=groups.get(s)!,c=Math.min(cols,rows.length),w=(width-24)/c,lines=Math.ceil(rows.length/c),h=34+lines*row+8;
  bands.push({label:STAGES[s].label,x:6,y,w:width-12,h});
  rows.forEach((n,k)=>placed.push({...n,x:12+w*((k%c)+.5),y:y+40+Math.floor(k/c)*row,anchor:'middle',chars:Math.max(8,Math.floor((Math.min(w,cell*1.6)-10)/6.6))}));
  y+=h+10;});
 return {width,height:Math.max(320,y),placed,bands,vertical:true};
}

/** Explicit SVG scene avoids graph-series merge/layout state corrupting filtered node identities. */
export function ResearchGraphCanvas({nodes,edges,selected,onSelect,colors}:{nodes:ResearchNode[];edges:ResearchEdge[];selected:string|null;onSelect:(id:string)=>void;colors:Record<string,string>}){
 const [zoom,setZoom]=useState(1),[pan,setPan]=useState({x:0,y:0});const drag=useRef<{x:number;y:number;px:number;py:number}|null>(null);
 const box=useRef<HTMLDivElement>(null),[width,setWidth]=useState(1240);
 useEffect(()=>{const el=box.current;if(!el||typeof ResizeObserver==='undefined')return;const ro=new ResizeObserver(([e])=>{const w=Math.round(e.contentRect.width);if(w>0)setWidth(w);});ro.observe(el);return()=>ro.disconnect();},[]);
 const scene=useMemo(()=>{const s=sceneLayout(nodes,width);return {...s,positions:new Map(s.placed.map(n=>[n.id,n]))};},[nodes,width]);
 const adjacent=new Set(edges.filter(e=>e.source===selected||e.target===selected).flatMap(e=>[e.source,e.target]));
 const path=(a:Placed,b:Placed)=>scene.vertical
  ?`M ${a.x} ${a.y} C ${a.x} ${a.y+Math.max(30,(b.y-a.y)/2)}, ${b.x} ${b.y-Math.max(30,(b.y-a.y)/2)}, ${b.x} ${b.y}`
  :`M ${a.x} ${a.y} C ${a.x+Math.max(60,(b.x-a.x)/2)} ${a.y}, ${b.x-Math.max(60,(b.x-a.x)/2)} ${b.y}, ${b.x} ${b.y}`;
 const W=scene.width,H=scene.height;
 return <div>
  <div className="flex flex-wrap items-center gap-2 px-4 py-2 text-xs"><button aria-label="Zoom out research graph" onClick={()=>setZoom(v=>Math.max(.5,v/1.25))} className="ml-btn">−</button><span className="font-mono w-10 text-center">{Math.round(zoom*100)}%</span><button aria-label="Zoom in research graph" onClick={()=>setZoom(v=>Math.min(3,v*1.25))} className="ml-btn">+</button><button onClick={()=>{setZoom(1);setPan({x:0,y:0});}} className="ml-btn">Fit graph</button><span className="text-text-tertiary">Drag to pan · click a node to trace its evidence</span></div>
  <div ref={box} style={{maxHeight:680,overflow:'auto'}}><svg role="group" aria-label="Interactive research evidence graph" viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{display:'block',touchAction:'none',cursor:drag.current?'grabbing':'grab'}}
   onPointerDown={e=>{if((e.target as Element).closest('[data-node]'))return;e.currentTarget.setPointerCapture?.(e.pointerId);drag.current={x:e.clientX,y:e.clientY,px:pan.x,py:pan.y};}}
   onPointerMove={e=>{if(!drag.current)return;const rect=e.currentTarget.getBoundingClientRect(),ratio=Math.max(W/(rect.width||W),H/(rect.height||H));setPan({x:drag.current.px+(e.clientX-drag.current.x)*ratio,y:drag.current.py+(e.clientY-drag.current.y)*ratio});}}
   onPointerUp={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}>
   <defs><filter id="ml-glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
   <g transform={`translate(${pan.x} ${pan.y}) translate(${W/2} ${H/2}) scale(${zoom}) translate(${-W/2} ${-H/2})`}>
    {scene.bands.map((b,i)=><g key={b.label}>
     {scene.vertical?<rect x={b.x} y={b.y} width={b.w} height={b.h} rx={10} fill="var(--surface-2)" opacity={i%2?.35:.6}/>:<rect x={b.x} y={34} width={b.w} height={b.h-44} rx={12} fill="var(--surface-2)" opacity={.35}/>}
     <text x={scene.vertical?b.x+12:b.x+14} y={scene.vertical?b.y+18:22} fontSize={10.5} fontWeight={600} letterSpacing=".12em" fill="var(--text-tertiary)">{b.label.toUpperCase()}</text></g>)}
    {edges.map(e=>{const a=scene.positions.get(e.source),b=scene.positions.get(e.target);if(!a||!b)return null;const related=!selected||adjacent.has(e.source)&&adjacent.has(e.target);const d=path(a,b),stroke=e.observed?'rgb(var(--c-amber))':'rgb(var(--c-blue))',w=e.weight==null?1.4:1.1+3.6*e.weight;
     return <g key={e.id} opacity={related?1:.07}><path d={d} fill="none" stroke={stroke} strokeWidth={w} strokeDasharray={e.observed?undefined:'4 4'} opacity={e.observed?.45:.3}><title>{e.relation.replace(/_/g,' ')}: {e.detail}</title></path>
      {related&&<path d={d} fill="none" stroke={stroke} strokeWidth={w+.8} strokeLinecap="round" className="ml-link-flow" data-observed={e.observed} opacity={.9} pointerEvents="none"/>}</g>;})}
    {[...scene.positions.values()].map(n=>{const active=n.id===selected,visible=!selected||active||adjacent.has(n.id),fill=colors[n.kind]??'rgb(var(--c-blue))',r=active?11:['model','forecast'].includes(n.kind)?9:6.5;
     const raw=n.kind==='observation'?'Raw '+fixedDp(((n.value??0)*100), 1)+'%':n.label,label=raw.length>n.chars?raw.slice(0,n.chars-1)+'…':raw;
     return <g key={n.id} data-node={n.id} role="button" tabIndex={0} aria-label={`Inspect ${n.label}`} onClick={()=>onSelect(n.id)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();onSelect(n.id);}}} style={{cursor:'pointer',opacity:visible?1:.25,transition:'opacity .2s'}}><title>{n.label}: {n.detail}</title>
      {(active||['model','forecast'].includes(n.kind))&&<circle cx={n.x} cy={n.y} r={r} fill="none" stroke={fill} strokeWidth={2} className="ml-node-halo" pointerEvents="none"/>}
      <circle cx={n.x} cy={n.y} r={r} fill={fill} stroke={active?'var(--text-primary)':'var(--surface-1)'} strokeWidth={active?2.5:2} filter="url(#ml-glow)"/>
      {scene.vertical&&<rect x={n.x-label.length*3.1-5} y={n.y+r+3} width={label.length*6.2+10} height={16} rx={5} fill="var(--surface-1)" opacity={.92} pointerEvents="none"/>}
      <text x={scene.vertical?n.x:n.x+r+7} y={scene.vertical?n.y+r+14:n.y+4.5} textAnchor={n.anchor} fontSize={scene.vertical?11:12.5} fontWeight={active?600:400} fill="var(--text-primary)" stroke="var(--surface-1)" strokeWidth={4} strokeLinejoin="round" paintOrder="stroke">{label}</text></g>;})}
   </g>
  </svg></div>
 </div>;
}
