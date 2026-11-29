/**
 * OAdev new UI — the conversation cache: one list per channel, oldest first,
 * fed by the history load, "load older", the SSE stream and the polling
 * fallback. Merging is by event id, so the same event from two paths shows once.
 */
import type { ONMEvent } from '@/lib/types';

export interface Conversation {
  events: ONMEvent[];
  /** More history exists before events[0]. */
  hasMore: boolean;
  /** U24: the window reaches the newest post (undefined = yes). False after a jump back or once the newest end was dropped. */
  atHead?: boolean;
  /** U24: live posts that arrived while the window was away from the head (shown as a count, not added). */
  pendingNew?: number;
}

export function mergeEvents(existing: ONMEvent[], incoming: ONMEvent[]): ONMEvent[] {
  if (incoming.length === 0) return existing;
  const byId = new Map<string, ONMEvent>();
  for (const e of existing) byId.set(e.id, e);
  for (const e of incoming) byId.set(e.id, e);
  return [...byId.values()].sort((a, b) => (a.timestamp - b.timestamp) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
}

/** Ids of recalled messages (a `workspace.message.recalled` event hides its original). */
export function recalledIds(events: ONMEvent[]): Set<string> {
  const out = new Set<string>();
  for (const e of events) {
    if (e.type === 'workspace.message.recalled') {
      const id = ((e.payload || {}) as Record<string, unknown>).recalled_message_id;
      if (typeof id === 'string') out.add(id);
    }
  }
  return out;
}
