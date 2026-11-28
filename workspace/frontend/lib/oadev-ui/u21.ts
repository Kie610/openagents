/**
 * U21 (Kie 2026-11-29): pinned posts of a channel, as in Slack / Teams.
 *
 * Proposed with bit (decisions 2 and 3 in the recommended form; the store, decision 1, waits for Kie because of
 * its migration): a channel's pins are shared; whoever may post in the channel pins and unpins; at most PIN_LIMIT
 * per channel; pinning posts no notice — the list shows who pinned and when.
 *
 * The screen asks the server for a channel's pins; until the server has them (404), pinning is simply not offered.
 */
import type { ONMEvent } from '../types';

export const PIN_LIMIT = 50;

export interface PinRow {
  event_id: string;
  pinned_by: string;
  pinned_at: string;
  /** the post itself when the server has it (it may be older than the loaded conversation) */
  event?: ONMEvent | null;
}

/** Newest pin first. */
export function sortPins(rows: PinRow[]): PinRow[] {
  return [...rows].sort((a, b) => (Date.parse(b.pinned_at) || 0) - (Date.parse(a.pinned_at) || 0));
}

export function pinnedIds(rows: PinRow[] | undefined): Set<string> {
  return new Set((rows ?? []).map((r) => r.event_id));
}

/** Whether one more pin fits in the channel. */
export function canPinMore(rows: PinRow[] | undefined): boolean {
  return (rows?.length ?? 0) < PIN_LIMIT;
}

/** A pinned post's line for the list: its text on one line, cut to `max` characters. */
export function pinLine(e: ONMEvent | null | undefined, max = 90): string {
  const content = (((e?.payload || {}) as Record<string, unknown>).content as string | undefined) ?? '';
  const one = content.replace(/^>.*$/gm, '').replace(/\s+/g, ' ').trim();
  return one.length > max ? `${one.slice(0, max).trimEnd()}…` : one;
}

/** The list after pinning or unpinning one post here (shown at once; the server's answer replaces it). */
export function applyPin(rows: PinRow[] | undefined, e: ONMEvent, on: boolean, by: string, at = new Date().toISOString()): PinRow[] {
  const rest = (rows ?? []).filter((r) => r.event_id !== e.id);
  return on ? [{ event_id: e.id, pinned_by: by, pinned_at: at, event: e }, ...rest] : rest;
}
