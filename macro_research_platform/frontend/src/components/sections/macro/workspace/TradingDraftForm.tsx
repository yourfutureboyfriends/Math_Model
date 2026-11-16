// Draft a Trading idea from the Macro view or a scenario. The user chooses the instrument and direction explicitly;
// size, conviction and levels stay unresolved for review. The draft is a PROPOSED idea in the existing approval
// workflow — never an order. One hand-off key per opened form, so a double click cannot create two drafts.
import { useRef, useState } from 'react';
import { openPanel } from '@/lib/commands';
import { WS_API, send } from './shared.lib';

type Result = { idea_id: number; idea_state: string; unresolved: string[]; duplicate_request: boolean; linked_existing_idea: boolean;
                instrument: { symbol: string; asset_class: string; identity_verified: boolean; registry_name: string | null; identity_basis: string };
                evidence_stale_acknowledged: boolean };

const newKey = () => `mh-${(globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40)}`;

export function TradingDraftForm({ source, scenarioId, compare, onClose }: { source: 'overview' | 'scenario'; scenarioId?: string; compare?: string; onClose: () => void }) {
  const [key] = useState(newKey);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);            // synchronous guard: two clicks in one frame both saw busy=false
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<Result | null>(null);
  const submit = async (form: HTMLFormElement) => {
    if (inFlight.current) return;
    inFlight.current = true;
    const f = new FormData(form);
    setBusy(true); setErr(null);
    try {
      setRes(await send<Result>(`${WS_API}/handoff/trading-draft`, 'POST', {
        handoff_key: key, source, scenario_id: scenarioId ?? null, compare: compare ?? null,
        symbol: String(f.get('symbol') ?? '').trim().toUpperCase(), direction: f.get('direction'),
        thesis: f.get('thesis'), invalidation: f.get('invalidation'), acknowledge_stale: f.get('ack') === 'on',
      }));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); inFlight.current = false; }
  };
  if (res) {
    return (
      <div role="status" className="border border-border p-2 text-xs space-y-1" data-testid="trading-draft-result">
        <p>{res.duplicate_request ? 'Already drafted' : 'Draft created'}: idea #{res.idea_id} ({res.idea_state}){res.linked_existing_idea ? ' — linked to an existing open idea for this instrument and direction' : ''}.</p>
        <p>Instrument {res.instrument.symbol} ({res.instrument.asset_class}) — {res.instrument.identity_verified ? `verified in the instrument registry${res.instrument.registry_name ? `: ${res.instrument.registry_name}` : ''}` : 'UNVERIFIED (ticker convention only)'}.</p>
        <p className="text-amber">Unresolved, to set in review: {res.unresolved.join(', ')}.</p>
        <p className="text-2xs text-text-tertiary">No order was created. Review and approval happen in Trade Ideas (risk approval, four-eyes).</p>
        <div className="flex gap-2"><button type="button" className="underline" onClick={() => openPanel('trade-ideas')}>Open Trade Ideas ↗</button>
          <button type="button" className="underline" onClick={onClose}>Close</button></div>
      </div>
    );
  }
  return (
    <form className="border border-border p-2 text-2xs grid gap-1" onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }} aria-label="Draft a Trading idea">
      <p className="text-text-tertiary">Creates a <b>Proposed</b> trade idea for review. Choose the instrument yourself — Macro does not map views to instruments, sizes or conclusions.</p>
      <div className="grid grid-cols-2 gap-1">
        <label className="flex flex-col">Instrument (ticker)<input name="symbol" required maxLength={32} className="bg-surface-2 border border-border px-1" /></label>
        <label className="flex flex-col">Direction<select name="direction" required defaultValue="" className="bg-surface-2 border border-border">
          <option value="" disabled>choose…</option><option>LONG</option><option>SHORT</option></select></label>
      </div>
      <label className="flex flex-col">Thesis<textarea name="thesis" required minLength={10} className="bg-surface-2 border border-border px-1" /></label>
      <label className="flex flex-col">Invalidation conditions<textarea name="invalidation" required minLength={10} className="bg-surface-2 border border-border px-1" /></label>
      <label className="flex items-center gap-1"><input type="checkbox" name="ack" /> I accept the evidence may be stale (only needed if the server says so)</label>
      {err && <p role="alert" className="text-red">{err}</p>}
      <div className="flex gap-2"><button type="submit" disabled={busy} className="border border-border px-2 py-0.5">{busy ? 'Drafting…' : 'Create draft idea'}</button>
        <button type="button" className="underline" onClick={onClose}>Cancel</button></div>
    </form>
  );
}
