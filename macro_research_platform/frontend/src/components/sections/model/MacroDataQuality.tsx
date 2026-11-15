import type { ModelDataQuality } from '@/types/model';
import { fixedDp } from '@/lib/format';
export function MacroDataQuality({data:q}:{data:ModelDataQuality|null|undefined}) {
 if(!q)return null;
 // Folded to its summary line when the checks are clear: the loadings table is diagnostic detail, and the regime
 // reading above is what a reader came for. Anything that needs attention opens it and stays visible.
 const status=String(q.status??'unknown').replace(/_/g,' '),clear=/clear|ok|ready/i.test(status)&&!q.warnings?.length;
 return <section aria-label="Macro data readiness" className="p-3 rounded-lg border border-border bg-surface-1 space-y-2">
  {q.warnings?.map((w)=><p key={w} className="text-xs text-amber">{w}</p>)}
  <details open={!clear} className="group">
  <summary className="flex flex-wrap items-baseline justify-between gap-2 cursor-pointer list-none">
   <span className="text-xs font-semibold"><span aria-hidden className="inline-block mr-1 transition-transform group-open:rotate-90">▸</span>Data readiness and signal drivers</span>
   <span className="text-xs"><span className={clear?'text-green':'text-amber'}>{status}</span>{q.used_inputs!=null&&<span className="text-text-tertiary"> · {q.used_inputs}/{q.configured_inputs} inputs{q.decision_month?` · data to ${q.decision_month}`:''}</span>}</span>
  </summary>
  <div className="space-y-2 mt-2">
  {q.decision_month && <p className="text-xs text-text-secondary">Decision base {q.decision_month} · allocation month {q.target_month} · {q.used_inputs}/{q.configured_inputs} inputs used</p>}
  {!!q.drivers?.length && <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">{['growth','inflation'].map(block=><div key={block}><h4 className="text-xs capitalize mb-1">{block} factor associations</h4><table className="w-full text-xs"><thead><tr className="text-text-tertiary"><th className="text-left">Input</th><th>Loading</th><th>Available month</th></tr></thead><tbody>{(q.drivers??[]).filter((d)=>d.block===block).map((d)=><tr key={d.key} title={d.note} className="border-t border-border"><td>{d.label}</td><td className="text-center font-mono">{fixedDp(d.loading, 2)??'—'}</td><td className="text-center font-mono">{d.available_month??'—'}</td></tr>)}</tbody></table></div>)}</div>}
  <p className="text-[10px] text-text-tertiary">{q.interpretation??'Saved results are being refreshed under the current data-quality checks.'}</p>
  <p className="text-[10px] text-text-tertiary">Factor loadings describe association, not causal impact. Release lags are approximate; historical data revisions remain a limitation.</p>
  </div>
  </details>
 </section>;
}
