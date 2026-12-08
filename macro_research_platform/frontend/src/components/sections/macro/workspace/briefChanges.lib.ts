// The Daily Brief's evidence sections, built deterministically from stored server snapshots (the "What changed"
// overview) and the account/fund release ledger. No prose generation, no reconstruction: without an earlier snapshot
// the brief says comparison history is unavailable.
import type { Overview } from './WhatChanged';

export type LedgerEvent = { event_id: string; identity: Record<string, string>; entries: { entry_type: string; value: number | null;
  published_at?: string | null; server_received_at: string; source: string }[];
  schedule: { scheduled_at_utc: string; local: string; timezone: string; time_known: boolean; event_status: string } };
export type BriefLine = { text: string; panel: string; evidence: string };
export type BriefSections = {
  history: string; available: boolean;
  newReleases: BriefLine[]; revisions: BriefLine[];
  modelFromData: BriefLine[]; modelFromConfig: BriefLine[]; modelUnattributed: BriefLine[];
  upcoming: BriefLine[]; sourceIssues: BriefLine[]; disagreements: BriefLine[];
};

const DAY = 864e5;

export function briefSections(ov: Overview | null, ledger: LedgerEvent[] | null, now = Date.now()): BriefSections {
  const out: BriefSections = { history: '', available: false, newReleases: [], revisions: [], modelFromData: [], modelFromConfig: [],
    modelUnattributed: [], upcoming: [], sourceIssues: [], disagreements: [] };
  if (!ov || !ov.available) {
    out.history = ov?.reason ?? 'No snapshot has been captured yet — comparison history is unavailable.';
  } else if (!ov.comparison_available) {
    out.available = true;
    out.history = `Comparison history is unavailable: only one snapshot exists (history starts ${ov.history_starts ?? '—'}).`;
  } else {
    out.available = true;
    out.history = `Since snapshot #${ov.base?.id} (${ov.base?.captured_at}); history starts ${ov.history_starts}.`;
    const ev = (i: { evidence?: Record<string, number> }) => i.evidence ? `snapshot #${i.evidence.base_snapshot} → #${i.evidence.current_snapshot}` : '';
    const attribution = ov.items.find((i) => i.type === 'attribution')?.basis;
    for (const i of ov.items) {
      const line = { text: i.statement, panel: i.link?.panel ?? 'macro-glance', evidence: ev(i) };
      if (i.type === 'new_release') out.newReleases.push(line);
      else if (i.type === 'revision') out.revisions.push(line);
      else if (i.type === 'model_output') {
        // Data-driven vs model/config-driven is the snapshot attribution; 'both' cannot be separated, so it is not
        // put in either bucket.
        if (attribution === 'new_data') out.modelFromData.push(line);
        else if (attribution === 'model_or_configuration') out.modelFromConfig.push(line);
        else out.modelUnattributed.push({ ...line, text: `${line.text} (${attribution === 'both' ? 'new data and a model change together — not separable' : 'inputs not tracked per series'})` });
      }
    }
  }
  if (ov?.available) {
    for (const g of ov.gaps) out.sourceIssues.push({ text: g.statement, panel: g.link?.panel ?? 'system-health', evidence: `snapshot #${ov.current?.id}` });
    for (const d of ov.disagreements) out.disagreements.push({ text: d.statement, panel: d.link?.panel ?? 'macro-glance', evidence: `snapshot #${ov.current?.id}` });
    for (const u of ov.upcoming.slice(0, 8)) {
      out.upcoming.push({ text: `${u.date} — ${u.indicator} (${u.date_basis === 'scheduled' ? 'published schedule' : 'estimated date'})`, panel: 'economic-calendar', evidence: 'release calendar' });
    }
  }
  // Ledger: actuals/revisions recorded in the last 7 days (server receipt), and the account's scheduled events ahead.
  for (const e of ledger ?? []) {
    const who = `${e.identity.country} ${e.identity.indicator} ${e.identity.reference_period}`;
    for (const x of e.entries) {
      if (now - Date.parse(x.server_received_at) > 7 * DAY) continue;
      if (x.entry_type === 'actual') out.newReleases.push({ text: `${who}: actual ${x.value} ${e.identity.units} recorded (published ${x.published_at ?? '—'}, source ${x.source})`, panel: 'macro-releases', evidence: `ledger event ${e.event_id.slice(0, 10)}` });
      if (x.entry_type === 'revision') out.revisions.push({ text: `${who}: revised to ${x.value} ${e.identity.units} (published ${x.published_at ?? '—'})`, panel: 'macro-releases', evidence: `ledger event ${e.event_id.slice(0, 10)}` });
    }
    const t = Date.parse(e.schedule.scheduled_at_utc);
    if (t > now && t - now < 7 * DAY && e.schedule.event_status !== 'cancelled') {
      out.upcoming.push({ text: `${e.schedule.time_known ? e.schedule.local.slice(0, 16).replace('T', ' ') : `${e.schedule.local} (time not known)`} ${e.schedule.timezone} — ${who}${e.schedule.event_status === 'rescheduled' ? ' (rescheduled)' : ''}`,
                          panel: 'macro-releases', evidence: `ledger event ${e.event_id.slice(0, 10)}` });
    }
  }
  return out;
}
