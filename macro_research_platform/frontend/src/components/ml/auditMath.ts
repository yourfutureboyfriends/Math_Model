export type RecordHistory={months:string[];outcome:unknown[];models:Record<string,unknown[]>};
export function decisions(h:RecordHistory,model:string,threshold:number,fpCost:number,fnCost:number){
 if(![threshold,fpCost,fnCost].every(Number.isFinite)||threshold<0||threshold>1||fpCost<0||fnCost<0)return null;
 const seen=new Set<string>(),duplicate=new Set<string>();for(const month of h.months){if(seen.has(month))duplicate.add(month);seen.add(month);}
 let tp=0,fp=0,tn=0,fn=0,excluded=0;
 h.months.forEach((month,i)=>{const y=h.outcome[i],p=h.models[model]?.[i];if(duplicate.has(month)||!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)||(y!==0&&y!==1)||typeof p!=='number'||!Number.isFinite(p)||p<0||p>1){excluded++;return;}if(p>=threshold){if(y===1)tp++;else fp++;}else if(y===1)fn++;else tn++;});
 const count=tp+fp+tn+fn;
 return {tp,fp,tn,fn,count,excluded,precision:tp+fp?tp/(tp+fp):null,recall:tp+fn?tp/(tp+fn):null,cost:fp*fpCost+fn*fnCost,alwaysNo:(tp+fn)*fnCost,alwaysYes:(tn+fp)*fpCost};
}
export function inputAudit(h:{months:string[];features:string[];values:unknown[][]}){
 return h.features.map((key,i)=>{const valid=h.months.flatMap((month,j)=>{const v=h.values[j]?.[i];return typeof v==='number'&&Number.isFinite(v)?[{month,value:v}]:[];});return {key,valid:valid.length,missing:h.months.length-valid.length,first:valid[0]?.month??'—',last:valid[valid.length-1]?.month??'—',latest:valid[valid.length-1]?.value??null,min:valid.length?Math.min(...valid.map(v=>v.value)):null,max:valid.length?Math.max(...valid.map(v=>v.value)):null};});
}
