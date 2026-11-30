/**
 * How each screen stays fresh (speed-up, Kie 2026-11-30). Three kinds:
 *
 *  1. EVENT   — refreshed when the screen opens and when something it shows changes (the stream's events).
 *               Most screens. A burst of events is merged: one refresh per key within EVENT_MS.
 *  2. TICK    — things that change all the time (the inbox, the badges, the overview). Never refreshed more
 *               than once per TICK_MS however many events arrive.
 *  3. LOCAL   — what the browser works out alone (elapsed time, animations, colouring while typing): no request.
 *
 * Polling is only the fallback while the stream is down (useFallbackInterval).
 */
export const EVENT_MS = 1_000;
export const TICK_MS = 3_000;

type Key = readonly unknown[];

/** Merges refresh requests: a key asked for again before its timer fires is refreshed once. */
export class Coalescer {
  private pending = new Map<string, { key: Key; timer: ReturnType<typeof setTimeout> }>();

  // wrapped: a browser's setTimeout called as this object's method throws "Illegal invocation"
  constructor(private readonly run: (key: Key) => void,
              private readonly schedule: (fn: () => void, ms: number) => ReturnType<typeof setTimeout> = (fn, ms) => setTimeout(fn, ms),
              private readonly cancel: (t: ReturnType<typeof setTimeout>) => void = (t) => clearTimeout(t)) {}

  request(key: Key, ms: number = EVENT_MS): void {
    const id = JSON.stringify(key);
    if (this.pending.has(id)) return;
    const timer = this.schedule(() => {
      this.pending.delete(id);
      this.run(key);
    }, ms);
    this.pending.set(id, { key, timer });
  }

  /** how many refreshes are waiting (tests) */
  get size(): number { return this.pending.size; }

  stop(): void {
    for (const { timer } of this.pending.values()) this.cancel(timer);
    this.pending.clear();
  }
}
