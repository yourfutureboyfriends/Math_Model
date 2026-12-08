// Shared helpers for the Quant Lab and the two paper traders: API calls, number formats,
// small presentational pieces.
import { cn } from '@/lib/utils';


export function Field({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={cn('block text-2xs', className)}>
      <span className="block text-[10px] uppercase tracking-wide text-text-tertiary mb-0.5" title={hint}>{label}{hint && <span className="ml-1 cursor-help">ⓘ</span>}</span>
      {children}
    </label>
  );
}

export const inputCls = 'w-full bg-surface-1 border border-border px-2 py-1 text-xs font-mono text-text-primary focus:border-bloomberg outline-none';

export function Pills<T extends string>({ value, options, onChange, label }: {
  value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div className="workspace-controls flex flex-wrap border border-border w-fit" role="tablist" aria-label={label} data-workspace-tabs>
      {options.map(([k, l]) => (
        <button key={k} type="button" role="tab" aria-selected={value === k} onClick={() => onChange(k)}
          className={cn('px-2.5 py-0.5 text-2xs', value === k ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary')}>
          {l}
        </button>
      ))}
    </div>
  );
}

export function ErrorNote({ msg }: { msg: string | null }) {
  if (!msg) return null;
  return <div className="px-3 py-2 border border-red/40 bg-red/5 text-xs text-red" role="alert">{msg}</div>;
}
