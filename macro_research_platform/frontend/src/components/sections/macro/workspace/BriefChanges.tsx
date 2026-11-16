// The Daily Brief's "what changed" evidence: stored snapshots + the release ledger, each line linked to its panel.
import { openPanel } from '@/lib/commands';
import { type BriefLine, type LedgerEvent, briefSections } from './briefChanges.lib';
import { RELEASES_API, WS_API, useWorkspaceJSON } from './shared.lib';
import type { Overview } from './WhatChanged';

function Block({ title, lines, empty }: { title: string; lines: BriefLine[]; empty?: string }) {
  if (!lines.length && !empty) return null;
  return (
    <div>
      <h4 className="text-2xs uppercase tracking-wider text-text-tertiary">{title}</h4>
      {lines.length ? (
        <ul className="text-xs text-text-secondary">
          {lines.map((l, k) => (
            <li key={k} className="flex gap-2 py-0.5">
              <span className="flex-1">{l.text} <span className="text-2xs text-text-tertiary">[{l.evidence}]</span></span>
              <button type="button" className="text-2xs underline text-text-tertiary shrink-0" onClick={() => openPanel(l.panel)} aria-label={`Open the ${l.panel} panel for: ${l.text}`}>open ↗</button>
            </li>
          ))}
        </ul>
      ) : <p className="text-2xs text-text-tertiary">{empty}</p>}
    </div>
  );
}

export function BriefChanges() {
  const ov = useWorkspaceJSON<Overview>(`${WS_API}/overview?compare=previous`);
  const led = useWorkspaceJSON<{ events: LedgerEvent[] }>(`${RELEASES_API}?limit=200`);
  if (ov.loading && !ov.data) return <p className="text-2xs text-text-tertiary" role="status">Loading changes…</p>;
  if (ov.error && !ov.data) return <p className="text-2xs text-amber" role="alert">Changes unavailable: {ov.error} <button type="button" className="underline" onClick={ov.reload}>Retry</button></p>;
  const s = briefSections(ov.data, led.data?.events ?? null);
  return (
    <section aria-label="What changed since the last snapshot" className="mb-4 space-y-2 border border-border-subtle p-2 rounded" data-testid="brief-changes">
      <p className="text-2xs text-text-tertiary">{s.history}{led.error ? ` Release ledger unavailable: ${led.error}.` : ''}</p>
      {s.available && <>
        <Block title="New releases" lines={s.newReleases} empty="None since the comparison snapshot." />
        <Block title="Revisions" lines={s.revisions} empty="None detected." />
        <Block title="Model outputs — moved with new observations" lines={s.modelFromData} />
        <Block title="Model outputs — moved after a model/configuration update" lines={s.modelFromConfig} />
        <Block title="Model outputs — cause not separable" lines={s.modelUnattributed} />
        <Block title="Source failures and overdue observations" lines={s.sourceIssues} />
        <Block title="Disagreements" lines={s.disagreements} />
        <Block title="Upcoming (next 7 days)" lines={s.upcoming} empty="Nothing scheduled in the stored calendar." />
      </>}
    </section>
  );
}
