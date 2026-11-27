/**
 * OAdev new UI — one SSE connection for the whole shell (U0b).
 *
 *  - reconnects with backoff (1s, 2s, 4s … 30s); a stream that closes within
 *    a few seconds of opening (a server without Redis does this) counts as a
 *    failure, so it does not spin
 *  - the URL carries the identity token (EventSource cannot send headers);
 *    Firebase ID tokens last an hour, so the connection is rebuilt shortly
 *    before the token expires, after asking for a fresh one
 *  - after two failures in a row the token is refreshed once (an expired
 *    token looks like any other failure to EventSource)
 *  - events are mapped to query invalidations by `routeEvent`
 */
import type { ONMEvent } from '@/lib/types';

export type ConnStatus = 'connecting' | 'live' | 'offline';

export const MAX_BACKOFF_MS = 30_000;
export const SHORT_LIVED_MS = 5_000;
export const REFRESH_LEAD_MS = 5 * 60_000;
export const RETRY_REFRESH_MS = 60_000;
/** Longest single timer (setTimeout fires at once above 2^31-1 ms). */
export const MAX_TIMER_MS = 6 * 60 * 60_000;

export function backoff(attempt: number): number {
  return Math.min(MAX_BACKOFF_MS, 1000 * 2 ** Math.max(0, attempt));
}

/** Expiry (ms since epoch) of a JWT, or null when the token is not one. */
export function tokenExpiry(token: string | null | undefined): number | null {
  if (!token) return null;
  const part = token.split('.')[1];
  if (!part) return null;
  try {
    const json = JSON.parse(atob(part.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(part.length / 4) * 4, '=')));
    return typeof json.exp === 'number' ? json.exp * 1000 : null;
  } catch {
    return null;
  }
}

/** How long until the connection should be rebuilt for a fresh token (null: no expiry known). */
export function refreshDelay(token: string | null | undefined, now: number): number | null {
  const exp = tokenExpiry(token);
  if (exp === null) return null;
  return Math.max(0, exp - REFRESH_LEAD_MS - now);
}

export type Routed =
  | { type: 'message'; channel: string; event: ONMEvent }
  | { type: 'changed'; kind: string; targetId: string | null; projectId: string | null }
  | { type: 'channels' }
  | { type: 'inbox' }
  | null;

/** What a streamed event means for the caches. */
export function routeEvent(e: { type?: string; target?: string; [k: string]: unknown }): Routed {
  const type = e.type || '';
  if (type === 'oadev.changed') {
    return {
      type: 'changed',
      kind: String(e.kind || ''),
      targetId: (e.target_id as string) || null,
      projectId: (e.project_id as string) || null,
    };
  }
  if (type.startsWith('workspace.message') && (e.target || '').startsWith('channel/')) {
    return { type: 'message', channel: (e.target as string).slice('channel/'.length), event: e as unknown as ONMEvent };
  }
  if (type.startsWith('network.channel') || type.startsWith('workspace.channel') || type.startsWith('thread.')) {
    return { type: 'channels' };
  }
  // a person's signals (mentions, notifications) change the inbox
  if (type.startsWith('workspace.notification') || type.startsWith('notification.')) {
    return { type: 'inbox' };
  }
  // upstream approval decisions (prototype 7 gates, prototype 9 person checks)
  if (type.startsWith('workspace.approval') || type.startsWith('approval.')) {
    return { type: 'changed', kind: 'approval', targetId: null, projectId: null };
  }
  return null;
}

interface EventSourceLike {
  onopen: ((ev: unknown) => void) | null;
  onerror: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: string }) => void) | null;
  close(): void;
}

export interface RealtimeDeps {
  url: () => string;
  token: () => string | null;
  refresh: () => Promise<string | null>;
  onEvent: (e: Record<string, unknown>) => void;
  onStatus: (s: ConnStatus, retryInMs: number | null) => void;
  open?: (url: string) => EventSourceLike;
  now?: () => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (t: unknown) => void;
}

