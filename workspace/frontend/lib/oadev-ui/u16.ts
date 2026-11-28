/**
 * OAdev new UI — U16 drag-and-drop arrangement (Kie 2026-11-29).
 *
 *  - Projects on the rail and their folders: the person's own (the U11-6 personal setting oadev_project_folders).
 *  - Categories and channels of a project: shared by the project (PUT /v1/projects/{pid}/categories/order, which
 *    takes the whole layout at once; project owner / admin only).
 */
import { EMPTY_FOLDERS, railEntries, type Folders } from './u11';
import type { Sidebar } from './client';

// ---------------------------------------------------------------- U16-1 the rail

export type RailDrag = { kind: 'project'; pid: string } | { kind: 'folder'; id: string };
/** Where a drop lands: among the rail's entries (before an entry key "p:id" / "f:id", or at the end), or inside a folder. */
export type RailDest = { zone: 'top'; before: string | null } | { zone: 'folder'; id: string; before: string | null };

const keyOf = (d: RailDrag) => (d.kind === 'project' ? `p:${d.pid}` : `f:${d.id}`);

/**
 * The rail after a drag. The saved order is settled to what is on screen first (so nothing jumps), the dragged entry
 * is taken out of wherever it was (the top level or a folder), then put at the drop place. A folder cannot go into a
 * folder; dropping an entry on itself changes nothing.
 */
export function moveOnRail(shown: string[], f: Folders = EMPTY_FOLDERS, drag: RailDrag, dest: RailDest): Folders {
  const entries = railEntries(shown, f);
  const order = entries.map((e) => (e.kind === 'folder' ? `f:${e.folder.id}` : `p:${e.id}`));
  let folders = f.folders.map((x) => ({ ...x, projects: [...x.projects] }));   // projects not shown now (closed) stay where they were
  const key = keyOf(drag);
  if (drag.kind === 'folder' && dest.zone === 'folder') return { folders: f.folders, order };
  if (dest.zone === 'top' && dest.before === key) return { folders, order };
  if (dest.zone === 'folder' && drag.kind === 'project' && dest.before === drag.pid) return { folders, order };
  // take it out
  const rest = order.filter((o) => o !== key);
  if (drag.kind === 'project') folders = folders.map((x) => ({ ...x, projects: x.projects.filter((p) => p !== drag.pid) }));
  // put it in
  if (dest.zone === 'top') {
    const at = dest.before ? rest.indexOf(dest.before) : -1;
    rest.splice(at < 0 ? rest.length : at, 0, key);
    return { folders, order: rest };
  }
  if (drag.kind !== 'project') return { folders, order };
  folders = folders.map((x) => {
    if (x.id !== dest.id) return x;
    const ps = [...x.projects];
    const at = dest.before ? ps.indexOf(dest.before) : -1;
    ps.splice(at < 0 ? ps.length : at, 0, drag.pid);
    return { ...x, projects: ps };
  });
  return { folders, order: rest };
}

/** One step up or down among its neighbours (the menu's 上へ／下へ, for keyboard users): at the top level or inside its folder. */
export function stepOnRail(shown: string[], f: Folders, drag: RailDrag, dir: -1 | 1): Folders {
  const entries = railEntries(shown, f);
  if (drag.kind === 'project') {
    const home = f.folders.find((x) => x.projects.includes(drag.pid));
    if (home) {
      const ps = home.projects.filter((p) => shown.includes(p));
      const i = ps.indexOf(drag.pid);
      const j = i + dir;
      if (j < 0 || j >= ps.length) return f;
      return moveOnRail(shown, f, drag, { zone: 'folder', id: home.id, before: dir < 0 ? ps[j] : ps[j + 1] ?? null });
    }
  }
  const order = entries.map((e) => (e.kind === 'folder' ? `f:${e.folder.id}` : `p:${e.id}`));
  const i = order.indexOf(keyOf(drag));
  const j = i + dir;
  if (i < 0 || j < 0 || j >= order.length) return f;
  return moveOnRail(shown, f, drag, { zone: 'top', before: dir < 0 ? order[j] : order[j + 1] ?? null });
}

// ---------------------------------------------------------------- U16-2 categories and channels

