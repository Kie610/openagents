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
  messages: (s: Scope, channel: string) => [...base(s), 'messages', channel] as const,
  shell: (s: Scope) => [...base(s), 'setting', 'oadev_ui'] as const,
};
