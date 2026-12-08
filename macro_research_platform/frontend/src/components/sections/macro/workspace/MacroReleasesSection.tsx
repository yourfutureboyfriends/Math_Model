// Release ledger & event detail: the account/fund's recorded forecasts, actuals, revisions and schedule changes,
// with filters, saved views and an event drawer (schedule provenance, timezone, first recorded actual, revisions,
// consensus availability and standardised surprise only when the aligned sample is large enough).
import { Fragment, useMemo, useState } from 'react';
import { CsvButton } from '@/components/ui/CsvButton';
import { openPanel } from '@/lib/commands';
import { useStickyState } from '@/lib/stickyState';
import { Drawer, PanelHeader, States } from './shared';
import { MacroSeriesChart, RangeControl } from './MacroSeriesChart';
import type { Marker, Range } from './seriesChart.lib';
import { RELEASES_API, fmtNum, fmtTime, send, useWorkspaceJSON, zonedWallTimeToUtc } from './shared.lib';

type Entry = { id: string; entry_type: string; value: number | null; source: string; forecast_basis?: string; server_received_at: string;
               published_at?: string | null; predeclared_before_scheduled_release?: boolean };
type Ev = { event_id: string; identity: Record<string, string>; entries: Entry[];
            comparisons: { source: string; forecast_basis: string; forecast: number; first_recorded_actual: number; surprise: number; surprise_units: string; latest_revision: number | null }[];
            schedule: { scheduled_at_utc: string; local: string; timezone: string; utc_offset: string; time_known: boolean; schedule_status: string; event_status: string; changes: number };
            consensus: string };
type Ledger = { events: Ev[]; truncated: boolean; events_total: number; events_returned: number; truncation_basis: string; note: string };
type Detail = Ev & { standardised: { source: string; raw_surprise: number; units: string; sample_size: number; standardised_surprise: number | null; method: string }[];
                     first_recorded_actual: { value: number; published_at: string; server_received_at: string; source: string } | null;
                     revisions: { value: number; published_at: string; server_received_at: string }[];
                     schedule_history: { scheduled_at: string; event_status: string; schedule_status: string; server_received_at: string }[]; note: string };
type View = { name: string; country: string; text: string; status: string };

const STATUS = { scheduled: '○ scheduled', rescheduled: '↻ rescheduled', cancelled: '✕ cancelled' } as Record<string, string>;

function EventDetail({ id }: { id: string }) {
  const load = useWorkspaceJSON<Detail>(`${RELEASES_API}/events/${encodeURIComponent(id)}`);
  return (
    <States load={load} empty={null}>
      {(d) => (
        <div className="text-xs space-y-1 border-l-2 border-border pl-2 mt-1" data-testid="release-detail">
          <p><b>{d.identity.country} · {d.identity.indicator}</b> — reference period {d.identity.reference_period}; {d.identity.units}, {d.identity.transformation}, {d.identity.seasonal_adjustment}</p>
          <p>Scheduled {d.schedule.local} {d.schedule.time_known ? `(${d.schedule.timezone}, UTC${d.schedule.utc_offset})` : `(${d.schedule.timezone}; release time unknown)`} · schedule {d.schedule.schedule_status.replace('_', ' ')} · {STATUS[d.schedule.event_status]}</p>
          <p>Consensus: {d.consensus === 'unavailable' ? 'unavailable (no authorised consensus recorded)' : 'recorded with source'}</p>
          <p>First recorded actual: {d.first_recorded_actual ? `${fmtNum(d.first_recorded_actual.value)} (published ${fmtTime(d.first_recorded_actual.published_at)}, received ${fmtTime(d.first_recorded_actual.server_received_at)}, ${d.first_recorded_actual.source})` : 'none yet'}</p>
          {d.revisions.length > 0 && <p>Revisions: {d.revisions.map((r) => `${fmtNum(r.value)} (${fmtTime(r.published_at)})`).join(' → ')}</p>}
          {d.standardised.map((s, k) => (
            <p key={k}>{s.source}: raw surprise {fmtNum(s.raw_surprise)} {s.units}; standardised {s.standardised_surprise == null ? '—' : fmtNum(s.standardised_surprise)} — {s.method}</p>
          ))}
          {d.schedule_history.length > 0 && <p>Schedule changes: {d.schedule_history.map((h) => `${h.event_status} → ${fmtTime(h.scheduled_at)} (${h.schedule_status})`).join('; ')}</p>}
          <p className="text-2xs text-text-tertiary">{d.note} Official first vintage: compare via ALFRED for the matching FRED series.</p>
        </div>
      )}
    </States>
  );
}

