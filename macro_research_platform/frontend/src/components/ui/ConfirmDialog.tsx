/**
 * In-app confirmation (and optional single input) — replaces window.confirm / window.prompt, which some
 * embedded browsers and desktop shells suppress (returning false/null without showing anything, so the
 * action silently never happens).
 *
 *   const [dialog, ask] = useConfirm();          // from '@/components/ui/useConfirm'
 *   if (!(await ask({ title: 'Delete “X”?', confirmLabel: 'Delete', danger: true }))) return;
 *   const cap = await ask({ title: 'Paper capital', input: { label: 'USD', defaultValue: '1000000', type: 'number' } });
 *   ...render {dialog} somewhere in the component.
 */
import { useEffect, useId, useRef, useState } from 'react';
import { cn } from '@/lib/utils';

export interface AskOptions {
  title: string;
  body?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  input?: { label: string; defaultValue?: string; type?: 'text' | 'number' };
}

/** What the dialog resolves to: true / false for a confirmation, the text (or null when cancelled) for an input. */
export type Answer = boolean | string | null;

export function ConfirmDialog({ opts, onClose }: { opts: AskOptions; onClose: (v: Answer) => void }) {
  const [value, setValue] = useState(opts.input?.defaultValue ?? '');
  const ok = useRef<HTMLButtonElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const bodyId = useId();
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    (opts.input ? field.current : opts.danger ? cancel.current : ok.current)?.focus();
    return () => { if (previous?.isConnected) previous.focus(); };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const confirm = () => onClose(opts.input ? value : true);
  return (
    <div className="workspace-dialog-backdrop fixed inset-0 z-[1000] flex items-center justify-center bg-black/50" role="dialog" aria-modal="true" aria-label={opts.title} aria-labelledby={titleId} aria-describedby={opts.body ? bodyId : undefined}
      onKeyDown={(e) => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onClose(opts.input ? null : false); }
        if (e.key !== 'Tab') return;
        const controls = Array.from(panel.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), [tabindex="0"]') ?? []);
        const first = controls[0], last = controls[controls.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
      }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(opts.input ? null : false); }}>
      <div ref={panel} className="workspace-dialog w-[min(92vw,440px)] bg-surface-1 border border-border shadow-xl p-4 space-y-3">
        <div id={titleId} className="workspace-dialog-title text-sm font-semibold text-text-primary">{opts.title}</div>
        {opts.body && <div id={bodyId} className="text-xs text-text-secondary leading-relaxed whitespace-pre-line">{opts.body}</div>}
        {opts.input && (
          <label className="block text-2xs">
            <span className="block text-[10px] uppercase tracking-wide text-text-tertiary mb-0.5">{opts.input.label}</span>
            <input ref={field} type={opts.input.type ?? 'text'} value={value} onChange={(e) => setValue(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') confirm(); }}
              className="w-full bg-surface-2 border border-border px-2 py-1 text-xs font-mono text-text-primary focus:border-bloomberg outline-none" />
          </label>)}
        <div className="workspace-dialog-actions flex justify-end gap-2">
          <button ref={cancel} type="button" onClick={() => onClose(opts.input ? null : false)} className="px-3 py-1 text-2xs border border-border text-text-secondary hover:text-text-primary">
            {opts.cancelLabel ?? 'Cancel'}</button>
          <button ref={ok} type="button" onClick={confirm}
            className={cn('px-3 py-1 text-2xs', opts.danger ? 'bg-red text-white' : 'bg-bloomberg text-bg')}>{opts.confirmLabel ?? 'OK'}</button>
        </div>
      </div>
    </div>
  );
}
