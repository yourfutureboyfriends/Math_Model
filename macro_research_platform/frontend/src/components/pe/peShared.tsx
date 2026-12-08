// Shared pieces of the PE area: number formats, small inputs, the API helpers, and the PE tab / "open this deal"
// signals the sidebar and the pipeline use to drive the workbench.
import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { pct } from '@/components/pe/peShared.lib';

// ── Inputs ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** A number field shown in display units (percent → ×100, millions → ÷1e6); calls onChange with the model value. */
export function NumField({ label, value, onChange, kind = 'num', step, hint, className }: {
  label: string; value: number | null | undefined; onChange: (v: number | null) => void;
  kind?: 'num' | 'pct' | 'x' | 'm' | 'int'; step?: number; hint?: string; className?: string;
}) {
  const scale = kind === 'pct' ? 100 : kind === 'm' ? 1e-6 : 1;
  const shown = value == null ? '' : String(+fixedDp((value * scale), kind === 'pct' ? 3 : kind === 'm' ? 2 : 3));
  const [text, setText] = useState(shown);
  useEffect(() => setText(shown), [shown]);
  const suffix = kind === 'pct' ? '%' : kind === 'x' ? '×' : kind === 'm' ? 'm' : '';
  return (
    <label className={cn('workspace-field block', className)} title={hint}>
      <span className="block text-[10.5px] text-text-tertiary mb-0.5 truncate">{label}</span>
      <span className="flex items-center rounded-md border border-border bg-bg/40 focus-within:border-bloomberg/60">
        <input value={text} inputMode="decimal" step={step}
          onChange={(e) => setText(e.target.value)}
          onBlur={() => { const n = text.trim() === '' ? null : Number(text); if (n === null || isFinite(n)) onChange(n === null ? null : n / scale); else setText(shown); }}
          onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
          className="w-full min-w-0 bg-transparent px-2 py-1 text-xs tabular-nums text-text-primary outline-none" />
        {suffix && <span className="pr-2 text-[10.5px] text-text-tertiary">{suffix}</span>}
      </span>
    </label>
  );
}

export function Kpi({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: string }) {
  return (
    <div className="workspace-stat p-3 rounded-xl border border-border bg-surface-1">
      <div className="text-[10px] uppercase tracking-[0.06em] text-text-tertiary">{label}</div>
      <div className={cn('text-lg font-semibold tabular-nums mt-0.5', tone ?? 'text-text-primary')}>{value}</div>
      {sub && <div className="text-[10.5px] text-text-tertiary mt-0.5">{sub}</div>}
    </div>
  );
}

export function Card({ title, right, children, className }: { title: string; right?: React.ReactNode; children: React.ReactNode; className?: string }) {
  const [collapsed, setCollapsed] = useState(false);
  return (
    <section data-panel-title={title} className={cn('workspace-card p-3.5 rounded-xl border border-border bg-surface-1', className)}>
      <div className="flex items-center gap-2 mb-2.5">
        <h2 className="text-[12px] font-semibold text-text-primary">{title}</h2>
        <span className="ml-auto flex items-center gap-2">
          {right}
          <button
            type="button"
            className="panel-sub-toggle"
            aria-expanded={!collapsed}
            aria-label={`${collapsed ? 'Expand' : 'Collapse'} ${title}`}
            onClick={() => setCollapsed((v) => !v)}
          >
            {collapsed ? 'Show ▾' : 'Hide ▴'}
          </button>
        </span>
      </div>
      {!collapsed && children}
    </section>
  );
}

/** A heat-mapped IRR grid (green above the hurdle, red below). */
export function IrrGrid({ g, hurdle, colFmt, rowFmt }: { g: { rows: number[]; cols: number[]; irr: (number | null)[][]; row_label: string; col_label: string };
  hurdle: number; colFmt: (v: number) => string; rowFmt: (v: number) => string }) {
  const tone = (v: number | null) => {
    if (v == null) return { background: 'transparent' };
    const d = Math.max(-1, Math.min(1, (v - hurdle) / 0.15));
    return { background: d >= 0 ? `rgb(var(--c-green) / ${0.08 + 0.32 * d})` : `rgb(var(--c-red) / ${0.08 + 0.32 * -d})` };
  };
  return (
    <div className="overflow-x-auto">
      <div className="text-[10.5px] text-text-tertiary mb-1">{g.row_label} ↓ · {g.col_label} →</div>
      <table className="text-[11px] tabular-nums border-separate border-spacing-[2px]">
        <thead><tr><th />{g.cols.map((c) => <th key={c} className="px-2 py-1 font-medium text-text-tertiary">{colFmt(c)}</th>)}</tr></thead>
        <tbody>{g.rows.map((r, i) => (
          <tr key={r}><td className="pr-2 text-text-tertiary font-medium">{rowFmt(r)}</td>
            {g.irr[i].map((v, j) => <td key={j} className="px-2.5 py-1 rounded-md text-center text-text-primary" style={tone(v)}>{pct(v)}</td>)}</tr>))}
        </tbody>
      </table>
    </div>
  );
}
