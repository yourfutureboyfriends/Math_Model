import { expect, it } from 'vitest';
import { inspectDataset } from './researchTrust';
import { EMPTY_RESEARCH_CONTEXT, validResearchContext } from './ResearchContext.lib';
it('does not invent units, source dates or definitions and bounds field inspection',()=>{
 const report=inspectDataset({rows:Array.from({length:200},(_,i)=>({value:i})),stale:true});
 expect(report.units).toBe('Not supplied');
 expect(report.fields.length).toBeLessThanOrEqual(100);
 expect(report.fields[0].definition).toBe('Not supplied');
 expect(report.flags).toContain('Provider marked stale');
});
it('uses supplied financial definitions without turning receipt into publication',()=>{
 const report=inspectDataset({currency:'GBP',units:'millions',revenue:10,field_definitions:{revenue:'Reported net revenue'}});
 expect(report.fields.find(f=>f.path==='revenue')).toMatchObject({value:10,definition:'Reported net revenue',currency:'GBP'});
 expect(report.publishedAt).toBe('Not supplied');
});
it('validates linked context and refuses invalid and reversed ranges',()=>{
 expect(validResearchContext(EMPTY_RESEARCH_CONTEXT)).toBe(true);
 expect(validResearchContext({...EMPTY_RESEARCH_CONTEXT,start:'2026-02-30',end:'2026-03-01'})).toBe(false);
 expect(validResearchContext({...EMPTY_RESEARCH_CONTEXT,start:'2026-03-01',end:'2026-02-01'})).toBe(false);
 expect(validResearchContext({...EMPTY_RESEARCH_CONTEXT,cutoff:'2026-01-01'})).toBe(false);
 expect(validResearchContext({...EMPTY_RESEARCH_CONTEXT,cutoff:'2026-01-01T00:00:00Z'})).toBe(true);
});
