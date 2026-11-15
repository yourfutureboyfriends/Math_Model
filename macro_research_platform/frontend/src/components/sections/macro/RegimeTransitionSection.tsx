// Phase 8 — Regime Transition Matrix Section (Redesigned)
// Historical regime transition analysis with terminal aesthetic

import { ArrowRight, BarChart3, Shuffle, Target } from 'lucide-react';
import { HeatGrid } from '@/components/ui/HeatGrid';
import { useMacroStore } from '@/store/macroStore';
import { fixedDp } from '@/lib/format';
import type { RegimeTransition, TransitionMatrixData } from '@/types/dashboard';

interface RegimeTransitionSectionProps {
  data?: TransitionMatrixData;
}

export function RegimeTransitionSection({ data: dataProp }: RegimeTransitionSectionProps) {
  const _fullDash = useMacroStore((s) => s.fullDashboard);
  let data = dataProp;
  if (!data) data = _fullDash?.regimeTransitions;
  if (!data) return null;

  const currentRegime = data.currentRegime || 'Unknown';
  const mostLikelyNext = data.mostLikelyNext || 'Unknown';
  const nextRegimeProbability: number | null = data.nextRegimeProbability ?? null;
  const secondMostLikely = data.secondMostLikely || 'Unknown';
  const warning = data.warning || '';

  // Handle transitions as object (new format) or array (old format)
  const transitionsData = data.transitions || {};
  const isObjectFormat = !Array.isArray(transitionsData);

  // Convert object format to array
  let fromCurrent: Pick<RegimeTransition, 'toRegime' | 'fromRegime' | 'probability'>[] = [];
  if (!Array.isArray(transitionsData) && transitionsData[currentRegime]) {
    const currentTransitions = transitionsData[currentRegime];
    fromCurrent = Object.entries(currentTransitions).map(([toRegime, probability]) => ({
      toRegime,
      fromRegime: currentRegime,
      probability: typeof probability === 'number' ? probability : 0,
    }));
  } else if (Array.isArray(transitionsData)) {
    fromCurrent = transitionsData.filter((t) => t.fromRegime === currentRegime);
  }

  return (
    <div className="terminal-section">
      {/* Section Header */}
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Regime Transition Matrix</h2>
          <span className="section-meta">{currentRegime}</span>
        </div>
      </div>

      <div className="space-y-3">
        {/* Current State Header */}
        <div className="p-3 bg-surface-1 border border-border">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Shuffle className="w-3 h-3 text-text-secondary" />
              <div>
                <div className="text-2xs text-text-tertiary uppercase tracking-wider">
                  Current Regime
                </div>
                <div className="text-lg font-bold text-text-primary">
                  {currentRegime}
                </div>
              </div>
            </div>

            <div className="text-right">
              <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-0.5">
                Most Likely Next
              </div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold text-bloomberg">
                  {mostLikelyNext}
                </span>
                <ArrowRight className="w-3 h-3 text-text-tertiary" />
              </div>
            </div>
          </div>
        </div>

        {/* Warning if present */}
        {warning && (
          <div className="p-2 bg-amber-dim border border-amber text-xs text-amber">
            {warning}
          </div>
        )}

        {/* Transition Probability Bars */}
        <div className="p-3 bg-surface-1 border border-border">
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2 flex items-center gap-2">
            <Target className="w-3 h-3" />
            From {currentRegime}
          </div>
          <div className="space-y-2">
            {fromCurrent
              .sort((a, b) => b.probability - a.probability)
              .map((t) => (
                <div key={t.toRegime} className="flex items-center justify-between text-sm">
                  <span className="text-text-primary text-xs">
                    → {t.toRegime}
                  </span>
                  <div className="flex items-center gap-2">
                    <div className="w-20 h-1 bg-surface-4">
                      <div
                        className="h-full bg-bloomberg"
                        style={{ width: `${t.probability * 100}%` }}
                      />
                    </div>
                    <span className="font-mono text-xs w-10 text-right">
                      {fixedDp((t.probability * 100), 0)}%
                    </span>
                  </div>
                </div>
              ))}
          </div>
        </div>

        {/* Transition Stats */}
        <div className="grid grid-cols-2 gap-3">
          <div className="p-3 bg-surface-1 border border-border">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">
              Next Regime Probability
            </div>
            <div className="text-2xl font-mono font-bold text-bloomberg">
              {nextRegimeProbability == null ? '—' : `${fixedDp((nextRegimeProbability * 100), 0)}%`}
            </div>
            <div className="text-xs text-text-secondary mt-1">{mostLikelyNext}</div>
          </div>
          <div className="p-3 bg-surface-1 border border-border">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">
              Second Most Likely
            </div>
            <div className="text-xl font-mono font-bold text-text-primary">
              {secondMostLikely}
            </div>
          </div>
        </div>

        {/* Full Transition Matrix if available */}
        {isObjectFormat && Object.keys(transitionsData).length > 0 && (
          <div className="p-3 bg-surface-1 border border-border overflow-x-auto">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2 flex items-center gap-2">
              <BarChart3 className="w-3 h-3" />
              Full Transition Matrix
            </div>
            <TransitionMatrixGrid matrix={transitionsData} current={currentRegime} />
          </div>
        )}
      </div>
    </div>
  );
}

interface TransitionMatrixGridProps {
  matrix: Record<string, Record<string, number>>;
  current: string;
}

function TransitionMatrixGrid({ matrix, current }: TransitionMatrixGridProps) {
  const regimes = Object.keys(matrix);
  // Rows = from, columns = to; probability per cell (one hue, intensity ∝ probability).
  return (
    <HeatGrid columns={regimes.map((r) => `→ ${r}`)} scale={1} labelWidth="8rem"
      fmt={(v) => `${fixedDp((v * 100), 0)}%`}
      rows={regimes.map((from) => ({
        label: from, sub: from === current ? 'current' : undefined, highlight: from === current,
        values: regimes.map((to) => (typeof matrix[from]?.[to] === 'number' ? matrix[from][to] : null)),
      }))} />
  );
}
