// The workstation's order dialogs (submit, amend): Cancel has the initial focus, Tab stays inside, Escape cancels, and
// focus returns to the control that opened it.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { Dialog } from './TradingWorkstation';

it('keeps focus inside the order dialog and returns it on close', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const trigger = document.createElement('button');
  const host = document.createElement('div');
  document.body.append(trigger, host);
  trigger.focus();
  const root = createRoot(host), cancel = vi.fn(), confirm = vi.fn();
  await act(async () => root.render(<Dialog title="Submit order #1" onCancel={cancel} onConfirm={confirm} confirm="Submit">body</Dialog>));
  const [c, s] = Array.from(host.querySelectorAll('button'));
  expect(document.activeElement).toBe(c);
  act(() => { c.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true })); });
  expect(document.activeElement).toBe(s);
  act(() => { s.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })); });
  expect(document.activeElement).toBe(c);
  act(() => { c.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); });
  expect(cancel).toHaveBeenCalledTimes(1);
  expect(confirm).not.toHaveBeenCalled();
  act(() => root.unmount());
  expect(document.activeElement).toBe(trigger);
  host.remove(); trigger.remove();
});
