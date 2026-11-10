// Macro at a glance — the six numbers a reader wants before any panel: the regime (with confidence, how long it has
// held and any pending switch), recession odds, the composite signal, the GDP nowcast, the 10-year yield and the VIX.
// Read from the dashboard payload the page already loads (no extra requests); each tile opens the panel behind it.
import { ArrowUpRight } from 'lucide-react';
import { openPanel } from '@/lib/commands';
import { useMacroStore } from '@/store/macroStore';
import { type Dash, glanceTiles } from './MacroGlanceSection.lib';

export function MacroGlanceSection() {
  const dash = useMacroStore((s) => s.fullDashboard) as Dash | null;
  const tiles = glanceTiles(dash);
  const pending = tiles[0].note;
  return (
    <section aria-label="Macro at a glance" className="glance">
      <div className="glance-head">
        <span className="glance-title">At a glance</span>
        {dash?.timestamp && <span className="glance-asof">as of {dash.timestamp.slice(0, 16).replace('T', ' ')}</span>}
      </div>
      <div className="glance-grid">
        {tiles.map((t) => (
          <button key={t.key} type="button" className="glance-tile" data-tone={t.tone} onClick={() => openPanel(t.panel)}
            title={`${t.label}: ${t.value} — ${t.sub}. Opens the ${t.label.toLowerCase()} panel.`}>
            <span className="glance-label">{t.label}<ArrowUpRight size={11} aria-hidden /></span>
            <span className="glance-value">{t.value}</span>
            <span className="glance-sub">{t.sub}</span>
          </button>
        ))}
      </div>
      {pending && <p className="glance-note" role="status">{pending}</p>}
    </section>
  );
}
