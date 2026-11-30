import { describe, expect, it, vi } from 'vitest';
import { Coalescer, EVENT_MS, TICK_MS } from './refresh';

describe('Coalescer (speed-up 2026-11-30)', () => {
  it('refreshes a key once however many events ask for it within the window', () => {
    vi.useFakeTimers();
    const run = vi.fn();
    const c = new Coalescer(run);
    for (let i = 0; i < 20; i++) c.request(['ws', 'inbox'], TICK_MS);
    c.request(['ws', 'project', 'p1'], EVENT_MS);
    expect(c.size).toBe(2);
    vi.advanceTimersByTime(EVENT_MS);
    expect(run).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenLastCalledWith(['ws', 'project', 'p1']);
    vi.advanceTimersByTime(TICK_MS);
    expect(run).toHaveBeenCalledTimes(2);
    expect(c.size).toBe(0);
    c.request(['ws', 'inbox'], TICK_MS);          // a new window after the flush
    expect(c.size).toBe(1);
    c.stop();
    expect(c.size).toBe(0);
    vi.useRealTimers();
  });

  it('calls the timer functions unbound (a browser throws "Illegal invocation" otherwise)', async () => {
    const real = globalThis.setTimeout;
    const strict = function (this: unknown, fn: () => void, ms?: number) {
      if (this !== undefined && this !== globalThis) throw new TypeError('Illegal invocation');
      return real(fn, ms);
    } as unknown as typeof setTimeout;
    globalThis.setTimeout = strict;
    try {
      const run = vi.fn();
      new Coalescer(run).request(['k'], 1);
      await new Promise((r) => real(r, 20));
      expect(run).toHaveBeenCalledTimes(1);
    } finally {
      globalThis.setTimeout = real;
    }
  });
});