export class RealtimeConnection {
  private es: EventSourceLike | null = null;
  private attempt = 0;
  private failuresInRow = 0;
  private openedAt = 0;
  private retryTimer: unknown = null;
  private liveTimer: unknown = null;
  private tokenTimer: unknown = null;
  private stopped = true;
  private readonly d: Required<RealtimeDeps>;

  constructor(deps: RealtimeDeps) {
    this.d = {
      open: (u) => new EventSource(u) as unknown as EventSourceLike,
      now: () => Date.now(),
      setTimer: (fn, ms) => setTimeout(fn, ms),
      clearTimer: (t) => clearTimeout(t as ReturnType<typeof setTimeout>),
      ...deps,
    };
  }

  start() {
    this.stopped = false;
    this.connect();
  }

  stop() {
    this.stopped = true;
    this.teardown();
  }

  /** Rebuild the connection now (a new token arrived). */
  restart() {
    if (this.stopped) return;
    this.teardown();
    this.connect();
  }

  private teardown() {
    if (this.es) { this.es.onopen = this.es.onerror = this.es.onmessage = null; this.es.close(); this.es = null; }
    if (this.retryTimer !== null) { this.d.clearTimer(this.retryTimer); this.retryTimer = null; }
    if (this.liveTimer !== null) { this.d.clearTimer(this.liveTimer); this.liveTimer = null; }
    if (this.tokenTimer !== null) { this.d.clearTimer(this.tokenTimer); this.tokenTimer = null; }
  }

  private connect() {
    this.d.onStatus('connecting', null);
    const es = this.d.open(this.d.url());
    this.es = es;
    es.onopen = () => {
      this.openedAt = this.d.now();
      // "live" only once the stream has stayed open: a server without Redis opens and closes at once,
      // and reporting live in between would pause the polling fallback every cycle
      this.liveTimer = this.d.setTimer(() => { this.liveTimer = null; this.d.onStatus('live', null); }, SHORT_LIVED_MS);
    };
    es.onmessage = (ev) => {
      // any real traffic means the stream is good
      this.attempt = 0;
      this.failuresInRow = 0;
      if (this.liveTimer !== null) { this.d.clearTimer(this.liveTimer); this.liveTimer = null; this.d.onStatus('live', null); }
      try { this.d.onEvent(JSON.parse(ev.data)); } catch { /* keepalive or junk */ }
    };
    es.onerror = () => this.fail();
    this.armTokenTimer();
  }

  /**
   * Rebuild before the token expires. Long-lived tokens (a workspace session
   * lasts 30 days) exceed what setTimeout can hold (2^31-1 ms, ~24.8 days; a
   * larger delay fires at once), so the timer is capped and re-checks when it
   * fires early instead of refreshing.
   */
  private armTokenTimer() {
    const due = refreshDelay(this.d.token(), this.d.now());
    if (due === null) return;
    if (due > MAX_TIMER_MS) {
      this.tokenTimer = this.d.setTimer(() => { this.tokenTimer = null; this.armTokenTimer(); }, MAX_TIMER_MS);
      return;
    }
    // already inside the lead time (the refresh gave the same token back): try again in a minute, not in a loop
    const delay = due > 0 ? due : RETRY_REFRESH_MS;
    this.tokenTimer = this.d.setTimer(() => {
      this.tokenTimer = null;
      // the new token comes back through the auth context, which calls restart();
      // restart here as well in case the identity has no refresher
      void this.d.refresh().finally(() => this.restart());
    }, delay);
  }

  private fail() {
    if (this.stopped) return;
    const lived = this.openedAt ? this.d.now() - this.openedAt : 0;
    this.openedAt = 0;
    this.teardown();
    if (lived >= SHORT_LIVED_MS) { this.attempt = 0; this.failuresInRow = 0; }
    this.failuresInRow += 1;
    const wait = backoff(this.attempt);
    this.attempt += 1;
    this.d.onStatus('offline', wait);
    const again = () => { this.retryTimer = null; if (!this.stopped) this.connect(); };
    if (this.failuresInRow === 2) {
      this.retryTimer = this.d.setTimer(() => { void this.d.refresh().finally(again); }, wait);
    } else {
      this.retryTimer = this.d.setTimer(again, wait);
    }
  }
}