export type SideDrag = { kind: 'channel'; id: string } | { kind: 'category'; id: string };
/** A channel lands in a category (null = uncategorized) before a channel (or at the end); a category before a category. */
export type SideDest = { category: string | null; before: string | null };
export interface LayoutEntry { id: string; channels: string[] }
/** The uncategorized section in a layout (always last); Kie 2026-11-29 case B: its order is kept too (k018). */
export const UNCAT = '__uncategorized';

/** The layout as it is now: the categories, then the uncategorized section. */
export function layoutOf(side: Pick<Sidebar, 'categories'> & Partial<Pick<Sidebar, 'uncategorized'>>): LayoutEntry[] {
  return [...side.categories.map((c) => ({ id: c.id, channels: c.channels.map((ch) => ch.id) })),
    { id: UNCAT, channels: (side.uncategorized ?? []).map((ch) => ch.id) }];
}

/** What the order API takes: the categories, and the uncategorized channels top to bottom. */
export function orderBody(layout: LayoutEntry[]): { categories: LayoutEntry[]; uncategorized: string[] } {
  return { categories: layout.filter((e) => e.id !== UNCAT), uncategorized: layout.find((e) => e.id === UNCAT)?.channels ?? [] };
}

/**
 * The layout after a drag. A channel leaves its section and goes to the drop place (a category, or the
 * uncategorized section, which keeps its order too). A category moves before another category, or to the end of the
 * categories; the uncategorized section stays last.
 */
export function moveInSidebar(layout: LayoutEntry[], drag: SideDrag, dest: SideDest): LayoutEntry[] {
  if (drag.kind === 'category') {
    if (dest.before === drag.id || drag.id === UNCAT) return layout;
    const moving = layout.find((c) => c.id === drag.id);
    if (!moving) return layout;
    const rest = layout.filter((c) => c.id !== drag.id);
    const end = rest.findIndex((c) => c.id === UNCAT);
    const at = dest.before && dest.before !== UNCAT ? rest.findIndex((c) => c.id === dest.before) : -1;
    rest.splice(at >= 0 ? at : end >= 0 ? end : rest.length, 0, moving);
    return rest;
  }
  if (dest.before === drag.id) return layout;
  const out = layout.map((c) => ({ id: c.id, channels: c.channels.filter((ch) => ch !== drag.id) }));
  const target = dest.category ?? UNCAT;
  if (!out.some((c) => c.id === target)) out.push({ id: target, channels: [] });
  return out.map((c) => {
    if (c.id !== target) return c;
    const chs = [...c.channels];
    const at = dest.before ? chs.indexOf(dest.before) : -1;
    chs.splice(at < 0 ? chs.length : at, 0, drag.id);
    return { ...c, channels: chs };
  });
}

/** Whether a layout differs from the current one (no save for a drop that changes nothing). */
export function sameLayout(a: LayoutEntry[], b: LayoutEntry[]): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/**
 * The column as it will be after a save, shown at once (the server's answer replaces it). Uncategorized channels are
 * sorted as the server sorts them: the brief channel, the notification channel, then by name.
 */
export function applyLayout(side: Sidebar, layout: LayoutEntry[]): Sidebar {
  const all = new Map([...side.categories.flatMap((c) => c.channels), ...side.uncategorized].map((ch) => [ch.id, ch] as const));
  const byCat = new Map(side.categories.map((c) => [c.id, c] as const));
  const placed = new Set(layout.filter((e) => e.id !== UNCAT).flatMap((e) => e.channels));
  const categories = layout.filter((e) => byCat.has(e.id)).map((e, i) => ({
    ...byCat.get(e.id)!, position: i + 1, channels: e.channels.map((id) => all.get(id)).filter((x): x is NonNullable<typeof x> => !!x),
  }));
  // the uncategorized section in its arranged order; any it does not list follow (as the server does)
  const listed = layout.find((e) => e.id === UNCAT)?.channels ?? [];
  const loose = [...all.values()].filter((ch) => !placed.has(ch.id));
  const rank = new Map(listed.map((id, i) => [id, i] as const));
  const uncategorized = loose.sort((a, b) => (rank.get(a.id) ?? 1e9) - (rank.get(b.id) ?? 1e9));
  return { ...side, categories, uncategorized };
}
