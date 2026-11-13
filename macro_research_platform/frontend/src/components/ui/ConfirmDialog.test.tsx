import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ConfirmDialog } from './ConfirmDialog';

it('keeps keyboard focus inside the dialog, cancels with Escape and restores the trigger', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const trigger = document.createElement('button');
  const host = document.createElement('div');
  document.body.append(trigger, host);
  trigger.focus();
  const root = createRoot(host), close = vi.fn();
  try {
    await act(async () => root.render(<ConfirmDialog opts={{ title: 'Remove item?', body: 'This removes the selected item.', danger: true }} onClose={close} />));
    const [cancel, confirm] = Array.from(host.querySelectorAll('button'));
    expect(document.activeElement).toBe(cancel);
    act(() => cancel.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true })));
    expect(document.activeElement).toBe(confirm);
    act(() => confirm.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })));
    expect(document.activeElement).toBe(cancel);
    act(() => cancel.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })));
    expect(close).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledWith(false);
    act(() => root.unmount());
    expect(document.activeElement).toBe(trigger);
  } finally {
    if (host.hasChildNodes()) act(() => root.unmount());
    host.remove(); trigger.remove(); vi.unstubAllGlobals();
  }
});

it('focuses the prompt field and submits its entered value', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const host = document.createElement('div'); document.body.append(host);
  const root = createRoot(host), close = vi.fn();
  try {
    await act(async () => root.render(<ConfirmDialog opts={{ title: 'Name', input: { label: 'Name', defaultValue: 'Initial' } }} onClose={close} />));
    const input = host.querySelector('input')!;
    expect(document.activeElement).toBe(input);
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'Updated');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    act(() => input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })));
    expect(close).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledWith('Updated');
  } finally { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); }
});
