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

  it('keeps the target in place when a panel above grows after the first settle period', () => {
    top = 900;
    scrollToPanel('target');
    vi.advanceTimersByTime(1400);                  // quiet so far
    top = 1039;                                    // Fund Overview finished loading 1.4 s after the click
    vi.advanceTimersByTime(130);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(1000);
    top = 1500;                                    // and again, still inside the quiet window
    vi.advanceTimersByTime(130);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(3);
  });

  it('stops after the layout has been quiet, and never runs past the hard cap', () => {
    top = 900;
    scrollToPanel('target');
    vi.advanceTimersByTime(2000);                  // quiet for 1.5 s: finished
    top = 300;
    vi.advanceTimersByTime(500);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(1);
    el.scrollIntoView = vi.fn(() => { top = 64; });
    top = 900;
    scrollToPanel('target');
    for (let t = 0; t < 12_000; t += 120) { top = top === 64 ? 500 : top; vi.advanceTimersByTime(120); }
    const calls = (el.scrollIntoView as ReturnType<typeof vi.fn>).mock.calls.length;
    vi.advanceTimersByTime(5000); top = 700; vi.advanceTimersByTime(500);
    expect((el.scrollIntoView as ReturnType<typeof vi.fn>).mock.calls.length).toBe(calls);   // capped at 10 s
  });

  it('a mouse press (scrollbar drag) hands control back to the reader', () => {
    top = 900;
    scrollToPanel('target');
    window.dispatchEvent(new Event('mousedown'));
    top = 100;
    vi.advanceTimersByTime(500);
    expect(el.scrollIntoView).toHaveBeenCalledTimes(1);
  });
});
