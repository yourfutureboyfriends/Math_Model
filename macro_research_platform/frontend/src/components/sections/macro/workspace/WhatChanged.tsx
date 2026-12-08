// "What changed?" — the Macro overview's evidence-backed change list, compared against a stored server snapshot.
// No past dashboard is reconstructed from revised data: before the first snapshot there is simply no history.
import { useMemo, useState } from 'react';
import { openPanel } from '@/lib/commands';
import { useStickyState } from '@/lib/stickyState';
import { Drawer, States } from './shared';
import { WS_API, fmtTime, send, useWorkspaceJSON } from './shared.lib';
import { comparePoint } from './WhatChanged.lib';
import { TradingDraftForm } from './TradingDraftForm';

type Link = { panel: string; series_id?: string | null };
type Item = { type: string; statement: string; link?: Link; series_id?: string; output?: string; basis?: string;
              observation_period?: string; first_seen_by_server?: string; availability_note?: string; evidence?: Record<string, number> };
export type Overview = {
  available: boolean; comparison_available?: boolean; reason?: string; history_starts: string | null; method: string;
  current?: { id: number; captured_at: string; last_seen_at: string; server_status: string | null; model_version: string };
  base?: { id: number; captured_at: string };
  items: Item[]; gaps: Item[]; disagreements: Item[];
  upcoming: { indicator: string; date: string; date_basis: string; importance?: string; series_id?: string }[];
  model_version_changed?: boolean;
  monitor?: { state: string; enabled: boolean; last_run_at?: string | null } | null;
};

const GLYPH: Record<string, string> = { new_release: '◆ New release', revision: '↺ Revision', model_output: '△ Model output',
  attribution: '≡ Why', data_gap: '▲ Data gap', disagreement: '⇄ Disagreement' };

