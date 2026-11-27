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
 *
 * Channels are addressed by name (as in the legacy UI's /{ws}/threads/{name}).
 */

export const SECTIONS = ['tasks', 'issues', 'docs', 'team', 'workflows'] as const;
export type Section = (typeof SECTIONS)[number];

export type ScreenKind =
  | 'home' | 'inbox' | 'other' | 'conversation' | 'overview' | Section | 'unknown';

export interface Screen {
  kind: ScreenKind;
  ws: string;
  projectId?: string;
  channel?: string;
}

const enc = encodeURIComponent;

export const paths = {
  home: (ws: string) => `/w/${enc(ws)}`,
  inbox: (ws: string) => `/w/${enc(ws)}/inbox`,
  other: (ws: string) => `/w/${enc(ws)}/other`,
  channel: (ws: string, channel: string, projectId?: string) =>
    projectId ? `/w/${enc(ws)}/p/${enc(projectId)}/c/${enc(channel)}` : `/w/${enc(ws)}/c/${enc(channel)}`,
  project: (ws: string, projectId: string) => `/w/${enc(ws)}/p/${enc(projectId)}`,
  section: (ws: string, projectId: string, section: Section) => `/w/${enc(ws)}/p/${enc(projectId)}/${section}`,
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
  if (rest.length === 2 && rest[0] === 'c') return { kind: 'conversation', ws, channel: rest[1] };
  if (rest[0] === 'p' && rest[1]) {
    const projectId = rest[1];
    if (rest.length === 2) return { kind: 'overview', ws, projectId };
    if (rest.length === 4 && rest[2] === 'c') return { kind: 'conversation', ws, projectId, channel: rest[3] };
    if (rest.length === 3 && isSection(rest[2])) return { kind: rest[2], ws, projectId };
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
