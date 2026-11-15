// Macro at a glance — the six numbers a reader wants before any panel: the regime (with confidence, how long it has
// held and any pending switch), recession odds, the composite signal, the GDP nowcast, the 10-year yield and the VIX.
// Read from the dashboard payload the page already loads (no extra requests); each tile opens the panel behind it.
import { GlanceStrip } from '@/components/ui/GlanceStrip';
import { openPanel } from '@/lib/commands';
import { useMacroStore } from '@/store/macroStore';
import { type Dash, glanceTiles } from './MacroGlanceSection.lib';
import { WhatChanged } from './workspace/WhatChanged';

export function MacroGlanceSection() {
  const dash = useMacroStore((s) => s.fullDashboard) as Dash | null;
  const tiles = glanceTiles(dash);
  return (
    <>
      <GlanceStrip tiles={tiles.map((t) => ({ ...t, open: () => openPanel(t.panel) }))} note={tiles[0].note}
        asOf={dash?.timestamp ? dash.timestamp.slice(0, 16).replace('T', ' ') : null} />
      {/* What changed since a stored snapshot: releases, revisions, model moves, gaps, disagreements, upcoming. */}
      <WhatChanged />
    </>
  );
}
