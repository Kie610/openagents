/**
 * U19 (Kie 2026-11-29, k020): a project's organisation — roles (posts) in a tree, shown as a chart.
 *
 * Settled with Kie: a role always has a representative (required). A role bound to a phase (research / hearing /
 * design / implementation / test) reads its representative from that phase's assignment (the assignment stays
 * the single source); a role without a phase holds its representative itself. `@<handle>` in a project channel
 * reaches the representative only (T1, T4); with nobody on the role the post says so (T2, T3).
 */

export const ORG_MAX_DEPTH = 5;

export interface OrgPerson { member_id: string; kind: 'human' | 'agent'; ref: string; label: string; usable?: boolean }

export interface OrgUnit {
  id: string;
  parent_id: string | null;
  name: string;
  /** what follows @ to call the role (defaults to the name) */
  handle: string;
  position: number;
  phase: string | null;
  template_key: string | null;
  representative: OrgPerson | null;
  /** the phase's assignment state, for a role bound to a phase */
  assignment_status?: string | null;
  /** where the representative comes from: the phase's assignment, or the role itself */
  representative_from?: 'assignment' | 'role';
}

export interface OrgNode extends OrgUnit { children: OrgNode[]; depth: number }

/** The roles as a tree (siblings by position, then name); roles whose parent is missing become roots. */
export function buildTree(units: OrgUnit[]): OrgNode[] {
  const byParent = new Map<string | null, OrgUnit[]>();
  const ids = new Set(units.map((u) => u.id));
  for (const u of units) {
    const p = u.parent_id && ids.has(u.parent_id) ? u.parent_id : null;
    byParent.set(p, [...(byParent.get(p) ?? []), u]);
  }
  const make = (parent: string | null, depth: number, seen: Set<string>): OrgNode[] =>
    (byParent.get(parent) ?? [])
      .slice()
      .sort((a, b) => (a.position - b.position) || a.name.localeCompare(b.name, 'ja'))
      .filter((u) => !seen.has(u.id))
      .map((u) => {
        const next = new Set(seen).add(u.id);
        return { ...u, depth, children: make(u.id, depth + 1, next) };
      });
  return make(null, 1, new Set());
}

/** The ids of a role and everything under it. */
export function subtreeIds(units: OrgUnit[], id: string): Set<string> {
  const out = new Set<string>([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const u of units) if (u.parent_id && out.has(u.parent_id) && !out.has(u.id)) { out.add(u.id); grew = true; }
  }
  return out;
}

function heightOf(units: OrgUnit[], id: string): number {
  const kids = units.filter((u) => u.parent_id === id);
  return 1 + (kids.length ? Math.max(...kids.map((k) => heightOf(units, k.id))) : 0);
}

function depthOf(units: OrgUnit[], id: string | null): number {
  let d = 0;
  let cur = id ? units.find((u) => u.id === id) : undefined;
  const seen = new Set<string>();
  while (cur && !seen.has(cur.id)) { seen.add(cur.id); d += 1; cur = cur.parent_id ? units.find((u) => u.id === cur!.parent_id) : undefined; }
  return d;
}

/** Whether a role may move under another (or to the top, null): never under itself or its own roles, at most ORG_MAX_DEPTH deep. */
export function canMoveUnder(units: OrgUnit[], id: string, parent: string | null): boolean {
  if (parent === id) return false;
  if (parent && subtreeIds(units, id).has(parent)) return false;
  return depthOf(units, parent) + heightOf(units, id) <= ORG_MAX_DEPTH;
}

/** A handle is one word (no spaces, no @), at most 32 characters. */
export function validHandle(h: string): boolean {
  return /^[^\s@]{1,32}$/u.test(h);
}

interface PostLike { id: string; source: string; metadata?: Record<string, unknown> | null }
interface TeamMeta { name: string; representative: { kind: string; ref: string } | null }

/**
 * Replies made as a team (consult §2.3): a post that replies to (metadata.reply_to) a team-mention post, sent by
 * that team's representative, answers as the team. Returns post id → the team's name.
 */
export function repliesAsTeam(posts: PostLike[]): Map<string, string> {
  const teamsOf = new Map<string, TeamMeta[]>();
  for (const p of posts) {
    const t = (p.metadata || {}).oadev_team;
    if (Array.isArray(t) && t.length) teamsOf.set(p.id, t as TeamMeta[]);
  }
  const out = new Map<string, string>();
  if (!teamsOf.size) return out;
  for (const p of posts) {
    const r = (p.metadata || {}).reply_to as { message_id?: string } | undefined;
    const teams = r?.message_id ? teamsOf.get(r.message_id) : undefined;
    if (!teams) continue;
    const who = p.source.replace(/^(openagents:|human:)/, '').toLowerCase();
    const t = teams.find((x) => x.representative && x.representative.ref.toLowerCase() === who);
    if (t) out.set(p.id, t.name);
  }
  return out;
}
