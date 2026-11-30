/**
 * OAdev new UI — TanStack Query keys, defined in one place (U5).
 *
 * Every key starts with ['oadev-ui', workspace, principal] so caches never mix
 * across workspaces or signed-in people. Invalidation from realtime events
 * (realtime.ts) maps onto these prefixes.
 */
export type Scope = { ws: string; who: string };

const base = (s: Scope) => ['oadev-ui', s.ws, s.who] as const;

export const qk = {
  all: (s: Scope) => base(s),
  projects: (s: Scope) => [...base(s), 'projects'] as const,
  project: (s: Scope, pid: string) => [...base(s), 'project', pid] as const,
  sidebar: (s: Scope, pid: string) => [...base(s), 'project', pid, 'sidebar'] as const,
  discover: (s: Scope) => [...base(s), 'discover'] as const,
  // speed-up (Kie 2026-11-30): every project's channel names in one request (Ctrl+K, 「その他」)
  channelIndex: (s: Scope) => [...base(s), 'channel-index'] as const,
  messages: (s: Scope, channel: string) => [...base(s), 'messages', channel] as const,
  shell: (s: Scope) => [...base(s), 'setting', 'oadev_ui'] as const,
  // U1: everything of a project sits under its prefix, so oadev.changed for the project refreshes it
  detail: (s: Scope, pid: string) => [...base(s), 'project', pid, 'detail'] as const,
  tasks: (s: Scope, pid: string) => [...base(s), 'project', pid, 'tasks'] as const,
  task: (s: Scope, pid: string, tid: string) => [...base(s), 'project', pid, 'task', tid] as const,
  plan: (s: Scope, pid: string, tid: string) => [...base(s), 'project', pid, 'plan', tid] as const,
  deliverables: (s: Scope, pid: string, tid: string) => [...base(s), 'project', pid, 'deliverables', tid] as const,
  audit: (s: Scope, pid: string, tid: string) => [...base(s), 'project', pid, 'audit', tid] as const,
  approval: (s: Scope, id: string) => [...base(s), 'approval', id] as const,
  routing: (s: Scope, eventId: string) => [...base(s), 'routing', eventId] as const,
  // U2: one prefix for the inbox; the rail badge and every screen count read the same API
  inbox: (s: Scope, q: { kind?: string; project?: string; section?: string } = {}) => [...base(s), 'inbox', q.kind ?? '', q.project ?? '', q.section ?? ''] as const,
  home: (s: Scope, since: string) => [...base(s), 'home', since] as const,
  // U3: a project's issues sit under the project prefix, so oadev.changed refreshes them too
  docs: (s: Scope, pid: string, q: string) => [...base(s), 'project', pid, 'docs', q] as const,
  doc: (s: Scope, pid: string, doc: string, v: number | string) => [...base(s), 'project', pid, 'doc', doc, v] as const,
  knowledge: (s: Scope) => [...base(s), 'knowledge'] as const,
  agents: (s: Scope) => [...base(s), 'agents'] as const,   // U13: the directory
  knowledgeEntry: (s: Scope, id: string) => [...base(s), 'knowledge', id] as const,
  search: (s: Scope, q: string, project: string, kinds: string) => [...base(s), 'search', q, project, kinds] as const,
  assignments: (s: Scope, pid: string) => [...base(s), 'project', pid, 'assignments'] as const,
  workflows: (s: Scope, pid: string) => [...base(s), 'project', pid, 'workflows'] as const,
  runs: (s: Scope, pid: string) => [...base(s), 'project', pid, 'runs'] as const,
  run: (s: Scope, pid: string, rid: string) => [...base(s), 'project', pid, 'run', rid] as const,
  settings: (s: Scope, ...rest: string[]) => [...base(s), 'settings', ...rest] as const,
  metrics: (s: Scope, pid: string, range: string) => [...base(s), 'project', pid, 'metrics', range] as const,
  overview: (s: Scope) => [...base(s), 'project', '*overview'] as const,
  issues: (s: Scope, pid: string, q: { repo?: string; state?: string } = {}) => [...base(s), 'project', pid, 'issues', q.repo ?? '', q.state ?? 'open'] as const,
};
