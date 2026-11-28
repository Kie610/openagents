/**
 * OAdev new UI — U15 conversation improvements (Kie 2026-11-29).
 */
import type { ONMEvent } from '../types';

/** A title from the post: its first line, at most 60 characters (as the server does when none is given). */
export function titleFrom(content: string): string {
  const line = (content || '').split('\n').map((l) => l.replace(/^[>#\s]+/, '').trim()).find(Boolean) || '';
  return line.slice(0, 60);
}

/** Who to name in a thread's first message: the root post's author as a mention handle (agent name or e-mail). */
export function authorHandle(root: Pick<ONMEvent, 'source'> | null | undefined): string | null {
  if (!root) return null;
  if (root.source.startsWith('openagents:')) return root.source.slice('openagents:'.length) || null;
  if (root.source.startsWith('human:')) return root.source.slice('human:'.length) || null;
  return null;
}


// ---------------------------------------------------------------- U15-2 replies: quotes embedded in the post

/**
 * A quoted post, as carried in the post (payload.quotes) and shown as a card. Kie: "like Teams" — the post replied to
 * is embedded in the composer, and in the sent post, and several can alternate with the text:
 * 引用 → 本文 → 引用2 → 本文2.
 */
export interface QuoteRef {
  message_id: string; sender: string; sender_address: string; ts: number; excerpt: string;
  /** U15-9: where the quoted post lives (a pasted link may point to another conversation) */
  channel?: string; project?: string | null;
}

const EXCERPT = 500;

export function quoteOf(e: Pick<ONMEvent, 'id' | 'source' | 'timestamp' | 'payload'>, senderName: string, where?: { channel: string; project?: string | null }): QuoteRef {
  const p = (e.payload || {}) as Record<string, unknown>;
  const text = String(p.content ?? '').trim();
  return { message_id: e.id, sender: senderName, sender_address: e.source, ts: e.timestamp, excerpt: text.slice(0, EXCERPT) + (text.length > EXCERPT ? '…' : ''),
    ...(where ? { channel: where.channel, project: where.project ?? null } : {}) };
}

/**
 * The quote as Markdown in the post's text, so agents and other clients read it as a quote. No time in it (each
 * client formats time in its own zone, and the block must read back the same everywhere).
 */
export function quoteBlock(q: Pick<QuoteRef, 'sender' | 'excerpt'>): string {
  const lines = (q.excerpt || '').split('\n').map((l) => `> ${l}`.trimEnd());
  return [`> **${q.sender}**:`, ...lines].join('\n');
}

export interface ComposedQuote { quote: QuoteRef; after: string }

/** The text of a post: the lead text, then each quote followed by what was written after it. */
export function composeContent(lead: string, quotes: ComposedQuote[]): string {
  const parts: string[] = [];
  if (lead.trim()) parts.push(lead.trim());
  for (const { quote, after } of quotes) {
    parts.push(quoteBlock(quote));
    if (after.trim()) parts.push(after.trim());
  }
  return parts.join('\n\n');
}

export type PostSegment = { kind: 'text'; text: string } | { kind: 'quote'; quote: QuoteRef };

/** Reads a post back into text and quote cards; null when its quotes are not found as written (shown as plain Markdown). */
export function splitQuoted(content: string, quotes: QuoteRef[] | undefined | null): PostSegment[] | null {
  if (!quotes || !quotes.length) return null;
  const out: PostSegment[] = [];
  let at = 0;
  for (const q of quotes) {
    const block = quoteBlock(q);
    const i = content.indexOf(block, at);
    if (i < 0) return null;
    const before = content.slice(at, i).trim();
    if (before) out.push({ kind: 'text', text: before });
    out.push({ kind: 'quote', quote: q });
    at = i + block.length;
  }
  const rest = content.slice(at).trim();
  if (rest) out.push({ kind: 'text', text: rest });
  return out;
}

/** payload.quotes of a post, when they are well-formed */
export function quotesOf(e: Pick<ONMEvent, 'payload'>): QuoteRef[] | null {
  const q = ((e.payload || {}) as Record<string, unknown>).quotes;
  if (!Array.isArray(q)) return null;
  const ok = q.filter((x): x is QuoteRef => !!x && typeof x === 'object' && typeof (x as QuoteRef).message_id === 'string' && typeof (x as QuoteRef).sender === 'string');
  return ok.length ? ok : null;
}

// ---------------------------------------------------------------- U15-9 a pasted message link becomes a quote

export interface MessageLinkRef { ws: string; projectId: string | null; channel: string; messageId: string }

/**
 * A link to one post of this app (what 「リンクをコピー」 makes: the conversation's URL with ?msg=<id>), read back. Only
 * links of this site and this workspace count; anything else is pasted as it is.
 */
export function parseMessageLink(text: string, origin: string, ws: string): MessageLinkRef | null {
  const t = text.trim();
  if (!t || /\s/.test(t)) return null;
  let u: URL;
  try { u = new URL(t); } catch { return null; }
  if (u.origin !== origin) return null;
  const msg = u.searchParams.get('msg');
  if (!msg) return null;
  const parts = u.pathname.split('/').filter(Boolean).map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
  if (parts[0] !== 'w' || parts[1] !== ws) return null;
  if (parts[2] === 'p' && parts[4] === 'c' && parts[5] && parts.length === 6) return { ws, projectId: parts[3], channel: parts[5], messageId: msg };
  if (parts[2] === 'c' && parts[3] && parts.length === 4) return { ws, projectId: null, channel: parts[3], messageId: msg };
  return null;
}
