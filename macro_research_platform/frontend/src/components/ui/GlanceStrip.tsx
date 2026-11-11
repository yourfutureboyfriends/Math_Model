// A row of headline figures for the top of an area ("At a glance"): each tile shows a value, one line of context and a
// tone (left edge), and opens the page behind it. Areas supply the tiles; this draws them the same way everywhere.
import { ArrowUpRight } from 'lucide-react';

export type GlanceTone = 'good' | 'bad' | 'warn' | 'neutral';
export type GlanceTile = { key: string; label: string; value: string; sub: string; tone: GlanceTone; open: () => void; note?: string | null };

export function GlanceStrip({ tiles, label = 'At a glance', asOf, note, status }: {
  tiles: GlanceTile[]; label?: string; asOf?: string | null; note?: string | null; status?: string | null;
}) {
  return (
    <section aria-label={label} className="glance">
      <div className="glance-head">
        <span className="glance-title">{label}</span>
        {(asOf || status) && <span className="glance-asof">{status ?? `as of ${asOf}`}</span>}
      </div>
      <div className="glance-grid">
        {tiles.map((t) => (
          <button key={t.key} type="button" className="glance-tile" data-tone={t.tone} onClick={t.open}
            title={`${t.label}: ${t.value} — ${t.sub}. Opens the ${t.label.toLowerCase()} page.`}>
            <span className="glance-label">{t.label}<ArrowUpRight size={11} aria-hidden /></span>
            <span className="glance-value">{t.value}</span>
            <span className="glance-sub">{t.sub}</span>
          </button>
        ))}
      </div>
      {note && <p className="glance-note" role="status">{note}</p>}
    </section>
  );
}
