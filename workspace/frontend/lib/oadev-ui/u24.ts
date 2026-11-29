/**
 * U24 (Kie 2026-11-29; bit settled P1–P3): a busy channel is read a piece at a time, as Discord does.
 *
 *   P1  the newest FIRST posts first, then CHUNK at a time, older or newer
 *   P2  at most KEEP posts are held; past that the far side is dropped (read again when the reader returns)
 *   P3  no landing on the first unread post this time
 *
 * A conversation is a window of the channel's history:
 *   hasMore  older posts exist before the window
 *   atHead   the window reaches the newest post — live posts are added to it; when false (the reader jumped
 *            back to an old post, or the newest end was dropped) live posts are only counted (pendingNew) and
 *            「最新へ戻る」 reads the newest posts again
 */
import type { ONMEvent } from '../types';
import { mergeEvents, type Conversation } from './messages';

export const FIRST = 50;
export const CHUNK = 50;
export const KEEP = 300;
/** posts read on each side of a post jumped to */
export const AROUND = 25;

export function isAtHead(c: Conversation | undefined): boolean {
  return c?.atHead !== false;
}

/** A live post (SSE / poll): added at the head, only counted when the window is somewhere older. */
export function addLive(c: Conversation, incoming: ONMEvent[]): Conversation {
  if (!incoming.length) return c;
  if (isAtHead(c)) return { ...c, events: mergeEvents(c.events, incoming) };
  const known = new Set(c.events.map((e) => e.id));
  const fresh = incoming.filter((e) => !known.has(e.id));
  return fresh.length ? { ...c, pendingNew: (c.pendingNew ?? 0) + fresh.length } : c;
}

/** Older posts read in front of the window; past KEEP the newest end is dropped and the window leaves the head. */
export function addOlder(c: Conversation, older: ONMEvent[], hasMore: boolean): Conversation {
  const events = mergeEvents(c.events, older);
  if (events.length <= KEEP) return { ...c, events, hasMore };
  return { ...c, events: events.slice(0, KEEP), hasMore, atHead: false };
}

/** Newer posts read behind the window (it was away from the head); past KEEP the oldest end is dropped. */
export function addNewer(c: Conversation, newer: ONMEvent[], reachedHead: boolean): Conversation {
  let events = mergeEvents(c.events, newer);
  let hasMore = c.hasMore;
  if (events.length > KEEP) {
    events = events.slice(events.length - KEEP);
    hasMore = true;
  }
  return reachedHead ? { events, hasMore, atHead: true } : { ...c, events, hasMore, atHead: false };
}

/** The window around a post jumped to: the posts before it (with it) and after it. */
export function aroundWindow(before: ONMEvent[], beforeHasMore: boolean, after: ONMEvent[]): Conversation {
  const reachedHead = after.length < AROUND;
  return { events: mergeEvents(before, after), hasMore: beforeHasMore, atHead: reachedHead };
}

/**
 * Where the reader's eye is, to keep it in place while posts are added or dropped elsewhere: the first post
 * whose bottom is below the scroller's top, and its distance from that top.
 */
export function anchorOf(scroller: HTMLElement): { id: string; offset: number } | null {
  const top = scroller.getBoundingClientRect().top;
  for (const el of Array.from(scroller.querySelectorAll<HTMLElement>('[data-event-id]'))) {
    const r = el.getBoundingClientRect();
    if (r.bottom > top) return { id: el.dataset.eventId as string, offset: r.top - top };
  }
  return null;
}

/** Put the anchored post back where it was (after posts were added above it or dropped). */
export function restoreAnchor(scroller: HTMLElement, a: { id: string; offset: number }): boolean {
  const el = scroller.querySelector<HTMLElement>(`[data-event-id="${CSS.escape(a.id)}"]`);
  if (!el) return false;
  const top = scroller.getBoundingClientRect().top;
  scroller.scrollTop += (el.getBoundingClientRect().top - top) - a.offset;
  return true;
}
