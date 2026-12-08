import { exportObservations } from '../markets/trackerAnalysis';
import { MODULE_NAMES, TASK_NAMES } from './liveFlow';
import {useEffect,useMemo,useState} from 'react';
import { Box, Layers } from 'lucide-react';
import {
  type NeuralEdge3D,
  NeuralGraph3D,
  type NeuralLayer3D,
  type NeuralNode3D,
} from '@/components/charts/Neural3D';
import {Panel,RangeSlider,Segmented} from './ui/Controls';
import {EChart} from './ui/EChart';
import {axisStyle,chartTheme} from './ui/chartHelpers';
import {flowPoint,measuredFlowOption} from './liveFlow';
import {refreshLiveState,useLiveStateQ} from './api';
import {useStreamedPayload} from '@/store/mlStreamStore';
import { fixedDp } from '@/lib/format';
import type { DeepLiveResponse, TrainingProgress } from '@/types/ml';
import { VERDICT_TEXT, rankedEffects, verdict } from './deepEvidence';
const number=(v:unknown,d=3)=>typeof v==='number'&&Number.isFinite(v)?fixedDp(v, d):'—';
export function LiveModularFlow(){
 // Prefer the pushed frame over the poll. The deep_live channel samples api.ml.live.status, the same
 // function the REST route returns; it reads trace/training JSON off disk and the in-process job
 // dict, so running it in a worker thread rather than on the event loop cannot change the value.
 const streamed=useStreamedPayload<DeepLiveResponse>('deep_live'),live=streamed!==undefined;
 const q=useLiveStateQ(live),d=streamed??q.data,trace=d?.trace;
 const [focusModule,setFocusModule]=useState('');
 const [effectTask,setEffectTask]=useState(0);
 const [expanded,setExpanded]=useState(false);
 const [canvasMode,setCanvasMode]=useState<'3d'|'2d'>('3d');
 const canvasHeight=expanded?680:500;
 const [speed,setSpeed]=useState(1),[inspection,setInspection]=useState(''),[reference,setReference]=useState<{month:string;probabilities:(number|null)[];identity:string}|null>(null);
 const [seed,setSeed]=useState(0),[step,setStep]=useState(23),[playing,setPlaying]=useState(false),[follow,setFollow]=useState(true),[error,setError]=useState('');
 // While the stream is delivering, the broadcaster already kicks api.ml.live.request_refresh once a
 // minute for as long as any socket is subscribed, so this timer would be a second request for the
 // same work. request_refresh coalesces under a lock to one bounded subprocess a minute, so the two
 // never double-spawned — the redundancy is the request, not the subprocess. The polled fallback is
 // the one case where nothing else asks for a new measurement, so that is the only case still timed.
 useEffect(()=>{if(live)return;let active=true;const update=()=>refreshLiveState().catch(e=>{if(active)setError(String(e.message));});void update();const timer=setInterval(update,60000);return()=>{active=false;clearInterval(timer);};},[live]);
 useEffect(()=>{if(trace){setSeed(v=>Math.min(v,trace.seeds.length-1));if(follow)setStep(trace.months.length-1);else setStep(v=>Math.min(v,trace.months.length-1));}},[trace?.input_digest,trace?.trained_at,follow]); // eslint-disable-line react-hooks/exhaustive-deps -- keyed on the trace's identity (inputs digest / training time)
 useEffect(()=>{if(!playing||!trace)return;const timer=setInterval(()=>setStep(v=>{if(v>=trace.months.length-1){setPlaying(false);return v;}return v+1;}),650/speed);return()=>clearInterval(timer);},[playing,trace?.input_digest,speed]); // eslint-disable-line react-hooks/exhaustive-deps -- keyed on the trace's identity (inputs digest / training time)
 const [theme,setTheme]=useState(()=>chartTheme());
 const measurement=trace?.seeds?.[seed],at=Math.min(step,(trace?.months?.length??1)-1);
 const [motion,setMotion]=useState(true),[reduced,setReduced]=useState(false);
 useEffect(()=>{const media=window.matchMedia?.('(prefers-reduced-motion: reduce)');const update=()=>{setReduced(!!media?.matches||document.documentElement.classList.contains('terminal-reduce-motion'));setTheme(chartTheme());};update();media?.addEventListener('change',update);const observer=new MutationObserver(update);observer.observe(document.documentElement,{attributes:true,attributeFilter:['class']});return()=>{media?.removeEventListener('change',update);observer.disconnect();};},[]);
 const moving=motion&&!reduced;
 useEffect(()=>setInspection(''),[seed,trace?.input_digest,trace?.trained_at]);
 useEffect(()=>{const stop=()=>{if(document.visibilityState==='hidden')setPlaying(false);};document.addEventListener('visibilitychange',stop);return()=>document.removeEventListener('visibilitychange',stop);},[]);
 const seek=(value:number)=>{if(!trace)return;setPlaying(false);setFollow(false);setStep(Math.max(0,Math.min(trace.months.length-1,value)));};
 const identity=String(trace?.trained_at)+':'+String(trace?.input_digest)+':'+seed;
 const graph=useMemo(()=>measurement&&trace?measuredFlowOption(measurement,trace,at,theme,moving,focusModule):null,[measurement,at,trace?.trained_at,trace?.input_digest,theme,moving,focusModule]); // eslint-disable-line react-hooks/exhaustive-deps -- keyed on the trace's identity (training time / inputs digest)

 // Build 5-stage 3D Holographic Deep Architecture directly from live measured checkpoint tensors
 const modular3D = useMemo(() => {
  if (!measurement || !trace) return null;
  const layers: NeuralLayer3D[] = [
   { id: 'spec', label: 'Specialists', x: -1.12, accent: 'cyan' },
   { id: 'fuse', label: 'Softmax Fusion', x: -0.56, accent: 'emerald' },
   { id: 'gru', label: 'GRU Memory', x: 0.0, accent: 'violet' },
   { id: 'attn', label: 'Attention', x: 0.56, accent: 'amber' },
   { id: 'heads', label: 'Task Heads', x: 1.12, accent: 'coral' },
  ];
  const nodes: NeuralNode3D[] = [];
  const edges: NeuralEdge3D[] = [];

  const mods = measurement.modules;
  const routeRow = measurement.routing[at] ?? [];
  const rmsRow = measurement.module_rms?.[at] ?? [];
  mods.forEach((m, i) => {
   const w = routeRow[i] ?? 0;
   const rms = rmsRow[i] ?? 0.25;
   const frac = mods.length > 1 ? i / (mods.length - 1) : 0.5;
   const focused = !focusModule || focusModule === m;
   nodes.push({
    id: `spec-${m}`,
    layerId: 'spec',
    label: MODULE_NAMES[m] ?? m,
    pos: { x: -1.12, y: 0.62 - frac * 1.24, z: Math.sin((frac - 0.5) * Math.PI) * 0.24 },
    activation: focused ? w : w * 0.25,
    size: 0.85 + w * 1.1,
    tone: focused ? 'pos' : 'neutral',
    badge: `${fixedDp(w * 100, 1)}%`,
    detail: `Specialist: ${MODULE_NAMES[m] ?? m}\nMeasured routing share: ${fixedDp(w * 100, 1)}%\nRepresentation RMS: ${fixedDp(rms, 3)}`,
   });
   edges.push({
    from: `spec-${m}`,
    to: 'fuse-core',
    signal: focused ? w : w * 0.12,
    weight: Math.max(0.15, w),
    kind: 'flow',
   });
  });

  // Fusion hub
  const memRms = measurement.memory_rms?.[at] ?? 0.5;
  nodes.push({
   id: 'fuse-core',
   layerId: 'fuse',
   label: 'Routing Gate',
   pos: { x: -0.56, y: 0, z: 0 },
   activation: Math.min(1, memRms),
   size: 1.35,
   tone: 'pos',
   detail: `Softmax routing & specialist fusion\nActive specialists: ${mods.length}\nMemory RMS: ${fixedDp(memRms, 3)}`,
  });

  // GRU hidden memory lattice (up to 12 measured units in a 3D 4×3 grid)
  const hidRow = (measurement.hidden[at] ?? []).slice(0, 12);
  const cols = hidRow.length > 4 ? 3 : Math.max(1, hidRow.length);
  const rows = Math.max(1, Math.ceil(hidRow.length / cols));
  hidRow.forEach((v, idx) => {
   const c = idx % cols;
   const r = Math.floor(idx / cols);
   const y = rows > 1 ? 0.52 - (r / (rows - 1)) * 1.04 : 0;
   const z = cols > 1 ? -0.36 + (c / (cols - 1)) * 0.72 : 0;
   nodes.push({
    id: `gru-${idx}`,
    layerId: 'gru',
    label: `GRU h${idx + 1}`,
    pos: { x: 0.0, y, z },
    activation: Math.tanh(v),
    size: 0.78 + Math.min(0.45, Math.abs(v) * 0.5),
    tone: v >= 0 ? 'pos' : 'neg',
    detail: `Measured GRU hidden unit h${idx + 1}\nState value: ${fixedDp(v, 3)}\nMonth: ${trace.months[at]}`,
   });
   edges.push({ from: 'fuse-core', to: `gru-${idx}`, signal: v, weight: Math.max(0.15, Math.abs(v)), kind: 'flow' });
  });

  // Temporal attention ring (top 6 recent prefix steps)
  const attnFull = measurement.attention[at] ?? [];
  const startIdx = Math.max(0, attnFull.length - 6);
  const attnSlice = attnFull.slice(startIdx);
  const attnIds: string[] = [];
  if (attnSlice.length > 0) {
   attnSlice.forEach((aw, i) => {
    const mLabel = trace.months[startIdx + i] ?? `t-${attnSlice.length - i}`;
    const frac = attnSlice.length > 1 ? i / (attnSlice.length - 1) : 0.5;
    const id = `attn-${i}`;
    attnIds.push(id);
    nodes.push({
     id,
     layerId: 'attn',
     label: `Attn ${mLabel}`,
     pos: { x: 0.56, y: 0.54 - frac * 1.08, z: Math.cos(frac * Math.PI) * 0.24 },
     activation: aw,
     size: 0.8 + aw * 1.4,
     tone: 'attn',
     badge: aw >= 0.12 ? `${fixedDp(aw * 100, 0)}%` : undefined,
     detail: `Temporal attention on ${mLabel}\nWeight: ${fixedDp(aw * 100, 1)}% of prefix attention`,
    });
    // Connect representative GRU units into attention ring
    hidRow.slice(0, 4).forEach((hv, j) => {
     edges.push({ from: `gru-${j}`, to: id, signal: aw * (hv >= 0 ? 1 : -1), weight: Math.max(0.12, aw), kind: 'attention' });
    });
   });
  } else {
   attnIds.push('attn-pass');
   nodes.push({
    id: 'attn-pass',
    layerId: 'attn',
    label: 'Last State',
    pos: { x: 0.56, y: 0, z: 0 },
    activation: 0.6,
    size: 1.0,
    tone: 'attn',
    detail: 'Temporal attention disabled — passing final GRU memory state directly to task heads.',
   });
   hidRow.slice(0, 4).forEach((hv, j) => {
    edges.push({ from: `gru-${j}`, to: 'attn-pass', signal: hv, weight: Math.abs(hv) + 0.2, kind: 'attention' });
   });
  }

  // Task head output orbs
  const probs = measurement.probabilities[at] ?? [];
  trace.tasks.forEach((tk, i) => {
   const pv = probs[i] ?? 0;
   const frac = trace.tasks.length > 1 ? i / (trace.tasks.length - 1) : 0.5;
   const id = `head-${tk}`;
   nodes.push({
    id,
    layerId: 'heads',
    label: TASK_NAMES[tk] ?? tk,
    pos: { x: 1.12, y: 0.6 - frac * 1.2, z: Math.sin((frac - 0.5) * Math.PI) * 0.2 },
    activation: pv,
    size: 1.1 + pv * 0.7,
    tone: 'output',
    badge: `${fixedDp(pv * 100, 1)}%`,
    detail: `Task head: ${TASK_NAMES[tk] ?? tk}\nRaw measured probability: ${fixedDp(pv * 100, 1)}%\nMonth: ${trace.months[at]}`,
   });
   attnIds.forEach((aid, ai) => {
    const aw = attnSlice[ai] ?? 0.5;
    edges.push({ from: aid, to: id, signal: pv * aw, weight: Math.max(0.15, pv), kind: 'flow' });
   });
  });

  return { layers, nodes, edges };
 }, [at, focusModule, measurement, trace]);
 const training=d?.training,preview=d?.preview_training;
 const progress=[['Full research training',training],['Inspection checkpoint',preview]].filter(([,p])=>p) as [string,TrainingProgress][];
 return <Panel className="ml-signal-panel" title="Live modular signal flow" sub="Measured states from an actual saved checkpoint. Moving signals connect specialists, sequence memory, attention and task outputs. Measurements control line strength and node brightness; motion illustrates flow.">
  <div className="flex flex-wrap items-center gap-3 text-xs mb-3"><span role="status">{d?.job?.running?'Refreshing measured states':trace?'Measured checkpoint available':'Preparing first measured checkpoint'}</span><button className="ml-btn" disabled={d?.job?.running} onClick={()=>{setError('');void refreshLiveState().catch(e=>setError(e.message));}}>Refresh inputs</button>{trace&&<span>{trace.purpose==='inspection_preview'?'Bounded inspection preview · not a served model':'Full research checkpoint · promotion gates still apply'}</span>}</div>
  {d?.evidence&&Object.keys(d.evidence.tasks).length>0&&<div className="border border-border rounded p-3 mb-3 text-xs" aria-label="Deep model track record">
   <b>How much to trust this network · walk-forward record</b>
   <div className="overflow-x-auto mt-2"><table className="w-full"><thead><tr className="text-text-tertiary text-left"><th className="pr-2 font-normal">Task</th><th className="px-2 font-normal text-right">Deep skill · AUC</th><th className="px-2 font-normal text-right">Best other model</th><th className="px-2 font-normal text-right">Rank</th><th className="pl-2 font-normal">Verdict</th></tr></thead>
   <tbody>{Object.entries(d.evidence.tasks).map(([task,e])=>{const v=verdict(e);return <tr key={task} className="border-t border-border-subtle"><td className="pr-2 py-0.5">{TASK_NAMES[task]??task}</td><td className="px-2 text-right font-mono">{number(e.deep.skill,3)} · {number(e.deep.auc,2)}</td><td className="px-2 text-right font-mono" title={e.best?.name}>{e.best?`${number(e.best.skill,3)} · ${number(e.best.auc,2)}`:'—'}</td><td className="px-2 text-right font-mono">{e.rank}/{e.of}</td><td className={`pl-2 ${v==='leads'?'text-green':v==='trails'?'text-red':v==='close'?'text-amber':'text-text-tertiary'}`} title={e.best?`Best: ${e.best.name}`:undefined}>{VERDICT_TEXT[v]}</td></tr>;})}</tbody></table></div>
   <p className="text-[10px] text-text-tertiary mt-1">{d.evidence.basis} The animation shows what the network computes, not that it is right.</p>
  </div>}
  {progress.length>0&&<div className="grid sm:grid-cols-2 gap-2 mb-3">{progress.map(([label,p])=><div className="border border-border rounded-lg p-3 text-xs" key={label}><b>{label}</b><p className="mt-1">{p.stage?.replace(/_/g,' ')} · {p.message??''}</p>{p.epoch!=null&&<p>Seed {(p.seed as number)+1} · epoch {p.epoch} · validation loss {number(p.validation_loss,4)}</p>}<p className="text-text-tertiary mt-1">Updated {p.updated_at}</p></div>)}</div>}
  {!trace&&<p role="status" className="text-xs text-text-secondary">Waiting for measured model states. The architecture view remains available while the isolated worker reads data and fits an inspection checkpoint.</p>}
  {trace&&measurement&&<>
   <p className="text-xs text-text-secondary mb-3">Inputs through {trace.as_of} · inferred {trace.inferred_at} · {trace.inputs_changed?'new input values':'input values unchanged'} · trained {trace.trained_at}</p>
   <div className="ml-playback-controls"><Segmented label="Measured seed" value={String(seed)} onChange={v=>setSeed(Number(v))} options={trace.seeds.map((_,i)=>({value:String(i),label:`Seed ${i+1}`}))}/><button className="ml-btn" onClick={()=>{setFollow(false);if(at>=trace.months.length-1)setStep(0);setPlaying(v=>!v);}}>{playing?'Pause measured replay':'Replay measured sequence'}</button><button className="ml-btn" onClick={()=>{setPlaying(false);setFollow(true);setStep(trace.months.length-1);}}>Follow latest</button><button className="ml-btn" disabled={reduced} onClick={()=>setMotion(v=>!v)}>{reduced?'Reduced motion enabled':motion?'Pause signal motion':'Resume signal motion'}</button><span className="font-mono text-xs">{trace.months[at]}{follow?' · latest':' · prefix replay'}</span></div>
   <div className="ml-analysis-controls"><button className="ml-btn" disabled={at===0} onClick={()=>seek(at-1)}>Previous month</button><button className="ml-btn" disabled={at>=trace.months.length-1} onClick={()=>seek(at+1)}>Next month</button><label>Focus specialist <select aria-label="Focus measured specialist" className="ml-btn" value={focusModule} onChange={e=>setFocusModule(e.target.value)}><option value="">All specialists</option>{measurement.modules.map((name:string)=><option key={name} value={name}>{MODULE_NAMES[name]??name}</option>)}</select></label><label>Replay speed <select aria-label="Measured replay speed" className="ml-btn" value={speed} onChange={e=>setSpeed(Number(e.target.value))}>{[.5,1,2,4].map(v=><option key={v} value={v}>{v}×</option>)}</select></label><label>Jump to month <select aria-label="Jump to measured month" className="ml-btn" value={at} onChange={e=>seek(Number(e.target.value))}>{trace.months.map((m:string,i:number)=><option key={m} value={i}>{m}</option>)}</select></label><button className="ml-btn" onClick={()=>setReference({month:trace.months[at],probabilities:[...measurement.probabilities[at]],identity})}>Pin comparison month</button><button className="ml-btn" onClick={()=>exportObservations('ml-measured-snapshot',[],{month:trace.months[at],seed,checkpoint:trace.trained_at,input_digest:trace.input_digest,inferred_at:trace.inferred_at,routing:measurement.routing[at],modules:measurement.modules,tasks:trace.tasks,raw_probabilities:measurement.probabilities[at],scope:'measured checkpoint inspection, not an out-of-sample forecast'})}>Export measured snapshot</button></div>
   <div className="ml-timeline-caption"><span>SEQUENCE TIMELINE</span><strong>{trace.months[at]}</strong><span>{at+1} / {trace.months.length} months</span></div>
   <RangeSlider label="Measured month" value={at} min={0} max={trace.months.length-1} step={1} onChange={v=>{setPlaying(false);setFollow(false);setStep(v);}}/>
   <div className="ml-canvas-toolbar"><span><i/> Measured signal architecture</span><div className="flex items-center gap-1.5"><button type="button" className="stage-3d-btn" data-active={canvasMode==='3d'} onClick={()=>setCanvasMode('3d')}><Box className="w-3 h-3"/> 3D Neural Core</button><button type="button" className="stage-3d-btn" data-active={canvasMode==='2d'} onClick={()=>setCanvasMode('2d')}><Layers className="w-3 h-3"/> 2D Signal Flow</button><button className="ml-btn" aria-pressed={expanded} onClick={()=>setExpanded(v=>!v)}>{expanded?'Compact canvas':'Expand canvas'}</button></div></div>
   {canvasMode==='3d'&&modular3D?(
    <div className="ml-canvas-frame" tabIndex={0} role="group" aria-label="Measured network canvas. Arrow keys step months; Home and End jump to sequence boundaries." onKeyDown={e=>{if(e.target!==e.currentTarget)return;if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();seek(e.key==='Home'?0:e.key==='End'?trace.months.length-1:at+(e.key==='ArrowLeft'?-1:1));}}}>
     <NeuralGraph3D
      title={`Live Modular Neural Core · ${trace.months[at]}`}
      subtitle={`Seed ${seed+1} · Specialists → Fusion → GRU Tensor → Attention → Task Heads`}
      ariaLabel="Measured modular neural signal flow"
      layers={modular3D.layers}
      nodes={modular3D.nodes}
      edges={modular3D.edges}
      height={canvasHeight}
      animatePhotons={moving}
      statusPill={`${trace.months[at]} · Seed ${seed+1}`}
      onSelectNode={node=>setInspection(node?`${trace.months[at]} · ${node.label} · ${node.detail.replace(/\n/g,' · ')}`:'')}
     />
    </div>
   ):(
    <div className="ml-canvas-frame overflow-x-auto"><div className="min-w-[650px] relative ml-flow" style={{height:canvasHeight}} tabIndex={0} role="group" aria-label="Measured network canvas. Arrow keys step months; Home and End jump to sequence boundaries." onKeyDown={e=>{if(e.target!==e.currentTarget)return;if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();seek(e.key==='Home'?0:e.key==='End'?trace.months.length-1:at+(e.key==='ArrowLeft'?-1:1));}}}>
     <div className="ml-flow-floor" aria-hidden/>
     <svg className="absolute inset-0 w-full h-full pointer-events-none" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>{[[1,29],[31,44],[46,62],[64,78],[80,99]].map(([a,b],i)=><polygon key={i} points={[flowPoint(a,3),flowPoint(b,3),flowPoint(b,97),flowPoint(a,97)].map(p=>p.join(',')).join(' ')} fill={theme.series[i===3?1:0]} fillOpacity={.045} stroke={theme.muted} strokeOpacity={.16} strokeWidth={.12}/>)}</svg>
     <div className="absolute inset-0 z-[1]"><EChart option={graph!} height={canvasHeight} merge ariaLabel="Measured modular neural signal flow" onReady={chart=>{chart.off('click');chart.on('click',(event:unknown)=>{const data=(event as {data?:{tip?:unknown;measuredMonth?:unknown}}).data;const tip=data?.tip;if(typeof tip==='string')setInspection(String(data?.measuredMonth??'Month unavailable')+' · '+tip.replace(/<br\s*\/?\s*>/gi,' · ').replace(/<[^>]*>/g,''));});}}/></div>
     <div className="absolute inset-0 pointer-events-none z-[2] ml-stage-labels font-mono text-text-secondary">{[[3,'SPECIALISTS'],[32,'FUSION'],[47,'GRU MEMORY'],[65,'ATTENTION'],[77,'TASK HEADS']].map(([x,label])=><span key={label} className="absolute" style={{left:`${x}%`,top:'5%'}}>{label}</span>)}</div>
    </div></div>
   )}
   <div className="ml-inspection-card" aria-live="polite"><b>Pinned node inspection</b><p className="mt-1">{inspection||'Click any network node or connection to keep its measured details here. Values describe the month shown when clicked.'}</p>{inspection&&<button className="ml-btn mt-2" onClick={()=>setInspection('')}>Clear inspection</button>}</div>
   <div className="grid md:grid-cols-2 gap-3 mt-3"><div className="border border-border rounded p-3 text-xs"><b>Specialist routing · {trace.months[at]}</b>{measurement.modules.map((name:string,i:number)=><div key={name} className="ml-value-row"><div><span>{MODULE_NAMES[name]??name}</span><strong>{number(measurement.routing[at]?.[i]*100,1)}%</strong></div><div className="ml-value-track" aria-hidden><span style={{width:`${Math.max(0,Math.min(100,(measurement.routing[at]?.[i]??0)*100))}%`}}/></div></div>)}</div><div className="border border-border rounded p-3 text-xs"><b>Raw task outputs · {trace.months[at]}</b>{trace.tasks.map((task:string,i:number)=>{const value=measurement.probabilities[at]?.[i],before=reference?.identity===identity?reference.probabilities[i]:null;return <div key={task} className="ml-value-row ml-output-row"><div><span>{TASK_NAMES[task]??task}</span><span>{value==null?'—':number(value*100,1)+'%'}{before!=null&&value!=null?' · Δ '+number((value-before)*100,1)+' pp':''}</span></div><div className="ml-value-track" aria-hidden><span style={{width:`${value==null?0:Math.max(0,Math.min(100,value*100))}%`}}/></div></div>;})}{reference&&<p className="text-text-tertiary mt-3">{reference.identity===identity?'Compared with '+reference.month+'. Same saved checkpoint and seed; prefix inference comparison, not historical forecast performance.':'Comparison withheld: checkpoint, input digest or seed changed. Pin a new reference.'}<button className="ml-btn ml-2" onClick={()=>setReference(null)}>Clear reference</button></p>}</div></div>
   <p className="text-[10px] text-text-tertiary mt-2">Blue: routing and state flow · gold: temporal attention. Memory nodes group monthly states; hover for measured values. Lines summarize stages rather than individual neural weights.</p>
   <div className="grid xl:grid-cols-2 gap-3 mt-3">
    <div><p className="text-xs mb-1">Temporal attention over the available prefix</p>{measurement.attention[at]?.length?<EChart height={190} ariaLabel="Measured temporal attention" option={{grid:{left:45,right:15,top:15,bottom:45},xAxis:{type:'category',data:trace.months.slice(0,at+1),...axisStyle(theme)},yAxis:{type:'value',min:0,...axisStyle(theme),axisLabel:{...axisStyle(theme).axisLabel,formatter:(v:number)=>`${fixedDp((v*100), 0)}%`}},tooltip:{trigger:'axis',valueFormatter:(v:number)=>`${fixedDp((v*100), 1)}% of attention`},series:[{type:'bar',data:measurement.attention[at],barMaxWidth:14,itemStyle:{color:theme.series[1],borderRadius:[3,3,0,0]}}]}}/>:<p className="text-xs">Attention is disabled for this checkpoint.</p>}</div>
    <div><p className="text-xs mb-1">Measured GRU memory · first {measurement.hidden[0].length} units</p><EChart height={190} ariaLabel="Measured recurrent memory" option={{tooltip:{trigger:'item'},grid:{left:45,right:15,top:15,bottom:45},xAxis:{type:'category',data:trace.months.slice(0,at+1),...axisStyle(theme)},yAxis:{type:'category',data:measurement.hidden[0].map((_,i)=>`h${i+1}`),...axisStyle(theme)},visualMap:{show:false,min:-1,max:1,inRange:{color:[theme.series[1],theme.surface,theme.series[0]]}},series:[{type:'heatmap',data:measurement.hidden.slice(0,at+1).flatMap((row:number[],i:number)=>row.map((v,j)=>[i,j,v]))}]}}/></div>
   </div>
   {measurement.module_effects&&<div className="border border-border rounded p-3 mt-3 text-xs" aria-label="Measured module effects">
    <div className="flex flex-wrap items-center gap-2 mb-1"><b>What each specialist adds · {trace.months[at]}</b><label className="ml-auto">Task <select aria-label="Task for module effects" className="ml-btn" value={effectTask} onChange={e=>setEffectTask(Number(e.target.value))}>{trace.tasks.map((task:string,i:number)=><option key={task} value={i}>{TASK_NAMES[task]??task}</option>)}</select></label></div>
    {(()=>{const rows=rankedEffects(measurement.module_effects,at,effectTask,measurement.modules);return rows.length?<EChart height={Math.max(140,rows.length*22+40)} ariaLabel="Module effect on the task probability" option={{grid:{left:120,right:40,top:8,bottom:24},xAxis:{type:'value',...axisStyle(theme),axisLabel:{...axisStyle(theme).axisLabel,formatter:(v:number)=>`${v>0?'+':''}${fixedDp(v,1)}pp`}},yAxis:{type:'category',inverse:true,data:rows.map(([m])=>MODULE_NAMES[m]??m),...axisStyle(theme)},tooltip:{trigger:'axis',valueFormatter:(v:number)=>`${v>0?'+':''}${fixedDp(v,2)} pp`},series:[{type:'bar',barMaxWidth:12,data:rows.map(([,v])=>({value:v,itemStyle:{color:v>=0?theme.series[0]:theme.series[1]}}))}]}}/>:<p>No effects measured for this month.</p>;})()}
    <p className="text-[10px] text-text-tertiary mt-1">Occlusion: the task probability with the specialist minus the probability with its inputs set to their training average, for this checkpoint and seed. It describes the model, not the economy's causes.</p>
   </div>}
   <p className="text-[10px] text-text-tertiary mt-3">{trace.note} {d?.cadence}</p>
  </>}
  {(error||d?.job?.error||(!live&&q.isError))&&<p role="alert" className="text-xs text-red mt-3">{error||d?.job?.error||'Live state is temporarily unreachable; the last measured state is retained.'}</p>}
 </Panel>;
}