function Row({ i }: { i: Item }) {
  return (
    <li className="flex items-start gap-2 py-1 border-b border-border-subtle last:border-0">
      <span className="text-2xs font-mono text-text-tertiary w-28 shrink-0">{GLYPH[i.type] ?? i.type}</span>
      <span className="text-xs text-text-secondary flex-1">
        {i.statement}
        {i.availability_note && <span className="block text-2xs text-text-tertiary">{i.availability_note}</span>}
        {i.evidence && <span className="block text-2xs text-text-tertiary">Evidence: snapshot #{i.evidence.base_snapshot} → #{i.evidence.current_snapshot}</span>}
      </span>
      {i.link?.panel && (
        <button type="button" className="text-2xs underline text-text-tertiary hover:text-text-primary shrink-0"
                onClick={() => openPanel(i.link!.panel)} aria-label={`Open ${i.link.panel} panel`}>open ↗</button>
      )}
    </li>
  );
}

export function WhatChanged() {
  const [choice, setChoice] = useStickyState('macro.whatChanged.compare', 'previous');
  const url = useMemo(() => `${WS_API}/overview?compare=${encodeURIComponent(comparePoint(choice))}`, [choice]);
  const load = useWorkspaceJSON<Overview>(url);
  const [handoff, setHandoff] = useState<string | null>(null);
  const [filter, setFilter] = useState('all');
  const [drafting, setDrafting] = useState(false);
  const attach = async () => {
    try {
      const r = await send<{ id: string }>(`${WS_API}/handoff`, 'POST',
        { source: 'overview', title: `Macro view ${new Date().toISOString().slice(0, 10)}`, compare: comparePoint(choice) });
      setHandoff(`Attached as research record ${r.id} (snapshot, model versions and source dates included; no order created).`);
    } catch (e) { setHandoff(`Could not attach: ${e instanceof Error ? e.message : e}`); }
  };
  return (
    <section aria-label="What changed" className="mt-3 rounded-lg border border-border bg-surface-1 p-3 sm:p-4" data-testid="what-changed">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <h3 className="text-sm font-semibold text-text-primary">What changed</h3>
        <label className="text-2xs text-text-tertiary flex items-center gap-1">since
          <select value={choice} onChange={(e) => setChoice(e.target.value)} className="bg-surface-2 border border-border text-2xs px-1 py-0.5">
            <option value="previous">previous snapshot</option>
            <option value="24h">24 hours ago</option>
            <option value="7d">7 days ago</option>
          </select>
        </label>
        <button type="button" onClick={load.reload} className="text-2xs underline text-text-tertiary">Refresh</button>
        <button type="button" onClick={attach} className="text-2xs underline text-text-tertiary ml-auto">Attach to research note</button>
        <button type="button" onClick={() => setDrafting(true)} className="text-2xs underline text-text-tertiary">Draft Trading idea</button>
      </div>
      {handoff && <p className="text-2xs text-text-tertiary mb-1" role="status">{handoff}</p>}
      {drafting && <div className="mb-2"><TradingDraftForm source="overview" compare={comparePoint(choice)} onClose={() => setDrafting(false)} /></div>}
      <States load={load} empty={null}>
        {(d) => !d.available ? (
          <p className="text-xs text-text-tertiary">{d.reason}</p>
        ) : (
          <div className="space-y-2">
            <p className="text-2xs text-text-tertiary">
              Comparison history starts {fmtTime(d.history_starts)}. Current snapshot #{d.current?.id} (captured {fmtTime(d.current?.captured_at)},
              last confirmed {fmtTime(d.current?.last_seen_at)}, model {d.current?.model_version}).
              {d.comparison_available ? ` Compared with snapshot #${d.base?.id} (${fmtTime(d.base?.captured_at)}).` : ` ${d.reason ?? ''}`}
            </p>
            {d.comparison_available && <div className="space-y-2">
              <label className="inline-flex items-center gap-2 text-xs text-text-secondary">Change type
                <select className="rounded border border-border bg-surface-2 px-2 py-1" value={filter} onChange={e=>setFilter(e.target.value)}>
                  <option value="all">All changes ({d.items.length})</option>
                  {[...new Set([...['new_release', 'revision', 'model_output', 'attribution'], ...(filter==='all' ? [] : [filter]), ...d.items.map(item=>item.type)])].map(type=>
                    <option key={type} value={type}>{GLYPH[type] ?? type} ({d.items.filter(item=>item.type===type).length})</option>)}
                </select>
              </label>
              <ChangeRows items={d.items} filter={filter}/>
            </div>}
            {d.disagreements.length > 0 && <div><h4 className="text-2xs uppercase text-text-tertiary">Disagreements</h4><ul>{d.disagreements.map((i, k) => <Row key={k} i={i} />)}</ul></div>}
            {d.gaps.length > 0 && <div><h4 className="text-2xs uppercase text-text-tertiary">Data gaps and unavailable sources</h4><ul>{d.gaps.map((i, k) => <Row key={k} i={i} />)}</ul></div>}
            {d.upcoming.length > 0 && (
              <div>
                <h4 className="text-2xs uppercase text-text-tertiary">Upcoming releases</h4>
                <ul className="text-xs text-text-secondary">
                  {d.upcoming.map((u, k) => (
                    <li key={k} className="flex gap-2"><span className="font-mono w-24">{u.date}</span><span className="flex-1">{u.indicator}</span>
                      <span className="text-2xs text-text-tertiary">{u.date_basis === 'scheduled' ? 'published schedule' : 'estimated date'}</span></li>
                  ))}
                </ul>
              </div>
            )}
            {d.monitor && <p className="text-2xs text-text-tertiary" role="status">Monitoring: {d.monitor.state.replace('_', ' ')}{d.monitor.last_run_at ? `, last run ${fmtTime(d.monitor.last_run_at)}` : ''} (see Macro Monitoring; alerts go to your inbox).</p>}
            <Drawer summary="Method">{d.method} Material-change thresholds and model cards: Models &amp; Uncertainty panel.</Drawer>
          </div>
        )}
      </States>
    </section>
  );
}

function ChangeRows({items, filter}: {items: Item[]; filter: string}) {
  const visible = filter === 'all' ? items : items.filter(item=>item.type===filter);
  if (!visible.length) return <p role="status" className="text-xs text-text-tertiary">{items.length
    ? 'No changes of this type between these snapshots.'
    : 'No new releases, revisions or material model-output changes between these snapshots.'}</p>;
  return <ul>{visible.map((item,index)=><Row key={index} i={item}/>)}</ul>;
}