/** One indicator series from the ledger: value per reference period (latest actual/revision) and markers at each
 *  recorded publication time. Series are grouped by full identity (country, indicator, units, transformation, SA). */
function seriesFromLedger(events: Ev[]) {
  const groups = new Map<string, { label: string; unit: string; points: { period: string; value: number | null }[]; markers: Marker[] }>();
  for (const e of events) {
    const id = e.identity;
    const key = [id.country, id.indicator, id.units, id.transformation, id.seasonal_adjustment].join('|');
    const g = groups.get(key) ?? { label: `${id.country} ${id.indicator}`, unit: `${id.units}, ${id.transformation}, ${id.seasonal_adjustment}`, points: [], markers: [] };
    const values = e.entries.filter((x) => x.entry_type === 'actual' || x.entry_type === 'revision');
    if (values.length) {
      g.points.push({ period: id.reference_period, value: values[values.length - 1].value });
      for (const x of values) if (x.published_at) g.markers.push({ at: x.published_at, kind: x.entry_type === 'revision' ? 'revision' : 'release', label: `${id.indicator} ${x.value}`, period: id.reference_period });
    }
    groups.set(key, g);
  }
  return [...groups.entries()].filter(([, g]) => g.points.length).map(([key, g]) => ({ key, ...g, points: g.points.sort((a, b) => a.period.localeCompare(b.period)) }));
}

