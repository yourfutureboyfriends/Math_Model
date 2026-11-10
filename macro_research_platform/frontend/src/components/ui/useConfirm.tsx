// The hook behind ConfirmDialog: `const [dialog, ask] = useConfirm()`, render {dialog}, then `await ask({...})`.
import { useCallback, useState } from 'react';
import { type Answer, type AskOptions, ConfirmDialog } from '@/components/ui/ConfirmDialog';

type Pending = { opts: AskOptions; resolve: (v: Answer) => void } | null;

export function useConfirm(): [JSX.Element | null, (o: AskOptions) => Promise<Answer>] {
  const [pending, setPending] = useState<Pending>(null);
  const ask = useCallback((opts: AskOptions) => new Promise<Answer>((resolve) => setPending({ opts, resolve })), []);
  const close = (v: Answer) => { pending?.resolve(v); setPending(null); };
  const dialog = pending ? <ConfirmDialog opts={pending.opts} onClose={close} /> : null;
  return [dialog, ask];
}
