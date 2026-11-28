/**
 * OAdev new UI — right panel rules (B2, decided 2026-11-27).
 *
 *  - conversation (and task detail, U1): open
 *  - boards / cross views (kanban, WBS, gantt, home): closed; open when something is selected
 *  - inbox: closed; opens as a preview when a row is selected (U2)
 *  - narrower than 1280px: closed (and shown as an overlay when asked for)
 *  - the choice is remembered per screen kind
 */
import type { ScreenKind } from './routes';

export const WIDE_MIN = 1280;
export const NARROW_MAX = 760;

const OPEN_BY_DEFAULT: ReadonlySet<ScreenKind> = new Set<ScreenKind>(['conversation', 'task', 'doc']);
/** Screens that have something to show on the right at all. */
const HAS_PANEL: ReadonlySet<ScreenKind> = new Set<ScreenKind>(['conversation', 'task', 'tasks', 'inbox', 'issues', 'cross', 'doc', 'docs', 'knowledge', 'agents', 'team', 'workflows', 'home']);
/** Boards: the panel shows the selected item, so it opens only with a selection. */
const NEEDS_SELECTION: ReadonlySet<ScreenKind> = new Set<ScreenKind>(['tasks', 'inbox', 'issues', 'cross', 'docs', 'knowledge', 'agents', 'team', 'workflows', 'home']);   // inbox: preview of the selected row (B2)

export type PanelMemory = Partial<Record<ScreenKind, boolean>>;

export function hasPanel(kind: ScreenKind, selected = false): boolean {
  return HAS_PANEL.has(kind) && (!NEEDS_SELECTION.has(kind) || selected);
}

/** Whether the panel shows docked (part of the grid) for this kind and width. */
export function panelDocked(kind: ScreenKind, width: number, memory: PanelMemory, selected = false): boolean {
  if (!hasPanel(kind, selected) || width < WIDE_MIN) return false;
  if (NEEDS_SELECTION.has(kind)) return memory[kind] ?? true;   // selecting a card is asking for it
  return memory[kind] ?? OPEN_BY_DEFAULT.has(kind);
}

export function layoutMode(width: number): 'wide' | 'medium' | 'narrow' {
  if (width < NARROW_MAX) return 'narrow';
  if (width < WIDE_MIN) return 'medium';
  return 'wide';
}

const STORAGE_KEY = 'oadev-ui.panel';

export function loadPanelMemory(storage: Pick<Storage, 'getItem'> | null): PanelMemory {
  try {
    const raw = storage?.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    if (!parsed || typeof parsed !== 'object') return {};
    return Object.fromEntries(Object.entries(parsed).filter(([, v]) => typeof v === 'boolean')) as PanelMemory;
  } catch {
    return {};
  }
}

export function savePanelMemory(storage: Pick<Storage, 'setItem'> | null, memory: PanelMemory): void {
  try { storage?.setItem(STORAGE_KEY, JSON.stringify(memory)); } catch { /* private mode */ }
}
