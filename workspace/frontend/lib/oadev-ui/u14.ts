/**
 * OAdev new UI — U14 conversation improvements (Kie 2026-11-29).
 */
import { avatarOf } from './u11';

export interface MentionNames {
  /** agent handles (agent_name) */
  agents: string[];
  /** agent_name → display name */
  agentLabels: Record<string, string>;
  /** email (lowercased) → display name */
  humans: Record<string, string>;
}

/**
 * U14-2: a mention is highlighted in the colour of the mentioned one's avatar (the same name → the same colour
 * as their posts), with white text: every avatar colour holds AA against white (≥ 5.08:1). @all keeps the
 * neutral look.
 */
export function mentionColorOf(names: MentionNames, self?: { email: string; name: string }): (handle: string) => string | undefined {
  const agents = new Set(names.agents);
  return (handle: string) => {
    const h = handle.toLowerCase();
    if (h === 'all') return undefined;
    const person = names.humans[h];
    if (person) return avatarOf(person, 'human').color;
    if (agents.has(handle)) return avatarOf(handle, 'agent').color;
    // U15: oneself before the roster has loaded (or for a viewer who cannot read it) — the colour of one's own name;
    // any other e-mail handle still gets a palette colour (white text holds AA on all), never the upstream low-contrast look
    if (self && h === self.email.toLowerCase()) return avatarOf(self.name || self.email, 'human').color;
    if (h.includes('@')) return avatarOf(h, 'human').color;
    return undefined;
  };
}

// ---------------------------------------------------------------- U14-3 the post's menu

/** The reactions the server accepts (routers/reactions.py), in its order. */
export const REACTIONS = ['👍', '❤️', '😂', '🎉', '👀', '✅', '🙏', '🚀'] as const;
export interface Reaction { emoji: string; count: number; mine: boolean }

interface PostLike { id: string; type?: string; source: string; payload?: unknown; metadata?: Record<string, unknown> | null }
const pl = (e: PostLike) => (e.payload || {}) as Record<string, unknown>;
const md = (e: PostLike) => (e.metadata || {}) as Record<string, unknown>;

/** The server takes reactions on chat posts of people and agents (U15-5; not system notices, not status lines). */
export function canReact(e: PostLike): boolean {
  return (e.source.startsWith('human:') || e.source.startsWith('openagents:')) && ((pl(e).message_type as string | undefined) ?? 'chat') === 'chat' && !md(e).recalled;
}

/**
 * Recall (送信を取り消す) as the server allows it (routers/events.py recall): one's own post that woke nobody,
 * with no routing assignment, approval or assigned routing choice. Agent replies are checked by the server (409).
 */
export function canRecall(e: PostLike, myEmail: string | undefined): boolean {
  if (!myEmail || e.source !== `human:${myEmail}` || e.id.startsWith('optimistic-')) return false;
  const m = md(e);
  const targets = m.target_agents as string[] | undefined;
  return !!targets && targets.length === 1 && targets[0] === '__no_response__' && !m.routing_assignment && !m.approval_id
    && (m.routing_choice as { status?: string } | undefined)?.status !== 'assigned' && !m.recalled;
}

export interface ReplyQuote { messageId: string; sender: string; content: string; recalled: boolean }

/** The quote the server stamped on a reply (metadata.reply_to), or null. */
export function replyOf(e: PostLike): ReplyQuote | null {
  const r = md(e).reply_to as { message_id?: string; sender_name?: string; sender_address?: string; content?: string; recalled?: boolean } | undefined;
  if (!r || !r.message_id) return null;
  return {
    messageId: r.message_id,
    sender: r.sender_name || (r.sender_address || '').replace(/^(openagents:|human:)/, '') || '',
    content: r.content || '',
    recalled: !!r.recalled,
  };
}

/** A reply to an agent's post wakes that agent: its handle goes in front unless the text names it already. */
export function replyPrefix(text: string, agent: string | null): string {
  if (!agent || text.split(/\s+/).includes(`@${agent}`)) return text;
  return `@${agent} ${text}`;
}

/** A link to one post in the new UI: the conversation's URL with ?msg=<id> (the screen scrolls to it). */
export function messageLink(origin: string, conversationPath: string, eventId: string): string {
  const u = new URL(conversationPath, origin);
  u.searchParams.set('msg', eventId);
  return u.toString();
}
