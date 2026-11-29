/**
 * U22 (Kie 2026-11-29): typing @ in the composer offers who to address.
 *
 * Candidates (Kie 2026-11-29, U22 rework): in a project channel only the project's roles (U19 teams) and its members
 * (people and agents) — never agents outside the project; elsewhere the channel's agents, then the workspace. At most
 * MENTION_MAX are shown, narrowed by what follows @, and shown in two sections: teams, then individuals. The filter matches the handle or the shown name (typing 「小」 finds an agent shown as
 * 「小明」); what is inserted is always the handle the delivery reads (an agent's name, a person's e-mail), so the
 * routing is the same as typing it by hand.
 */

export interface MentionCandidate {
  /** what goes after @ (an agent name, a person's e-mail) */
  handle: string;
  /** what the list shows */
  label: string;
  /** U19: 'team' is a role of the project (its handle reaches the representative only) */
  kind: 'agent' | 'human' | 'team';
  /** U19: a team's note (its representative) */
  note?: string;
  /** 0 in this channel, 1 in this project, 2 elsewhere in the workspace */
  group: 0 | 1 | 2;
  online?: boolean;
}

/** The @word the caret is in: where its @ is and what follows it, or null. The @ starts a word (not inside an e-mail). */
export function mentionAt(text: string, caret: number): { start: number; query: string } | null {
  const before = text.slice(0, caret);
  const m = before.match(/(^|[\s(（「『、。,])@([^\s@]{0,40})$/u);
  if (!m) return null;
  const query = m[2];
  return { start: caret - query.length - 1, query };
}

/** How many candidates the list shows at once (Kie: about four; typing narrows them). */
export const MENTION_MAX = 4;

/** The candidates for a query, best first, at most `max`. */
export function rankMentions(cands: MentionCandidate[], query: string, max = MENTION_MAX): MentionCandidate[] {
  const q = query.toLowerCase();
  const seen = new Set<string>();
  const scored: { c: MentionCandidate; score: number }[] = [];
  for (const c of cands) {
    const key = c.handle.toLowerCase();
    if (seen.has(key)) continue;
    const h = key, l = c.label.toLowerCase();
    let score: number;
    if (!q) score = 0;
    else if (h.startsWith(q) || l.startsWith(q)) score = 0;
    else if (h.includes(q) || l.includes(q)) score = 1;
    else continue;
    seen.add(key);
    scored.push({ c, score });
  }
  scored.sort((a, b) => (a.score - b.score) || (a.c.group - b.c.group) || (Number(!!b.c.online) - Number(!!a.c.online))
    || a.c.label.localeCompare(b.c.label, 'ja'));
  return scored.slice(0, max).map((x) => x.c);
}

/** The text with the @word under the caret replaced by the chosen handle and a space; and where the caret goes. */
export function applyMention(text: string, at: { start: number; query: string }, handle: string): { text: string; caret: number } {
  const end = at.start + 1 + at.query.length;
  const insert = `@${handle} `;
  const rest = text.slice(end).replace(/^ /, '');
  return { text: text.slice(0, at.start) + insert + rest, caret: at.start + insert.length };
}

/** The shown order: the teams (roles) first, then individuals, each keeping its rank — the keys move in this order. */
export function bySection(items: MentionCandidate[]): MentionCandidate[] {
  return [...items.filter((c) => c.kind === 'team'), ...items.filter((c) => c.kind !== 'team')];
}

/**
 * Kie (U22 rework 4): the mentions in what is being typed, so the composer can colour them as they are written —
 * not only the chosen ones. The same rule as the delivery (upstream's _explicit_human_mentions): `@` not inside a
 * word or an e-mail, then a known handle (longest first; CJK text needs no space after it), not followed by more of
 * an ASCII handle. Returns the [start, end) spans, `@` included.
 */
export function mentionSpans(text: string, handles: string[]): { start: number; end: number }[] {
  const hs = [...new Set(handles.filter(Boolean))].sort((a, b) => b.length - a.length);
  if (!hs.length || !text.includes('@')) return [];
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(String.raw`(?<![a-zA-Z0-9_@.+-])@(${hs.map(esc).join('|')})(?![a-zA-Z0-9_@+-]|\.[a-zA-Z0-9_])`, 'g');
  const out: { start: number; end: number }[] = [];
  for (const m of text.matchAll(re)) out.push({ start: m.index!, end: m.index! + m[0].length });
  return out;
}
