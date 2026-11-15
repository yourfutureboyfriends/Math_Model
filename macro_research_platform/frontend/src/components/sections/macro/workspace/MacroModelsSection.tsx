// Models & uncertainty: one card per headline output (version, target, horizon, inputs, missing-input behaviour,
// limitations, validation) and the prospective nowcast evidence table against BEA GDP (chosen target vintage).
import { openPanel } from '@/lib/commands';
import { useStickyState } from '@/lib/stickyState';
import { Drawer, PanelHeader, States } from './shared';
import { WS_API, fmtNum, fmtTime, useWorkspaceJSON } from './shared.lib';

type Card = { name: string; output: string; output_type: string; target: string; horizon: string; inputs: string[];
              missing_input_behaviour: string; limitations: string; validation: string; panel: string };
type Models = { models: Record<string, Card>; model_version: string; material_thresholds: Record<string, number>; units: Record<string, string> };
type Rec = { value: number; recorded_at: string; snapshot: number } | null;
type Evidence = { target: string; target_vintage: string; history_starts: string | null; note: string; realized_error: string | null;
                  rows: { quarter: string; model: string; first: Rec; last: Rec; records: number; status: string;
                          realized: { value: number; vintage_date: string } | null; error_pp: number | null }[] };

export function ModelCardView({ id, card, version }: { id: string; card: Card; version?: string }) {
  return (
    <article className="border border-border bg-surface-1 p-2 text-xs" aria-label={`${card.name} model card`}>
      <h3 className="font-semibold text-text-primary">{card.name}</h3>
      <dl className="grid grid-cols-[8rem_1fr] gap-x-2 gap-y-0.5 text-text-secondary">
        <dt className="text-text-tertiary">Output</dt><dd>{card.output} — <i>{card.output_type}</i></dd>
        <dt className="text-text-tertiary">Target · horizon</dt><dd>{card.target} · {card.horizon}</dd>
        <dt className="text-text-tertiary">Inputs</dt><dd>{card.inputs.join('; ')}</dd>
        <dt className="text-text-tertiary">Missing inputs</dt><dd>{card.missing_input_behaviour}</dd>
        <dt className="text-text-tertiary">Limitations</dt><dd>{card.limitations}</dd>
        <dt className="text-text-tertiary">Validation</dt><dd>{card.validation}</dd>
        {version && <><dt className="text-text-tertiary">Code/config</dt><dd className="font-mono">{version}</dd></>}
      </dl>
      <button type="button" className="text-2xs underline text-text-tertiary mt-1" onClick={() => openPanel(card.panel)}>Open {id} panel ↗</button>
    </article>
  );
}

export function MacroModelsSection() {
  const models = useWorkspaceJSON<Models>(`${WS_API}/models`);
  const [vintage, setVintage] = useStickyState('macro.models.vintage', 'first');
  const evidence = useWorkspaceJSON<Evidence>(`${WS_API}/evidence/nowcast?target_vintage=${vintage}`);
  return (
    <div>
      <PanelHeader title="Models & Uncertainty" sub="what each output is, and what evidence exists" />
      <States load={models} empty={null}>
        {(m) => (
          <div className="grid md:grid-cols-2 gap-2">
            {Object.entries(m.models).map(([k, c]) => <ModelCardView key={k} id={k} card={c} version={m.model_version} />)}
          </div>
        )}
      </States>
      <Drawer summary="Score vs probability, disagreement vs uncertainty">
        <p>A <b>score</b> (regime confidence, composite signal) is not a calibrated probability. Only the recession output is a recalibrated probability.</p>
        <p>A <b>model range</b> (GDPNow vs NY Fed) is disagreement between two models, not a confidence or prediction interval.</p>
        <p><b>Historical fit</b> (walk-forward on revised data) is not <b>prospective performance</b>; the prospective record below starts with this server&apos;s first snapshot.</p>
      </Drawer>
      <div className="mt-3">
        <div className="flex items-center gap-2 mb-1">
          <h3 className="text-xs font-semibold">Nowcast evidence (prospective)</h3>
          <label className="text-2xs text-text-tertiary">target vintage <select value={vintage} onChange={(e) => setVintage(e.target.value)} className="bg-surface-2 border border-border">
            <option value="first">BEA first (advance) release</option><option value="latest">latest revised</option></select></label>
        </div>
        <States load={evidence} empty="No nowcast has been recorded by this server yet." isEmpty={(e) => e.rows.length === 0}>
          {(e) => (
            <>
              {e.realized_error && <p role="status" className="text-2xs text-amber">▲ Realised GDP unavailable ({e.realized_error}); every quarter shows as pending.</p>}
              <table className="w-full text-xs">
                <thead><tr className="text-2xs text-text-tertiary text-left"><th>Quarter</th><th>Model</th><th className="text-right">First recorded</th><th className="text-right">Last before target</th><th className="text-right">Realised</th><th className="text-right">Error (pp)</th><th>Status</th></tr></thead>
                <tbody>{e.rows.map((r) => (
                  <tr key={`${r.quarter}-${r.model}`} className="border-t border-border-subtle">
                    <td>{r.quarter}</td><td>{r.model}</td>
                    <td className="text-right font-mono" title={r.first ? fmtTime(r.first.recorded_at) : ''}>{fmtNum(r.first?.value)}</td>
                    <td className="text-right font-mono" title={r.last ? fmtTime(r.last.recorded_at) : ''}>{fmtNum(r.last?.value)}</td>
                    <td className="text-right font-mono">{r.realized ? `${fmtNum(r.realized.value)} (${r.realized.vintage_date})` : '—'}</td>
                    <td className="text-right font-mono">{fmtNum(r.error_pp)}</td>
                    <td>{r.status === 'matured' ? '● matured' : '○ pending'}</td>
                  </tr>))}</tbody>
              </table>
              <p className="text-2xs text-text-tertiary mt-1">Target: {e.target}. History starts {fmtTime(e.history_starts)}. {e.note}</p>
            </>
          )}
        </States>
      </div>
    </div>
  );
}
