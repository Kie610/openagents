/**
 * OAdev new UI — every screen has a URL (U0b).
 *
 *   /w/{ws}                         home
 *   /w/{ws}/inbox                   inbox (U2)
 *   /w/{ws}/other                   conversations outside projects
 *   /w/{ws}/c/{channel}             a conversation (outside a project)
 *   /w/{ws}/p/{pid}                 project overview
 *   /w/{ws}/p/{pid}/c/{channel}     a conversation inside a project (threads too)
 *   /w/{ws}/p/{pid}/{section}       tasks | issues | docs | team | workflows | retro (U9)
 *   /w/{ws}/p/{pid}/tasks/{tid}     one task (U1)
 *   /w/{ws}/p/{pid}/docs/{doc}      one document (U6)
 *   /w/{ws}/overview                cross-project overview (U5)
 *   /w/{ws}/knowledge[/{id}]        knowledge (U6, workspace-wide)
 *   /w/{ws}/agents                  the agent directory (U13 S15, workspace-wide; ?sel=<agent>&by=machine)
 *   /w/{ws}/settings/{section}      settings (U7): the whole screen, no rail / second column / right panel
 *
 * Query parameters keep the rest of the state in the URL (U1): ?view=kanban|wbs,
 * ?parent=<tid>, ?sel=<tid>, ?tab=plan|deliverables|audit, ?new=task|project.
 *
 * Channels are addressed by name (as in the legacy UI's /{ws}/threads/{name}).
 */

export const SECTIONS = ['tasks', 'issues', 'docs', 'team', 'workflows', 'retro'] as const;   // retro: U9 A-1
export type Section = (typeof SECTIONS)[number];

export type ScreenKind =
  | 'home' | 'inbox' | 'other' | 'cross' | 'knowledge' | 'knowledgeEntry' | 'agents' | 'settings' | 'conversation' | 'overview' | 'task' | 'doc' | Section | 'unknown';

export interface Screen {
  kind: ScreenKind;
  ws: string;
  projectId?: string;
  channel?: string;
  taskId?: string;
  /** a document (doc) or a knowledge entry (knowledgeEntry) */
  itemId?: string;
}

const enc = encodeURIComponent;

/** U12: the legacy settings hosted in the new UI (same pages, same backend APIs). Grouped in the nav below. */
export const LEGACY_SETTINGS = ['members', 'security', 'general', 'approvals', 'private-threads', 'devices', 'model-access', 'integrations',
  'profile', 'preferences', 'connected-apps'] as const;
export type LegacySettingsSection = (typeof LEGACY_SETTINGS)[number];
export const OADEV_SETTINGS = ['templates', 'envs', 'skills', 'principals'] as const;
export const SETTINGS = [...OADEV_SETTINGS, ...LEGACY_SETTINGS] as const;
export type SettingsSection = (typeof SETTINGS)[number];
export const isLegacySettings = (s: string): s is LegacySettingsSection => (LEGACY_SETTINGS as readonly string[]).includes(s);
/** The nav's groups, top to bottom. */
export const SETTINGS_GROUPS: { title: 'workspace' | 'personal' | 'oadev'; sections: readonly SettingsSection[] }[] = [
  { title: 'workspace', sections: ['members', 'security', 'general', 'approvals', 'private-threads', 'devices', 'model-access', 'integrations'] },
  { title: 'personal', sections: ['profile', 'preferences', 'connected-apps'] },
  { title: 'oadev', sections: OADEV_SETTINGS },
];

/** Kie 2026-11-28: the Gantt chart lives in the WBS (W1 timeline); the separate Gantt view is gone (?view=gantt → wbs). */
export type BoardView = 'kanban' | 'wbs' | 'metrics';
export const BOARD_VIEWS: readonly BoardView[] = ['kanban', 'wbs', 'metrics'];