export function MacroReleasesSection() {
  const load = useWorkspaceJSON<Ledger>(`${RELEASES_API}?limit=500`);
  const [country, setCountry] = useStickyState('macro.releases.country', 'All');
  const [text, setText] = useStickyState('macro.releases.text', '');
  const [status, setStatus] = useStickyState('macro.releases.status', 'all');
  const [views, setViews] = useStickyState<View[]>('macro.releases.views', []);
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [seriesKey, setSeriesKey] = useStickyState('macro.releases.series', '');
  const [range, setRange] = useStickyState<Range>('macro.releases.range', '2Y');
  const filter = (events: Ev[]) => events.filter((e) => (country === 'All' || e.identity.country === country)
    && (!text || `${e.identity.indicator} ${e.identity.reference_period}`.toLowerCase().includes(text.toLowerCase()))
    && (status === 'all' || (status === 'actual' ? e.comparisons.length > 0 || e.entries.some((x) => x.entry_type === 'actual') : e.schedule.event_status === status)));
  const countries = useMemo(() => ['All', ...new Set((load.data?.events ?? []).map((e) => e.identity.country))], [load.data]);

  const record = async (form: HTMLFormElement) => {
    const f = new FormData(form);
    const type = String(f.get('entry_type'));
    const body: Record<string, unknown> = {
      country: String(f.get('country')).toUpperCase(), indicator: f.get('indicator'), reference_period: f.get('reference_period'),
      units: f.get('units'), transformation: f.get('transformation'), seasonal_adjustment: f.get('seasonal_adjustment'),
      entry_type: type, forecast_basis: f.get('forecast_basis'), value: type === 'schedule' ? null : Number(f.get('value')),
      scheduled_at: zonedWallTimeToUtc(String(f.get('scheduled_at')), String(f.get('timezone'))), timezone: f.get('timezone'),
      time_known: f.get('time_known') === 'on', schedule_status: f.get('schedule_status'), event_status: f.get('event_status'),
      published_at: type === 'actual' || type === 'revision' ? new Date().toISOString() : null,
      source: f.get('source'), source_url: f.get('source_url'), linked_symbols: [],
    };
    try { await send(RELEASES_API, 'POST', body); setMsg('Recorded (server receipt time is the availability time).'); load.reload(); }
    catch (e) { setMsg(`Not recorded: ${e instanceof Error ? e.message : e}`); }
  };

  return (
    <div>
      <PanelHeader title="Release Ledger" sub="forecasts · actuals · revisions · schedule" right={<>
        <CsvButton filename="release-ledger" getData={() => ({
          columns: ['event_id', 'country', 'indicator', 'reference_period', 'units', 'transformation', 'seasonal_adjustment', 'entry_type', 'value',
                    'source', 'forecast_basis', 'scheduled_at_utc', 'event_timezone', 'time_known', 'schedule_status', 'event_status',
                    'published_at', 'server_received_at', 'predeclared_before_scheduled_release'],
          rows: filter(load.data?.events ?? []).flatMap((e) => e.entries.map((x) => [e.event_id, e.identity.country, e.identity.indicator, e.identity.reference_period,
            e.identity.units, e.identity.transformation, e.identity.seasonal_adjustment, x.entry_type, x.value, x.source, x.forecast_basis ?? null,
            e.schedule.scheduled_at_utc, e.schedule.timezone, String(e.schedule.time_known), e.schedule.schedule_status, e.schedule.event_status,
            x.published_at ?? null, x.server_received_at, x.predeclared_before_scheduled_release == null ? null : String(x.predeclared_before_scheduled_release)])),
        })} />
        <button type="button" className="text-2xs underline text-text-tertiary" onClick={() => openPanel('economic-calendar')}>Economic calendar ↗</button></>} />
      <div className="flex flex-wrap gap-2 mb-2 text-2xs">
        <label>Economy <select value={country} onChange={(e) => setCountry(e.target.value)} className="bg-surface-2 border border-border">{countries.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label>Search <input value={text} onChange={(e) => setText(e.target.value)} className="bg-surface-2 border border-border px-1" aria-label="Filter by indicator or period" /></label>
        <label>Status <select value={status} onChange={(e) => setStatus(e.target.value)} className="bg-surface-2 border border-border">
          <option value="all">all</option><option value="actual">has actual</option><option value="scheduled">scheduled</option><option value="rescheduled">rescheduled</option><option value="cancelled">cancelled</option></select></label>
        <button type="button" className="underline" onClick={() => { const name = window.prompt('Name this view'); if (name) setViews([...views.filter((v) => v.name !== name), { name, country, text, status }]); }}>Save view</button>
        {views.map((v) => (
          <span key={v.name} className="border border-border px-1">
            <button type="button" onClick={() => { setCountry(v.country); setText(v.text); setStatus(v.status); }}>{v.name}</button>
            <button type="button" aria-label={`Delete view ${v.name}`} className="ml-1" onClick={() => setViews(views.filter((x) => x.name !== v.name))}>×</button>
          </span>
        ))}
      </div>
      <States load={load} empty="No release evidence recorded for this account/fund yet. Record a forecast before the release to start a pre-declared track record." isEmpty={(d) => d.events.length === 0}>
        {(d) => (
          <>
            {d.truncated && <p role="status" className="text-2xs text-amber mb-1">▲ Showing {d.events_returned} of {d.events_total} events. {d.truncation_basis}</p>}
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead><tr className="text-2xs text-text-tertiary text-left"><th>Event</th><th>Scheduled</th><th>Status</th><th className="text-right">Forecast(s)</th><th className="text-right">First actual</th><th className="text-right">Raw surprise</th><th /></tr></thead>
                <tbody>
                  {filter(d.events).map((e) => (
                    <Fragment key={e.event_id}>
                      <tr className="border-t border-border-subtle">
                        <td>{e.identity.country} {e.identity.indicator} <span className="text-text-tertiary">{e.identity.reference_period} · {e.identity.units} {e.identity.transformation}</span></td>
                        <td className="font-mono">{e.schedule.time_known ? e.schedule.local.slice(0, 16).replace('T', ' ') : `${e.schedule.local} (time n/k)`} <span className="text-text-tertiary">{e.schedule.timezone}</span></td>
                        <td>{STATUS[e.schedule.event_status]} · {e.schedule.schedule_status.replace('_', ' ')}</td>
                        <td className="text-right font-mono">{e.entries.filter((x) => x.entry_type === 'forecast').length}</td>
                        <td className="text-right font-mono">{fmtNum(e.comparisons[0]?.first_recorded_actual ?? e.entries.find((x) => x.entry_type === 'actual')?.value)}</td>
                        <td className="text-right font-mono">{e.comparisons.length ? `${fmtNum(e.comparisons[0].surprise)} ${e.comparisons[0].surprise_units}` : '—'}</td>
                        <td><button type="button" className="underline text-2xs" aria-expanded={open === e.event_id} onClick={() => setOpen(open === e.event_id ? null : e.event_id)}>{open === e.event_id ? 'Hide' : 'Detail'}</button></td>
                      </tr>
                      {open === e.event_id && <tr><td colSpan={7}><EventDetail id={e.event_id} /></td></tr>}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-2xs text-text-tertiary mt-1">{d.note}</p>
            {(() => {
              const series = seriesFromLedger(d.events);
              if (!series.length) return <p className="text-2xs text-text-tertiary mt-2">No recorded actuals yet, so there is no series to chart.</p>;
              const cur = series.find((x) => x.key === seriesKey) ?? series[0];
              return (
                <div className="mt-2 border border-border-subtle p-2">
                  <div className="flex flex-wrap items-center gap-2 mb-1 text-2xs">
                    <label>Series <select value={cur.key} onChange={(e) => setSeriesKey(e.target.value)} className="bg-surface-2 border border-border">
                      {series.map((x) => <option key={x.key} value={x.key}>{x.label} ({x.unit})</option>)}</select></label>
                    <RangeControl value={range} onChange={setRange} label="Release series" />
                  </div>
                  <MacroSeriesChart title={cur.label} indicator={cur.key} unitLabel={cur.unit} points={cur.points} markers={cur.markers} range={range} height={140} link={false} digits={2} />
                </div>
              );
            })()}
          </>
        )}
      </States>
      <Drawer summary="Record an entry (forecast, actual, revision or schedule change)">
        <form className="grid grid-cols-2 md:grid-cols-4 gap-1 text-2xs" onSubmit={(e) => { e.preventDefault(); record(e.currentTarget); }}>
          {[['country', 'US'], ['indicator', 'CPI'], ['reference_period', '2026-10'], ['units', 'percent'], ['transformation', 'year-on-year'], ['seasonal_adjustment', 'NSA'], ['value', ''], ['source', ''], ['source_url', 'https://']].map(([n, v]) => (
            <label key={n} className="flex flex-col">{n.replace('_', ' ')}<input name={n} defaultValue={v} className="bg-surface-2 border border-border px-1" required={n !== 'value'} /></label>
          ))}
          <label className="flex flex-col">entry<select name="entry_type" className="bg-surface-2 border border-border"><option>forecast</option><option>actual</option><option>revision</option><option>schedule</option></select></label>
          <label className="flex flex-col">forecast basis<select name="forecast_basis" className="bg-surface-2 border border-border"><option>analyst</option><option>model</option><option>consensus</option></select></label>
          <label className="flex flex-col">scheduled (event local time)<input type="datetime-local" name="scheduled_at" required className="bg-surface-2 border border-border" /></label>
          <label className="flex flex-col">event timezone<input name="timezone" defaultValue="America/New_York" className="bg-surface-2 border border-border px-1" /></label>
          <label className="flex items-center gap-1"><input type="checkbox" name="time_known" defaultChecked /> release time known</label>
          <label className="flex flex-col">schedule<select name="schedule_status" className="bg-surface-2 border border-border"><option value="user_supplied">user supplied</option><option value="verified">verified</option><option value="estimated">estimated</option></select></label>
          <label className="flex flex-col">event status<select name="event_status" className="bg-surface-2 border border-border"><option>scheduled</option><option>rescheduled</option><option>cancelled</option></select></label>
          <button type="submit" className="border border-border px-2 py-1 self-end">Record</button>
        </form>
        {msg && <p role="status">{msg}</p>}
        <p className="text-2xs text-text-tertiary">Actual/revision publication time is recorded as now; consensus is never filled in for you.</p>
      </Drawer>
    </div>
  );
}
