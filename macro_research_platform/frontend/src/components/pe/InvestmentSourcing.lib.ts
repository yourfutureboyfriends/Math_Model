/** Opportunity types and the registry-record hand-off, shared by the sourcing screens and their tests. */
import type { OpportunityAnalysis } from '@/types/pe';
import type { FinancialFact } from './peShared.lib';
import type { Rec } from './WorldwideDiscovery';
export type Kind='company'|'fund'|'property';
/** A registry company record or evidence snapshot; only its filed financials are read here. */
export type RegistryRecord={financials?:FinancialFact[]}&Record<string,unknown>;
export type Identity={jurisdiction:string;registry:string;number:string;key?:string};
export type Opportunity={id?:number;kind:Kind;name:string;subtype:string;country:string;sector:string;currency:string;stage:string;source_url:string;as_of:string|null;nav_date:string|null;notes:string;checks:string[];values:Record<string,number|null>;analysis?:OpportunityAnalysis;updated_at?:string;version?:number;identity?:Identity|null;registry_snapshot?:RegistryRecord|null;registry_evidence?:RegistryRecord[];deal_status?:DealStatus;deal_evidence?:DealEvidence[];listing_class?:string;qualification?:Partial<Record<QKey,string>>;value_sources?:Record<string,{basis:string;source?:string;as_of?:string}>;deal_label?:string;evidence_checklist?:{item:string;met:boolean}[]};
export type DealStatus='identified'|'qualified'|'sale_process'|'fundraising'|'documented';
export type DealEvidence={url:string;date:string;kind?:'sale'|'fundraising'|'other';valid_until?:string|null;confirmed?:boolean;note?:string};
export type QKey='investment_rationale'|'business_model'|'ownership_considerations'|'geographic_fit'|'evidence_completeness'|'diligence_questions'|'next_review_date';
export const CCY:Record<string,string>={GB:'GBP',IE:'EUR',FR:'EUR',FI:'EUR',NO:'NOK',CZ:'CZK',SG:'SGD',CA:'CAD',US:'USD',JP:'JPY',AU:'AUD',NZ:'NZD',CH:'CHF',SE:'SEK',DK:'DKK',HK:'HKD',DE:'EUR',NL:'EUR',ES:'EUR',IT:'EUR'};

/** A registry record becomes a research case: identity + a compact capture of the source record as evidence. No ticker,
 *  price or market value; financial inputs stay blank (filed figures are visible in the capture and must be entered
 *  by the analyst with their basis). */
export function fromRecord(r:Rec):Partial<Opportunity>{
 const snap={identity:r.identity,name:r.name,names:r.names,identifiers:r.identifiers,status:r.status,incorporated_on:r.incorporated_on,addresses:r.addresses,
  industries:r.industries,employees:r.employees,financials:r.financials,classification:r.classification,source:r.source,retrieved_at:r.source.retrieved_at,ownership:r.ownership??null};
 return {name:r.name,subtype:'growth',country:r.identity.jurisdiction,sector:r.industries.map(i=>`${i.scheme} ${i.code}`).join('; '),currency:CCY[r.identity.jurisdiction]??'USD',
  source_url:r.source.url??'',identity:{jurisdiction:r.identity.jurisdiction,registry:r.identity.registry,number:r.identity.number},deal_status:'identified',deal_evidence:[],registry_snapshot:snap};
}
