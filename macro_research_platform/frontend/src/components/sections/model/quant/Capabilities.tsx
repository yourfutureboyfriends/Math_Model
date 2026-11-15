/**
 * Engine and data capabilities, from the implementation (GET /api/v1/quant/capabilities) and from each stored
 * run's own provenance (api/quant/capabilities.py) — never hard-coded claims.
 */
import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { errorMessage } from '@/lib/errors';
import { api } from './shared.lib';
import { ErrorNote } from './shared';

const STATUS: Record<string, { label: string; cls: string }> = {
  supported: { label: 'supported', cls: 'text-green border-green/40' },
  approximated: { label: 'approximated', cls: 'text-amber border-amber/40' },
  modelled: { label: 'modelled, not observed', cls: 'text-amber border-amber/40' },
  not_used: { label: 'not used', cls: 'text-text-tertiary border-border' },
  unsupported: { label: 'unsupported', cls: 'text-red border-red/40' },
  unknown: { label: 'not recorded', cls: 'text-text-tertiary border-border' },
};

export function StatusTag({ s }: { s: string }) {
  const t = STATUS[s] ?? { label: s, cls: 'border-border' };
  return <span className={cn('px-1 border text-[10px] whitespace-nowrap', t.cls)}>{t.label}</span>;
}

/** The capability card of one run: engine, runtime and one row per capability. */
export interface CapabilityRow { capability: string; status: string; detail: string }
export interface CapabilityCard { engine?: { id: string; label: string; version: string }; runtime?: string; account_currency?: string; rows?: CapabilityRow[] }
interface MatrixEntry { id?: string; label?: string; capability?: string; status: string; detail: string; module: string }
interface Matrix { engines: MatrixEntry[]; data: MatrixEntry[] }

export function Capabilities({ c }: { c: CapabilityCard | null | undefined }) {
  if (!c) return null;
  return (
    <details className="p-2 bg-surface-1 border border-border text-[11px]">
      <summary className="cursor-pointer text-text-secondary">Engine and data basis: <b className="text-text-primary">{c.engine?.label}</b> ({c.engine?.version}) · runtime {c.runtime} · account {c.account_currency}</summary>
      <table className="w-full mt-1"><tbody>{(c.rows ?? []).map((r) => (
        <tr key={r.capability} className="border-t border-border-subtle align-top">
          <td className="py-0.5 pr-2 text-text-secondary whitespace-nowrap">{r.capability}</td><td className="pr-2"><StatusTag s={r.status} /></td>
          <td className="text-text-tertiary">{r.detail}</td></tr>))}</tbody></table>
    </details>
  );
}

/** The workspace matrix for the Research tab. */
export function CapabilityMatrix() {
  const [m, setM] = useState<Matrix | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const ac = new AbortController();
    api('/api/v1/quant/capabilities', { signal: ac.signal }).then(setM).catch((e) => { if (!ac.signal.aborted) setErr(errorMessage(e)); });
    return () => ac.abort();
  }, []);
  if (err) return <ErrorNote msg={`Capability matrix unavailable: ${err}`} />;
  if (!m) return <div className="text-2xs text-text-tertiary">Loading capabilities…</div>;
  const rows = [...m.engines.map((e) => ({ k: e.label ?? '', s: e.status, d: e.detail, mod: e.module })),
    ...m.data.map((e) => ({ k: e.capability ?? '', s: e.status, d: e.detail, mod: e.module }))];
  return (
    <div className="p-3 bg-surface-1 border border-border">
      <div className="text-xs font-semibold text-text-primary mb-1">What the engines and data support here</div>
      <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label="Capability matrix"><table className="w-full text-[11px]"><tbody>{rows.map((r) => (
        <tr key={r.k} className="border-t border-border-subtle align-top">
          <td className="py-0.5 pr-2 text-text-primary">{r.k}</td><td className="pr-2"><StatusTag s={r.s} /></td>
          <td className="text-text-secondary">{r.d}</td><td className="pl-2 font-mono text-text-tertiary whitespace-nowrap">{r.mod}</td></tr>))}</tbody></table></div>
    </div>
  );
}
