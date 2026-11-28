/**
 * OAdev new UI — U11 helpers, free of React (tested).
 *
 * - avatarOf: a speaker's default avatar (U11-4): initials and a colour picked from the name, the shape by kind
 *   (person = circle, agent = rounded square, system = bell). White initials are ≥ 5:1 on every colour.
 * - groupPosts: which posts continue the one before (U11-3): the same sender within 5 minutes, so a run of
 *   posts reads as one speaker's turn (avatar and name once).
 */

export type SpeakerKind = 'human' | 'agent' | 'system';

/** Colours for avatars: white text is ≥ 5:1 on each (measured), none is a status colour. */
export const AVATAR_COLORS = ['#4752c4', '#2d7d46', '#a3541a', '#94408a', '#2f6c8c', '#7a6516', '#b03e48', '#5a6170', '#6b4fbb', '#1f7a7a'] as const;

/** A stable small hash (FNV-1a), so the same name always gets the same colour on every screen and device. */
export function nameHash(name: string): number {
  let h = 0x811c9dc5;
  for (const ch of name.toLowerCase()) {
    h ^= ch.codePointAt(0)!;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h;
}

/**
 * Up to two initials. An e-mail uses its local part. Words are split on spaces, - _ . and camel humps; with three or
 * more words the first (a shared prefix such as "OAdev") is dropped so agents of one family still differ. A name in
 * CJK script keeps its first character.
 */
export function initials(name: string): string {
  const base = (name || '?').split('@')[0].trim();
  if (!base) return '?';
  const first = [...base][0];
  if (/[぀-ヿ㐀-鿿가-힯]/.test(first)) return first;
  let words = base.replace(/([a-z])([A-Z])/g, '$1 $2').split(/[\s\-_.]+/).filter(Boolean);
  if (words.length >= 3) words = words.slice(1);
  const out = words.slice(0, 2).map((w) => [...w][0]).join('');
  return (out || first).toUpperCase();
}

export function avatarOf(name: string, kind: SpeakerKind): { text: string; color: string; kind: SpeakerKind } {
  return { text: kind === 'system' ? '' : initials(name), color: AVATAR_COLORS[nameHash(name) % AVATAR_COLORS.length], kind };
}

export interface PostLike { source: string; timestamp: string | number }

const RUN_MS = 5 * 60_000;

/** For each post: does it continue the one before it (same sender, within 5 minutes)? */
export function groupPosts(posts: (PostLike | null)[]): boolean[] {
  return posts.map((p, i) => {
    const prev = i > 0 ? posts[i - 1] : null;
    if (!p || !prev) return false;
    const t = (x: PostLike) => (typeof x.timestamp === 'number' ? x.timestamp : Date.parse(x.timestamp));
    return prev.source === p.source && Math.abs(t(p) - t(prev)) <= RUN_MS;
  });
}

// ------------------------------------------------------------------ U11-5 project icon and rail label

export interface ProjectIcon { emoji: string; color: string }

/** Colours offered for a project icon (the avatar set: white on each is ≥ 5:1). */
export const PROJECT_COLORS = AVATAR_COLORS;

/** A project's icon as drawn: its chosen emoji and colour, else the name's initials on a colour from the name. */
export function projectIcon(name: string, icon?: ProjectIcon | null): { emoji: string | null; text: string; color: string } {
  if (icon && icon.emoji) return { emoji: icon.emoji, text: '', color: icon.color || AVATAR_COLORS[nameHash(name) % AVATAR_COLORS.length] };
  return { emoji: null, text: projectInitials(name), color: AVATAR_COLORS[nameHash(name) % AVATAR_COLORS.length] };
}

/** A project's initials, as the rail always showed them: the first letters of the first two words, else two letters. */
export function projectInitials(name: string): string {
  const t = (name || '').trim();
  if (!t) return '?';
  const words = t.split(/\s+/);
  return (words.length > 1 ? [...words[0]][0] + [...words[1]][0] : [...t].slice(0, 2).join('')).toUpperCase();
}

/** The short text under the icon in the rail: the project's own label, else the start of its name (5 characters). */
export function railLabel(name: string, label?: string | null): string {
  const own = (label || '').trim();
  if (own) return own;
  const chars = [...(name || '').trim()];
  return chars.length > 5 ? chars.slice(0, 5).join('') : chars.join('');
}

/** The server's limit on a rail label (projects_router.MAX_LABEL). */
export const MAX_LABEL_LEN = 12;
