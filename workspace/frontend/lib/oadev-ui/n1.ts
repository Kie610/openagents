/**
 * Notify redesign N1 (Kie 2026-11-30): one badge language everywhere. A cell is {red, blue}: something that needs
 * this person is a red count, an ordinary notice is a blue dot with no number, and red wins when both are there.
 * Home, the rail (projects, folders), the second column (tasks, channels) and the inbox read the server's
 * `counts.signals` — never a count of their own.
 */
import type { InboxItem } from './client';

export interface SignalCell { red: number; blue: boolean }
export interface Signals {
  home: SignalCell;
  projects: Record<string, SignalCell>;
  channels: Record<string, SignalCell>;
  tasks: Record<string, SignalCell>;
  project_tasks?: Record<string, SignalCell>;
  sections: { action: number; stopped: number; info: number };
  kinds: Record<string, number>;
}

export type Badge = { tone: 'red'; n: number } | { tone: 'blue' } | null;

/** What a badge shows for a cell: red with the count, else a blue dot, else nothing. */
export function badgeOf(cell: SignalCell | null | undefined): Badge {
  if (!cell) return null;
  if (cell.red > 0) return { tone: 'red', n: cell.red };
  if (cell.blue) return { tone: 'blue' };
  return null;
}

/** Several cells as one (a folder of projects): red adds up, blue if any. */
export function mergeCells(cells: (SignalCell | null | undefined)[]): SignalCell {
  return cells.reduce<SignalCell>((acc, c) => ({ red: acc.red + (c?.red ?? 0), blue: acc.blue || !!c?.blue }), { red: 0, blue: false });
}

export type Section = 'action' | 'stopped' | 'info';
export const SECTIONS: Section[] = ['action', 'stopped', 'info'];

/** The inbox rows by section, in the server's order (action → stopped → notices, read notices last). */
export function bySection(items: InboxItem[]): Record<Section, InboxItem[]> {
  const out: Record<Section, InboxItem[]> = { action: [], stopped: [], info: [] };
  for (const it of items) out[(it.section as Section) ?? (it.kind === 'mention' ? 'info' : 'action')].push(it);
  return out;
}
