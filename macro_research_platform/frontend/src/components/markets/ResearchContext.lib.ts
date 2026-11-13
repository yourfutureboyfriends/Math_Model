import { createContext, useContext } from 'react';
export type ResearchContext = { start:string;end:string;cutoff:string;currency:string;benchmark:string;returnBasis:'price'|'total';scenarioNotes:string };
export const EMPTY_RESEARCH_CONTEXT:ResearchContext={start:'',end:'',cutoff:'',currency:'USD',benchmark:'SPY',returnBasis:'total',scenarioNotes:''};
export const ResearchContextValue=createContext<ResearchContext|null>(null);
export const useResearchContext=()=>useContext(ResearchContextValue);
export function validResearchContext(value:unknown):value is ResearchContext{
 if(!value||typeof value!=='object')return false;
 const v=value as ResearchContext;
 if(!['start','end','cutoff','currency','benchmark','returnBasis','scenarioNotes'].every(k=>typeof (v as unknown as Record<string,unknown>)[k]==='string'))return false;
 const day=(s:string)=>!s||/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
 return day(v.start)&&day(v.end)&&(!v.start&&!v.end||!!v.start&&!!v.end&&v.start<=v.end)
  &&(!v.cutoff||/T.*(?:Z|[+-]\d\d:\d\d)$/.test(v.cutoff)&&Number.isFinite(Date.parse(v.cutoff)))
  &&/^[A-Z]{3}$/.test(v.currency)&&/^[A-Za-z0-9.^=_-]{1,64}$/.test(v.benchmark)
  &&['price','total'].includes(v.returnBasis)&&v.scenarioNotes.length<=2000;
}