export const paths = {
  home: (ws: string, q: { tab?: string; project?: string; range?: string; sel?: string } = {}) =>
    withQuery(`/w/${enc(ws)}`, { tab: q.tab === 'overview' ? undefined : q.tab, project: q.project, range: q.range && q.range !== '30d' ? q.range : undefined, sel: q.sel }),
  inbox: (ws: string) => `/w/${enc(ws)}/inbox`,
  /** the cross-project overview is the home's first tab (home v2); /overview still opens it */
  cross: (ws: string) => `/w/${enc(ws)}`,
  knowledge: (ws: string, q: { q?: string; folder?: string; sel?: string } = {}) => withQuery(`/w/${enc(ws)}/knowledge`, q),
  settings: (ws: string, section: SettingsSection = 'templates', q: { sel?: string; from?: string } = {}) =>
    withQuery(`/w/${enc(ws)}/settings/${section}`, q),
  agents: (ws: string, q: { sel?: string; by?: string; grow?: string } = {}) => withQuery(`/w/${enc(ws)}/agents`, { sel: q.sel, by: q.by === 'machine' ? 'machine' : undefined, grow: q.grow }),
  knowledgeEntry: (ws: string, id: string) => `/w/${enc(ws)}/knowledge/${enc(id)}`,
  docs: (ws: string, projectId: string, q: { kind?: string; q?: string; shared?: string; sel?: string; all?: string } = {}) =>
    withQuery(`/w/${enc(ws)}/p/${enc(projectId)}/docs`, q),
  doc: (ws: string, projectId: string, doc: string, q: { tab?: string; v?: string } = {}) =>
    withQuery(`/w/${enc(ws)}/p/${enc(projectId)}/docs/${enc(doc)}`, { tab: q.tab === 'body' ? undefined : q.tab, v: q.v }),
  team: (ws: string, projectId: string, q: { sel?: string; tab?: string } = {}) => withQuery(`/w/${enc(ws)}/p/${enc(projectId)}/team`, { sel: q.sel, tab: q.tab === 'org' ? 'org' : undefined }),
  workflows: (ws: string, projectId: string, q: { tab?: string; sel?: string } = {}) =>
    withQuery(`/w/${enc(ws)}/p/${enc(projectId)}/workflows`, { tab: q.tab === 'runs' ? undefined : q.tab, sel: q.sel }),
  other: (ws: string) => `/w/${enc(ws)}/other`,
  channel: (ws: string, channel: string, projectId?: string) =>
    projectId ? `/w/${enc(ws)}/p/${enc(projectId)}/c/${enc(channel)}` : `/w/${enc(ws)}/c/${enc(channel)}`,
  project: (ws: string, projectId: string) => `/w/${enc(ws)}/p/${enc(projectId)}`,
  section: (ws: string, projectId: string, section: Section) => `/w/${enc(ws)}/p/${enc(projectId)}/${section}`,
  tasks: (ws: string, projectId: string, q: { view?: BoardView; parent?: string; sel?: string; range?: string; open?: string; detail?: string } = {}) => {
    const p = new URLSearchParams();
    if (q.view && q.view !== 'kanban') p.set('view', q.view);
    if (q.parent) p.set('parent', q.parent);
    if (q.sel) p.set('sel', q.sel);
    if (q.open) p.set('open', q.open);   // U9 B-7: the WBS keeps what is expanded when a row is chosen
    if (q.range && q.range !== '30d') p.set('range', q.range);
    if (q.detail) p.set('detail', q.detail);   // Kie 2026-12-01: the card's detail icon opens the task in a large dialog
    const qs = p.toString();
    return `/w/${enc(ws)}/p/${enc(projectId)}/tasks${qs ? `?${qs}` : ''}`;
  },
  task: (ws: string, projectId: string, taskId: string, tab?: string) =>
    `/w/${enc(ws)}/p/${enc(projectId)}/tasks/${enc(taskId)}${tab && tab !== 'plan' ? `?tab=${tab}` : ''}`,
};

function withQuery(path: string, q: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v) p.set(k, v);
  const qs = p.toString();
  return qs ? `${path}?${qs}` : path;
}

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
  if (rest.length === 1 && rest[0] === 'knowledge') return { kind: 'knowledge', ws };
  if (rest.length === 1 && rest[0] === 'agents') return { kind: 'agents', ws };
  if (rest[0] === 'settings' && rest.length <= 2) return { kind: 'settings', ws, itemId: (SETTINGS as readonly string[]).includes(rest[1] || '') ? rest[1] : 'templates' };
  if (rest.length === 2 && rest[0] === 'knowledge') return { kind: 'knowledgeEntry', ws, itemId: rest[1] };
  if (rest.length === 2 && rest[0] === 'c') return { kind: 'conversation', ws, channel: rest[1] };
  if (rest[0] === 'p' && rest[1]) {
    const projectId = rest[1];
    if (rest.length === 2) return { kind: 'overview', ws, projectId };
    if (rest.length === 4 && rest[2] === 'c') return { kind: 'conversation', ws, projectId, channel: rest[3] };
    if (rest.length === 3 && isSection(rest[2])) return { kind: rest[2], ws, projectId };
    if (rest.length === 4 && rest[2] === 'tasks') return { kind: 'task', ws, projectId, taskId: rest[3] };
    if (rest.length === 4 && rest[2] === 'docs') return { kind: 'doc', ws, projectId, itemId: rest[3] };
  }
  return { kind: 'unknown', ws };
}

/** Where a legacy-UI path goes in the new UI (every legacy workspace page is sent here, stage 2). */
export function newPathForLegacy(pathname: string): string | null {
  const parts = pathname.split('?')[0].split('/').filter(Boolean);
  if (!parts[0] || parts[0] === 'w') return null;
  const ws = decodeURIComponent(parts[0]);
  if (parts[1] === 'threads' && parts[2]) return paths.channel(ws, decodeURIComponent(parts[2]));
  return paths.home(ws);
}
