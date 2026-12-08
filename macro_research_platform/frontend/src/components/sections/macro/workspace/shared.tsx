// Shared pieces for the Macro workspace panels: the API base, a JSON fetch hook with cancellation, explicit
// loading / empty / partial / failure states, and the state glyphs (never colour alone).
import type { ReactNode } from 'react';
import { type DataFreshness, FRESHNESS_GLYPH, FRESHNESS_LABEL } from '@/lib/macroFreshness';
import { type Load, fmtTime } from './shared.lib';

export function PanelHeader({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div data-page-section data-panel-title={title} className="section-header mb-3 rounded-lg border border-border-subtle bg-gradient-to-r from-surface-2/75 via-surface-1 to-surface-1 px-3.5 py-2.5">
      <div className="section-header-left min-w-0">
        <span className="section-tag" aria-hidden />
        <h2 className="section-title shrink-0">{title}</h2>
        {sub && <span className="text-2xs text-text-tertiary ml-2 truncate max-w-[46ch]" title={sub}>{sub}</span>}
      </div>
      {right && <div className="flex items-center gap-2 flex-wrap">{right}</div>}
    </div>
  );
}

/** Loading / failure (with retry) / empty, so no panel ever shows a blank box or an endless spinner. */
export function States<T>({ load, empty, isEmpty, children }: {
  load: Load<T>; empty: ReactNode; isEmpty?: (d: T) => boolean; children: (d: T) => ReactNode;
}) {
  if (load.loading && !load.data) return <p className="text-xs text-text-tertiary font-mono" role="status">Loading…</p>;
  if (load.error && !load.data) {
    return (
      <div role="alert" className="text-xs font-mono border border-red/40 text-red bg-red/5 px-2 py-1.5 flex items-center gap-2">
        <span>▲ Unavailable: {load.error}</span>
        <button type="button" className="ml-auto underline" onClick={load.reload}>Retry</button>
      </div>
    );
  }
  if (!load.data) return null;
  return (
    <>
      {load.error && (
        <div role="status" className="mb-2 text-2xs font-mono border border-amber/40 text-amber bg-amber/5 px-2 py-1 flex gap-2">
          <span>⟲ Refresh failed — showing the result received {fmtTime(load.receivedAt)}. {load.error}</span>
          <button type="button" className="ml-auto underline" onClick={load.reload}>Retry</button>
        </div>
      )}
      {isEmpty?.(load.data) ? <div className="text-xs text-text-tertiary">{empty}</div> : children(load.data)}
    </>
  );
}

export function StateMark({ state, title }: { state: DataFreshness; title?: string }) {
  const tone = { current: 'text-green', delayed: 'text-amber', stale: 'text-red', unavailable: 'text-text-tertiary', retained: 'text-amber' }[state];
  return (
    <span className={`font-mono text-2xs ${tone}`} title={title ?? FRESHNESS_LABEL[state]} aria-label={FRESHNESS_LABEL[state]}>
      {FRESHNESS_GLYPH[state]} <span className="sr-only">{FRESHNESS_LABEL[state]}</span>
    </span>
  );
}

/** An accessible disclosure that works with keyboard and touch (native <details>), for methodology and sources. */
export function Drawer({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className="rounded-lg border border-border bg-surface-1 text-xs mt-2.5 overflow-hidden">
      <summary className="cursor-pointer px-3 py-2 font-medium text-text-secondary bg-surface-2/40 hover:bg-surface-2/80 select-none focus:outline focus:outline-1">{summary}</summary>
      <div className="px-3 py-2.5 text-text-secondary space-y-1.5 border-t border-border-subtle">{children}</div>
    </details>
  );
}
