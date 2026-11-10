import { pageEvidence } from '@/components/markets/PageEvidence.lib';
/** `inline`: a small pill in the page's data line (SourcesBar) that opens to the full note, instead of its own row. */
export function PageEvidence({code,compact=false,inline=false}:{code:string;compact?:boolean;inline?:boolean}) {
 if(compact)return null;
 return <details className={inline?'rounded-full open:basis-full open:rounded-lg border border-border-subtle bg-surface-1/60 px-2 py-0.5 open:px-3 open:py-2 text-[10px] open:text-[11px]':'rounded-lg border border-border-subtle bg-surface-1/60 px-3 py-2 mb-3 text-[11px]'}>
  <summary className="cursor-pointer text-text-secondary">Using this page · data basis & interpretation</summary>
  <p className="text-text-secondary mt-2 leading-relaxed">{pageEvidence(code)}</p>
  <p className="text-text-tertiary mt-2">Open “Source details & freshness” for returned provider metadata and raw responses. Unknown metadata remains unknown; retrieval time is not observation time.</p>
 </details>;
}
