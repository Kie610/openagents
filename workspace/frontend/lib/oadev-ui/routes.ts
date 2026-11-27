/**
 * OAdev new UI — every screen has a URL (U0b).
 *
 *   /w/{ws}                         home
 *   /w/{ws}/inbox                   inbox (U2)
 *   /w/{ws}/other                   conversations outside projects
 *   /w/{ws}/c/{channel}             a conversation (outside a project)
 *   /w/{ws}/p/{pid}                 project overview
 *   /w/{ws}/p/{pid}/c/{channel}     a conversation inside a project (threads too)
 *   /w/{ws}/p/{pid}/{section}       tasks | issues | docs | team | workflows
 *   /w/{ws}/p/{pid}/tasks/{tid}     one task (U1)
 *
 * Query parameters keep the rest of the state in the URL (U1): ?view=kanban|wbs,
 * ?parent=<tid>, ?sel=<tid>, ?tab=plan|deliverables|audit, ?new=task|project.
 *
 * Channels are addressed by name (as in the legacy UI's /{ws}/threads/{name}).
 */

export const SECTIONS = ['tasks', 'issues', 'docs', 'team', 'workflows'] as const;
export type Section = (typeof SECTIONS)[number];

export type ScreenKind =
  | 'home' | 'inbox' | 'other' | 'cross' | 'conversation' | 'overview' | 'task' | Section | 'unknown';

export interface Screen {
  kind: ScreenKind;
  ws: string;
  projectId?: string;
  channel?: string;
  taskId?: string;
}

const enc = encodeURIComponent;

export type BoardView = 'kanban' | 'wbs' | 'gantt' | 'metrics';
export const BOARD_VIEWS: readonly BoardView[] = ['kanban', 'wbs', 'gantt', 'metrics'];

export const paths = {
  home: (ws: string) => `/w/${enc(ws)}`,
  inbox: (ws: string) => `/w/${enc(ws)}/inbox`,
  cross: (ws: string) => `/w/${enc(ws)}/overview`,
  other: (ws: string) => `/w/${enc(ws)}/other`,
  channel: (ws: string, channel: string, projectId?: string) =>
    projectId ? `/w/${enc(ws)}/p/${enc(projectId)}/c/${enc(channel)}` : `/w/${enc(ws)}/c/${enc(channel)}`,
  project: (ws: string, projectId: string) => `/w/${enc(ws)}/p/${enc(projectId)}`,
  section: (ws: string, projectId: string, section: Section) => `/w/${enc(ws)}/p/${enc(projectId)}/${section}`,
  tasks: (ws: string, projectId: string, q: { view?: BoardView; parent?: string; sel?: string; range?: string } = {}) => {
    const p = new URLSearchParams();
    if (q.view && q.view !== 'kanban') p.set('view', q.view);
    if (q.parent) p.set('parent', q.parent);
    if (q.sel) p.set('sel', q.sel);
    if (q.range && q.range !== '30d') p.set('range', q.range);
    const qs = p.toString();
    return `/w/${enc(ws)}/p/${enc(projectId)}/tasks${qs ? `?${qs}` : ''}`;
  },
  task: (ws: string, projectId: string, taskId: string, tab?: string) =>
    `/w/${enc(ws)}/p/${enc(projectId)}/tasks/${enc(taskId)}${tab && tab !== 'plan' ? `?tab=${tab}` : ''}`,
  /** The same place in the legacy UI (`?legacy=1` opens it once without changing the setting). */
  legacy: (ws: string, channel?: string) =>
    channel ? `/${enc(ws)}/threads/${enc(channel)}?legacy=1` : `/${enc(ws)}?legacy=1`,
};

export function isSection(value: string | undefined): value is Section {
  return !!value && (SECTIONS as readonly string[]).includes(value);
}

/** Parse a pathname of the new UI. Anything that does not match is `unknown`. */
export function parseScreen(pathname: string): Screen | null {
  const parts = pathname.split('?')[0].split('/').filter(Boolean).map((p) => {
    try { return decodeURIComponent(p); } catch { return p; }
  });
  if (parts[0] !== 'w' || !parts[1]) return null;
  const ws = parts[1];
  const rest = parts.slice(2);
  if (rest.length === 0) return { kind: 'home', ws };
  if (rest.length === 1 && rest[0] === 'inbox') return { kind: 'inbox', ws };
  if (rest.length === 1 && rest[0] === 'other') return { kind: 'other', ws };
  if (rest.length === 1 && rest[0] === 'overview') return { kind: 'cross', ws };
  if (rest.length === 2 && rest[0] === 'c') return { kind: 'conversation', ws, channel: rest[1] };
  if (rest[0] === 'p' && rest[1]) {
    const projectId = rest[1];
    if (rest.length === 2) return { kind: 'overview', ws, projectId };
    if (rest.length === 4 && rest[2] === 'c') return { kind: 'conversation', ws, projectId, channel: rest[3] };
    if (rest.length === 3 && isSection(rest[2])) return { kind: rest[2], ws, projectId };
    if (rest.length === 4 && rest[2] === 'tasks') return { kind: 'task', ws, projectId, taskId: rest[3] };
  }
  return { kind: 'unknown', ws };
}

/** Where a legacy-UI path goes in the new UI (used by the shell switch). */
export function newPathForLegacy(pathname: string): string | null {
  const parts = pathname.split('?')[0].split('/').filter(Boolean);
  if (!parts[0] || parts[0] === 'w') return null;
  const ws = decodeURIComponent(parts[0]);
  if (parts[1] === 'threads' && parts[2]) return paths.channel(ws, decodeURIComponent(parts[2]));
  return paths.home(ws);
}
