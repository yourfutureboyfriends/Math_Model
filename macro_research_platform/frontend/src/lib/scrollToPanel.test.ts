import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { scrollToPanel } from './scrollToPanel';

describe('scrollToPanel', () => {
  let top = 0;
  let el: HTMLDivElement;
  beforeEach(() => {
    vi.useFakeTimers();
    el = document.createElement('div'); el.id = 'target'; document.body.append(el);
    el.getBoundingClientRect = () => ({ top } as DOMRect);
    el.scrollIntoView = vi.fn(() => { top = 64; });
  });
  afterEach(() => { el.remove(); vi.useRealTimers(); });

  it('re-aligns when panels above change height after the first scroll', () => {
    top = 900;
    scrollToPanel('target');
    expect(el.scrollIntoView).toHaveBeenCalledTimes(1);
    top = -1937;                                  // a lazily mounted panel above pushed the target away
    vi.advanceTimersByTime(130);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(2);
    expect(top).toBe(64);
  });

  it('does nothing more once settled, and stops when the reader scrolls', () => {
    top = 900;
    scrollToPanel('target');
    vi.advanceTimersByTime(500);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(1);
    window.dispatchEvent(new Event('wheel'));
    top = 400;
    vi.advanceTimersByTime(500);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(1);
  });

  it('waits for a panel that has not mounted yet', () => {
    el.remove();
    scrollToPanel('target');
    document.body.append(el); top = 700;
    vi.advanceTimersByTime(130);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(1);
  });
});
